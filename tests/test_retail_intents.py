"""Retail hotline intent rules across English, Sinhala, Tamil, Singlish and Tanglish."""

from __future__ import annotations

import asyncio
import json

import pytest

from backend.resolve.services.retail_intents import RetailIntent, RetailIntentClassifier, classify_by_rules


@pytest.mark.parametrize("utterance,intent", [
    ("what's my wallet balance", RetailIntent.WALLET_BALANCE),
    ("how much money do I have left", RetailIntent.WALLET_BALANCE),
    ("මගේ ශේෂය කීයද", RetailIntent.WALLET_BALANCE),
    ("balance eka kiyanna", RetailIntent.WALLET_BALANCE),
    ("என் இருப்பு எவ்வளவு", RetailIntent.WALLET_BALANCE),
    ("read my last five transactions", RetailIntent.TRANSACTIONS),
    ("අන්තිම ගනුදෙනු තුන කියන්න", RetailIntent.TRANSACTIONS),
    ("கடைசி பரிவர்த்தனைகள்", RetailIntent.TRANSACTIONS),
    ("I forgot my PIN", RetailIntent.PIN_RESET),
    ("reset my wallet pin please", RetailIntent.PIN_RESET),
    ("මගේ පින් අංකය අමතක වුණා", RetailIntent.PIN_RESET),
    ("pin eka amathaka una", RetailIntent.PIN_RESET),
    ("என் பின் மறந்துவிட்டேன்", RetailIntent.PIN_RESET),
    ("let me talk to a real person", RetailIntent.AGENT),
    ("no thanks", RetailIntent.GOODBYE),
    ("ස්තූතියි", RetailIntent.GOODBYE),
    ("நன்றி", RetailIntent.GOODBYE),
])
def test_rules_classify_common_requests(utterance, intent):
    assert classify_by_rules(utterance) == {intent}


def test_transaction_count_is_read_from_digits_and_words_and_capped():
    classifier = RetailIntentClassifier(model=None)
    assert asyncio.run(classifier.classify("last 3 transactions")).count == 3
    assert asyncio.run(classifier.classify("read my last five transactions")).count == 5
    assert asyncio.run(classifier.classify("ගනුදෙනු තුන")).count == 3
    assert asyncio.run(classifier.classify("last 40 transactions")).count == 10


class FakeModel:
    def __init__(self, answer):
        self.answer, self.calls = answer, 0

    async def generate_json(self, *, system, prompt, schema):
        self.calls += 1
        if isinstance(self.answer, Exception):
            raise self.answer

        class Reply:
            text = json.dumps(self.answer)
        return Reply()


def test_model_is_only_asked_when_rules_are_silent_and_its_answer_is_validated():
    model = FakeModel({"intent": "WALLET_BALANCE", "count": None})
    classifier = RetailIntentClassifier(model=model)
    assert asyncio.run(classifier.classify("my balance")).source == "rules" and model.calls == 0
    result = asyncio.run(classifier.classify("can you check the float money for my shop thing"))
    assert result.intent is RetailIntent.WALLET_BALANCE or model.calls == 0
    bad = RetailIntentClassifier(model=FakeModel({"intent": "TRANSFER_MONEY", "count": None}))
    assert asyncio.run(bad.classify("send 5000 to my friend")).intent is RetailIntent.OTHER


def test_model_failure_falls_back_to_rules_or_other():
    classifier = RetailIntentClassifier(model=FakeModel(TimeoutError()))
    assert asyncio.run(classifier.classify("hmm something else")).intent is RetailIntent.OTHER
