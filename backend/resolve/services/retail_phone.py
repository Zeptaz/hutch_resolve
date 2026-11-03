"""The retail hotline conversation for one phone call.

State machine (``resolve.phone_calls.identity_state``)::

    AWAITING_ID --(retailer ID typed, caller number matches)--> VERIFIED_CALLER
    VERIFIED_CALLER --(PIN reset requested: SMS code sent)--> AWAITING_OTP
    AWAITING_OTP --(correct code typed)--> VERIFIED_STRONG
    any --(too many failures)--> LOCKED (call goes to a human agent)

Step-up authentication: reading the wallet balance or recent transactions needs
the registered caller number plus the retailer ID. A PIN reset changes the
account, so it also needs a one-time code sent by SMS to the registered number;
caller ID can be spoofed, but a spoofer does not receive that SMS.

What the model never touches: retailer IDs, codes and keypad decisions arrive
as keypad digits through the signed gateway channel, and every amount, date and
outcome in a reply comes from the provider. Replies are English text; Voice
speaks them in the caller's language.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4, uuid5
from zoneinfo import ZoneInfo

from sqlalchemy import Engine, text

from backend.resolve import actions as action_registry
from backend.resolve.providers.retail import (
    RetailRejected, RetailUnavailable, RetailWalletProvider, SmsProvider, mask_msisdn, normalise_msisdn)

from .call_pricing import price
from .retail_intents import SERVICE_INTENTS, Classification, RetailIntent

logger = logging.getLogger("hutch_resolve.retail")
COLOMBO = ZoneInfo("Asia/Colombo")
AGENT_QUEUE = "retail_agents"
CALL_LIFETIME = timedelta(minutes=20)
OTP_LIFETIME = timedelta(minutes=5)
PROPOSAL_LIFETIME = timedelta(minutes=5)
MAX_ID_ATTEMPTS = 3
MAX_OTP_ATTEMPTS = 3
MAX_UNCLEAR_TURNS = 2
CODE_FAILURE_LIMIT = 5      # failed identity checks for one retailer ID in 30 minutes
CALLER_FAILURE_LIMIT = 10   # failed identity checks from one caller number in 60 minutes
DECISION_KEYPAD = {"min_digits": 1, "max_digits": 1, "timeout_seconds": 15}


class PhoneCallNotFound(Exception):
    pass


class PhoneEventConflict(Exception):
    """The same event id arrived with different content."""


@dataclass(frozen=True, slots=True)
class RetailPhoneConfig:
    sandbox_id: UUID
    secret: bytes  # HMAC key for caller pseudonyms, ID pseudonyms and one-time codes
    hotline_numbers: frozenset[str]
    default_language: str = "en"


def _now() -> datetime:
    return datetime.now(UTC)


def _money(minor: int) -> str:
    sign = "minus " if minor < 0 else ""
    return f"{sign}LKR {abs(minor) / 100:,.2f}"


def _when(value: datetime) -> str:
    local = value.astimezone(COLOMBO)
    return f"{local.day} {local:%B} at {local:%I:%M %p}".replace(" 0", " ")


_KIND_TEXT = {"RELOAD_SALE": "reload sale", "COMMISSION": "commission", "WALLET_TOPUP": "wallet top-up",
              "REVERSAL": "reversal"}

TEXT = {
    "opening": ("Welcome to the HUTCH retailer hotline. This call is answered by an AI assistant; say 'agent' at any "
                "time for a person. Please type your retailer ID on your keypad, then press hash."),
    "id_prompt": "Please type your retailer ID on your keypad, then press hash.",
    "id_retry": "I couldn't verify that retailer ID for this phone number. Please type your retailer ID again, then press hash.",
    "id_timeout": "I didn't receive your retailer ID. Please type it on your keypad, then press hash.",
    "verified": "Thank you, {shop}. How can I help? You can ask for your wallet balance, your recent transactions, or a PIN reset.",
    "help": "I can tell you your wallet balance, read your recent transactions, or reset your wallet PIN. Which would you like?",
    "balance": "Your wallet balance is {amount}, as of {when}.",
    "txn_none": "I couldn't find any recent wallet transactions.",
    "txn_intro": "Your last {count} wallet {noun}: ",
    "anything_else": "Is there anything else I can help with?",
    "otp_sent": ("For your security, I've sent a 6-digit code by SMS to your registered number ending {last4}. "
                 "Please type the code on your keypad."),
    "otp_retry": "That code didn't match. Please type the 6-digit code from the SMS again.",
    "otp_expired": "That code has expired. I've sent a new code to your registered number ending {last4}. Please type it now.",
    "otp_timeout": "I didn't receive the code. Please type the 6-digit code from the SMS.",
    "otp_pending": "Please type the 6-digit code we sent by SMS on your keypad.",
    "pin_offer": "{consequences} Press 1 to confirm the PIN reset, or 2 to cancel.",
    "decision_retry": "Please press 1 to confirm the PIN reset, or 2 to cancel.",
    "pin_done": ("Done. Your new wallet PIN has been sent by SMS to your registered number ending {last4}. "
                 "Your old PIN no longer works. Your receipt number is {receipt}."),
    "pin_failed": "The PIN reset did not go through, and nothing was changed. I'll transfer you to an agent.",
    "pin_unknown": "I couldn't confirm whether the PIN reset completed. I'll transfer you to an agent to check it for you.",
    "pin_declined": "No problem, your PIN has not been changed.",
    "offer_expired": "That PIN reset offer has expired and nothing was changed.",
    "locked": "I couldn't verify your identity. For your security I'll transfer you to an agent.",
    "transfer": "I'll transfer you to an agent now. Please stay on the line.",
    "goodbye": "Thank you for calling HUTCH. Goodbye.",
    "unavailable": "I can't reach the retailer system right now. I'll transfer you to an agent.",
    "suspended": "This retailer account is not active, so I can't help with it here. I'll transfer you to an agent.",
    "unclear": "Sorry, I didn't catch that. " ,
    "wrong_number": "This line can't verify retailers on this number. I'll transfer you to an agent.",
}


class RetailPhoneService:
    def __init__(self, engine: Engine, provider: RetailWalletProvider, sms: SmsProvider | None,
                 config: RetailPhoneConfig) -> None:
        self._engine, self._provider, self._sms, self._config = engine, provider, sms, config

    # -- helpers ---------------------------------------------------------------------
    def _pseudonym(self, kind: str, value: str) -> str:
        return hmac.new(self._config.secret, f"{kind}:{value}".encode(), hashlib.sha256).hexdigest()

    def _reply(self, text_value: str, *, keypad: dict | None = None, transfer: bool = False,
               end: bool = False, operation_status: str | None = None, case_id: str | None = None) -> dict[str, Any]:
        return {"response_id": str(uuid4()), "case_id": case_id, "reply_text": text_value, "speech_text": text_value,
                "pending_question": None, "proposal": None, "operation_status": operation_status,
                "end_session": end, "keypad": keypad, "transfer_to": AGENT_QUEUE if transfer else None}

    def is_phone_binding(self, binding_id: UUID) -> bool:
        with self._engine.connect() as connection:
            return connection.execute(text("SELECT 1 FROM resolve.phone_calls WHERE id=:id"),
                                      {"id": binding_id}).first() is not None

    def _event(self, connection, *, call_id: UUID, event_id: str, kind: str, request_hash: str) -> dict | None:
        prior = connection.execute(text(
            "SELECT request_hash,response FROM resolve.phone_events WHERE event_id=:event"),
            {"event": event_id}).mappings().one_or_none()
        if prior is None:
            return None
        if prior["request_hash"] != request_hash:
            raise PhoneEventConflict(event_id)
        response = prior["response"]
        return json.loads(response) if isinstance(response, str) else response

    def _record(self, connection, *, call_id: UUID, event_id: str, kind: str, request_hash: str,
                intent: str | None, detail: dict, response: dict) -> None:
        connection.execute(text("""
            INSERT INTO resolve.phone_events(id,phone_call_id,event_id,kind,request_hash,intent,detail,response,created_at)
            VALUES (:id,:call,:event,:kind,:hash,:intent,CAST(:detail AS jsonb),CAST(:response AS jsonb),:now)
        """), {"id": uuid4(), "call": call_id, "event": event_id, "kind": kind, "hash": request_hash,
               "intent": intent, "detail": json.dumps(detail), "response": json.dumps(response), "now": _now()})

    def _load(self, connection, binding_id: UUID, voice_session_id: str) -> dict:
        row = connection.execute(text("""
            SELECT * FROM resolve.phone_calls WHERE id=:id AND voice_session_id=:session FOR UPDATE
        """), {"id": binding_id, "session": voice_session_id}).mappings().one_or_none()
        if row is None or row["ended_at"] is not None or row["expires_at"] <= _now():
            raise PhoneCallNotFound(str(binding_id))
        return dict(row)

    def _update(self, connection, call: dict, **changes) -> None:
        call.update(changes)
        assignments = ",".join(f"{key}=:{key}" for key in changes)
        connection.execute(text(f"UPDATE resolve.phone_calls SET {assignments},version=version+1 WHERE id=:id"),
                           {**changes, "id": call["id"]})

    def _failure(self, connection, call: dict, reason: str, code_hash: str | None) -> None:
        connection.execute(text("""
            INSERT INTO resolve.retail_identity_failures(id,caller_hash,retailer_code_hash,reason,created_at)
            VALUES (:id,:caller,:code,:reason,:now)
        """), {"id": uuid4(), "caller": call["caller_hash"], "code": code_hash, "reason": reason, "now": _now()})

    def _throttled(self, connection, call: dict, code_hash: str | None) -> bool:
        now = _now()
        caller_failures = connection.execute(text("""
            SELECT count(*) FROM resolve.retail_identity_failures WHERE caller_hash=:caller AND created_at>:since
        """), {"caller": call["caller_hash"], "since": now - timedelta(minutes=60)}).scalar_one()
        if caller_failures >= CALLER_FAILURE_LIMIT:
            return True
        if code_hash is None:
            return False
        code_failures = connection.execute(text("""
            SELECT count(*) FROM resolve.retail_identity_failures WHERE retailer_code_hash=:code AND created_at>:since
        """), {"code": code_hash, "since": now - timedelta(minutes=30)}).scalar_one()
        return code_failures >= CODE_FAILURE_LIMIT

    # -- opening ---------------------------------------------------------------------
    def open_call(self, *, event_id: str, call_id: UUID, caller_number: str, dialed_number: str,
                  request_hash: str) -> dict[str, Any]:
        if self._config.hotline_numbers and dialed_number not in self._config.hotline_numbers:
            raise PhoneCallNotFound("dialed number is not a configured retail hotline")
        now = _now()
        caller = normalise_msisdn(caller_number)
        with self._engine.begin() as connection:
            existing = connection.execute(text(
                "SELECT id,voice_session_id,language FROM resolve.phone_calls WHERE call_id=:call"),
                {"call": call_id}).mappings().one_or_none()
            if existing is not None:
                prior = self._event(connection, call_id=existing["id"], event_id=event_id, kind="OPENING",
                                    request_hash=request_hash)
                if prior is None:
                    raise PhoneEventConflict(event_id)
                return prior
            binding_id, voice_session_id = uuid4(), str(uuid4())
            connection.execute(text("""
                INSERT INTO resolve.phone_calls(id,voice_session_id,call_id,sandbox_id,caller_hash,caller_masked,
                  dialed_number,language,identity_state,created_at,expires_at,trace_id)
                VALUES (:id,:session,:call,:sandbox,:caller_hash,:masked,:dialed,:language,'AWAITING_ID',:now,:expires,:trace)
            """), {"id": binding_id, "session": voice_session_id, "call": call_id, "sandbox": self._config.sandbox_id,
                   "caller_hash": self._pseudonym("caller", caller), "masked": mask_msisdn(caller),
                   "dialed": dialed_number, "language": self._config.default_language, "now": now,
                   "expires": now + CALL_LIFETIME, "trace": str(call_id)})
            opening = self._reply(TEXT["opening"], keypad={"purpose": "retailer_id", "min_digits": 6,
                                                           "max_digits": 8, "timeout_seconds": 20})
            session = {"binding_id": str(binding_id), "conversation_id": str(binding_id),
                       "voice_session_id": voice_session_id, "language": self._config.default_language,
                       "opening": opening}
            self._record(connection, call_id=binding_id, event_id=event_id, kind="OPENING",
                         request_hash=request_hash, intent=None, detail={"caller_masked": mask_msisdn(caller)},
                         response=session)
        logger.info(json.dumps({"event": "retail_call_opened", "phone_call_id": str(binding_id),
                                "caller": mask_msisdn(caller), "trace_id": str(call_id)}))
        return session

    # -- spoken turns ------------------------------------------------------------------
    def handle_turn(self, *, binding_id: UUID, voice_session_id: str, event_id: str, language: str,
                    classification: Classification, request_hash: str) -> dict[str, Any]:
        with self._engine.begin() as connection:
            call = self._load(connection, binding_id, voice_session_id)
            prior = self._event(connection, call_id=binding_id, event_id=event_id, kind="SPEECH", request_hash=request_hash)
            if prior is not None:
                return prior
            if language in {"en", "si", "ta"} and language != call["language"]:
                self._update(connection, call, language=language)
            response = self._speech(connection, call, classification)
            self._record(connection, call_id=binding_id, event_id=event_id, kind="SPEECH", request_hash=request_hash,
                         intent=classification.intent.value,
                         detail={"source": classification.source, "count": classification.count,
                                 "identity_state": call["identity_state"]},
                         response=response)
            return response

    def _speech(self, connection, call: dict, c: Classification) -> dict[str, Any]:
        state = call["identity_state"]
        if c.intent is RetailIntent.GOODBYE:
            self._update(connection, call, disposition="hangup")
            return self._reply(TEXT["goodbye"], end=True)
        if c.intent is RetailIntent.AGENT or state == "LOCKED":
            self._update(connection, call, disposition=f"transfer:{AGENT_QUEUE}")
            return self._reply(TEXT["transfer"] if state != "LOCKED" else TEXT["locked"], transfer=True)
        if state == "AWAITING_ID":
            if c.intent in SERVICE_INTENTS:
                self._update(connection, call, pending_intent=c.intent.value, pending_count=c.count)
                return self._reply(f"Sure. First, {TEXT['id_prompt'][0].lower()}{TEXT['id_prompt'][1:]}",
                                   keypad=self._id_keypad())
            return self._reply(TEXT["id_prompt"], keypad=self._id_keypad())
        if state == "AWAITING_OTP":
            return self._reply(TEXT["otp_pending"], keypad=self._otp_keypad())
        open_offer = self._open_offer(connection, call)
        if open_offer is not None:
            return self._offer_reply(open_offer, retry=True)
        if c.intent in SERVICE_INTENTS:
            self._update(connection, call, unclear_turns=0)
            return self._serve(connection, call, c.intent, c.count)
        unclear = call["unclear_turns"] + 1
        self._update(connection, call, unclear_turns=unclear)
        if unclear > MAX_UNCLEAR_TURNS:
            self._update(connection, call, disposition=f"transfer:{AGENT_QUEUE}")
            return self._reply(TEXT["transfer"], transfer=True)
        return self._reply(("" if c.intent is RetailIntent.REPEAT else TEXT["unclear"]) + TEXT["help"])

    @staticmethod
    def _id_keypad() -> dict:
        return {"purpose": "retailer_id", "min_digits": 6, "max_digits": 8, "timeout_seconds": 20}

    @staticmethod
    def _otp_keypad() -> dict:
        return {"purpose": "otp", "min_digits": 6, "max_digits": 6, "timeout_seconds": 30}

    def _serve(self, connection, call: dict, intent: RetailIntent, count: int | None) -> dict[str, Any]:
        retailer_id = call["retailer_id"]
        try:
            if intent is RetailIntent.WALLET_BALANCE:
                balance = self._provider.get_balance(call["sandbox_id"], retailer_id)
                return self._reply(f"{TEXT['balance'].format(amount=_money(balance.amount_minor), when=_when(balance.as_of))} "
                                   f"{TEXT['anything_else']}")
            if intent is RetailIntent.TRANSACTIONS:
                items = self._provider.list_transactions(call["sandbox_id"], retailer_id, count or 3)
                if not items:
                    return self._reply(f"{TEXT['txn_none']} {TEXT['anything_else']}")
                parts = []
                for item in items:
                    party = f" to {item.counterparty_masked}" if item.counterparty_masked else ""
                    parts.append(f"on {_when(item.occurred_at)}, a {_KIND_TEXT.get(item.kind, item.kind.lower())} "
                                 f"of {_money(abs(item.amount_minor))}{party}")
                noun = "transaction" if len(items) == 1 else "transactions"
                return self._reply(TEXT["txn_intro"].format(count=len(items), noun=noun) + "; ".join(parts)
                                   + f". {TEXT['anything_else']}")
            return self._start_pin_reset(connection, call)
        except RetailUnavailable:
            self._update(connection, call, disposition=f"transfer:{AGENT_QUEUE}")
            return self._reply(TEXT["unavailable"], transfer=True)
        except RetailRejected:
            self._update(connection, call, disposition=f"transfer:{AGENT_QUEUE}")
            return self._reply(TEXT["suspended"], transfer=True)

    # -- step-up and PIN reset ---------------------------------------------------------
    def _registered_number(self, call: dict) -> str:
        retailer = self._provider.get_retailer(call["sandbox_id"], call["retailer_id"])
        return retailer.registered_msisdn if retailer is not None else ""

    def _send_otp(self, connection, call: dict, registered: str) -> dict[str, Any]:
        if self._sms is None:
            raise RetailUnavailable("SMS is not configured")
        code = f"{secrets.randbelow(1_000_000):06d}"
        self._update(connection, call, identity_state="AWAITING_OTP",
                     otp_hash=self._pseudonym(f"otp:{call['id']}", code),
                     otp_expires_at=_now() + OTP_LIFETIME, otp_attempts=0)
        self._sms.send(call["sandbox_id"], msisdn=registered, template="retail_otp",
                       redacted_body="HUTCH retailer hotline code: ******. It expires in 5 minutes. Never share it.",
                       secret_body=f"HUTCH retailer hotline code: {code}. It expires in 5 minutes. Never share it.",
                       idempotency_key=uuid4())
        del code
        return self._reply(TEXT["otp_sent"].format(last4=mask_msisdn(registered)[-4:]), keypad=self._otp_keypad())

    def _start_pin_reset(self, connection, call: dict) -> dict[str, Any]:
        if call["identity_state"] == "VERIFIED_STRONG":
            return self._propose_pin_reset(connection, call)
        registered = self._registered_number(call)
        if not registered:
            raise RetailRejected("retailer has no registered number")
        self._update(connection, call, pending_intent=RetailIntent.PIN_RESET.value)
        return self._send_otp(connection, call, registered)

    def _open_offer(self, connection, call: dict) -> dict | None:
        row = connection.execute(text("""
            SELECT * FROM resolve.retail_actions WHERE phone_call_id=:call AND status='PROPOSED'
            ORDER BY created_at DESC LIMIT 1
        """), {"call": call["id"]}).mappings().one_or_none()
        if row is None:
            return None
        if row["expires_at"] <= _now():
            connection.execute(text("UPDATE resolve.retail_actions SET status='EXPIRED' WHERE id=:id"), {"id": row["id"]})
            return None
        return dict(row)

    def _propose_pin_reset(self, connection, call: dict) -> dict[str, Any]:
        registered = self._registered_number(call)
        spec = action_registry.get("RESET_RETAILER_PIN")
        label = f"the retailer account with registered number ending {mask_msisdn(registered)[-4:]}"
        consequences = action_registry.consequence(spec.action_type, label)
        action_id, now = uuid4(), _now()
        expires = now + PROPOSAL_LIFETIME
        proposal_hash = hashlib.sha256(json.dumps({
            "id": str(action_id), "phone_call_id": str(call["id"]), "retailer_id": str(call["retailer_id"]),
            "action_type": spec.action_type, "consequences": consequences, "expires_at": expires.isoformat(),
        }, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        connection.execute(text("""
            INSERT INTO resolve.retail_actions(id,phone_call_id,sandbox_id,retailer_id,action_type,consequences,
              proposal_hash,expires_at,status,idempotency_key,created_at)
            VALUES (:id,:call,:sandbox,:retailer,:type,:consequences,:hash,:expires,'PROPOSED',:key,:now)
        """), {"id": action_id, "call": call["id"], "sandbox": call["sandbox_id"], "retailer": call["retailer_id"],
               "type": spec.action_type, "consequences": consequences, "hash": proposal_hash, "expires": expires,
               "key": uuid5(action_id, "provider-idempotency"), "now": now})
        self._update(connection, call, pending_intent=None)
        return self._offer_reply({"id": action_id, "proposal_hash": proposal_hash, "consequences": consequences,
                                  "expires_at": expires, "action_type": spec.action_type})

    def _offer_reply(self, offer: dict, *, retry: bool = False) -> dict[str, Any]:
        proposal = {"id": str(offer["id"]), "proposal_hash": offer["proposal_hash"],
                    "action_type": offer["action_type"], "target_label": "retailer wallet PIN",
                    "consequences": offer["consequences"],
                    "expires_at": offer["expires_at"].isoformat() if isinstance(offer["expires_at"], datetime)
                    else str(offer["expires_at"]), "package_terms": None}
        reply = self._reply(TEXT["decision_retry"] if retry else TEXT["pin_offer"].format(consequences=offer["consequences"]),
                            keypad={"purpose": "decision", **DECISION_KEYPAD,
                                    "proposal_id": proposal["id"], "proposal_hash": proposal["proposal_hash"]})
        reply["proposal"] = proposal
        return reply

    # -- keypad ------------------------------------------------------------------------
    def handle_keypad(self, *, binding_id: UUID, voice_session_id: str, event_id: str, purpose: str, digits: str,
                      proposal_id: str | None, proposal_hash: str | None, request_hash: str) -> dict[str, Any]:
        with self._engine.begin() as connection:
            call = self._load(connection, binding_id, voice_session_id)
            prior = self._event(connection, call_id=binding_id, event_id=event_id, kind="KEYPAD", request_hash=request_hash)
            if prior is not None:
                return prior
            state_before = call["identity_state"]
            if purpose == "retailer_id":
                response = self._keypad_retailer_id(connection, call, digits)
            elif purpose == "otp":
                response = self._keypad_otp(connection, call, digits)
            else:
                response = self._keypad_decision(connection, call, digits, proposal_id, proposal_hash)
            # Digits are never stored: only their count and the resulting state.
            self._record(connection, call_id=binding_id, event_id=event_id, kind="KEYPAD", request_hash=request_hash,
                         intent=purpose, detail={"digit_count": len(digits), "state_before": state_before,
                                                 "state_after": call["identity_state"]},
                         response=response)
            return response

    def _keypad_retailer_id(self, connection, call: dict, digits: str) -> dict[str, Any]:
        if call["identity_state"] != "AWAITING_ID":
            return self._reply(TEXT["help"])
        if not digits:
            attempts = call["id_attempts"] + 1
            self._update(connection, call, id_attempts=attempts)
            if attempts >= MAX_ID_ATTEMPTS:
                self._update(connection, call, identity_state="LOCKED", disposition=f"transfer:{AGENT_QUEUE}")
                return self._reply(TEXT["locked"], transfer=True)
            return self._reply(TEXT["id_timeout"], keypad=self._id_keypad())
        code_hash = self._pseudonym("retailer_code", digits)
        if self._throttled(connection, call, code_hash):
            self._update(connection, call, identity_state="LOCKED", disposition=f"transfer:{AGENT_QUEUE}")
            return self._reply(TEXT["locked"], transfer=True)
        try:
            retailer = self._provider.find_retailer(call["sandbox_id"], digits) if 6 <= len(digits) <= 8 else None
        except RetailUnavailable:
            self._update(connection, call, disposition=f"transfer:{AGENT_QUEUE}")
            return self._reply(TEXT["unavailable"], transfer=True)
        caller_hash = call["caller_hash"]
        matches = (retailer is not None and hmac.compare_digest(
            self._pseudonym("caller", normalise_msisdn(retailer.registered_msisdn)), caller_hash))
        if retailer is not None and matches and retailer.status != "ACTIVE":
            self._update(connection, call, identity_state="LOCKED", disposition=f"transfer:{AGENT_QUEUE}")
            return self._reply(TEXT["suspended"], transfer=True)
        if not matches:
            # One message for unknown ID and wrong number, so the line cannot be used to discover IDs.
            self._failure(connection, call, "ID_OR_NUMBER_MISMATCH", code_hash)
            attempts = call["id_attempts"] + 1
            self._update(connection, call, id_attempts=attempts, retailer_code_hash=code_hash)
            if attempts >= MAX_ID_ATTEMPTS:
                self._update(connection, call, identity_state="LOCKED", disposition=f"transfer:{AGENT_QUEUE}")
                return self._reply(TEXT["locked"], transfer=True)
            return self._reply(TEXT["id_retry"], keypad=self._id_keypad())
        self._update(connection, call, identity_state="VERIFIED_CALLER", retailer_id=retailer.id,
                     retailer_code_hash=code_hash, id_attempts=0)
        logger.info(json.dumps({"event": "retail_identity_verified", "phone_call_id": str(call["id"]),
                                "level": "caller"}))
        pending = call.get("pending_intent")
        if pending:
            count = call.get("pending_count")
            self._update(connection, call, pending_intent=None, pending_count=None)
            served = self._serve(connection, call, RetailIntent(pending), count)
            served["reply_text"] = f"Thank you, {retailer.shop_name}. {served['reply_text']}"
            served["speech_text"] = served["reply_text"]
            return served
        return self._reply(TEXT["verified"].format(shop=retailer.shop_name))

    def _keypad_otp(self, connection, call: dict, digits: str) -> dict[str, Any]:
        if call["identity_state"] != "AWAITING_OTP":
            return self._reply(TEXT["help"])
        if not digits:
            return self._reply(TEXT["otp_timeout"], keypad=self._otp_keypad())
        registered = self._registered_number(call)
        if call["otp_expires_at"] is None or call["otp_expires_at"] <= _now():
            return self._send_otp(connection, call, registered) | {
                "reply_text": TEXT["otp_expired"].format(last4=mask_msisdn(registered)[-4:]),
                "speech_text": TEXT["otp_expired"].format(last4=mask_msisdn(registered)[-4:])}
        expected = call["otp_hash"] or ""
        if not hmac.compare_digest(self._pseudonym(f"otp:{call['id']}", digits), expected):
            attempts = call["otp_attempts"] + 1
            self._failure(connection, call, "OTP_MISMATCH", call["retailer_code_hash"])
            self._update(connection, call, otp_attempts=attempts)
            if attempts >= MAX_OTP_ATTEMPTS:
                self._update(connection, call, identity_state="LOCKED", otp_hash=None,
                             disposition=f"transfer:{AGENT_QUEUE}")
                return self._reply(TEXT["locked"], transfer=True)
            return self._reply(TEXT["otp_retry"], keypad=self._otp_keypad())
        self._update(connection, call, identity_state="VERIFIED_STRONG", otp_hash=None, otp_expires_at=None)
        logger.info(json.dumps({"event": "retail_identity_verified", "phone_call_id": str(call["id"]),
                                "level": "strong"}))
        return self._propose_pin_reset(connection, call)

    def _keypad_decision(self, connection, call: dict, digits: str, proposal_id: str | None,
                         proposal_hash: str | None) -> dict[str, Any]:
        try:
            action_id = UUID(str(proposal_id))
        except (TypeError, ValueError):
            return self._reply(TEXT["help"])
        offer = connection.execute(text("""
            SELECT * FROM resolve.retail_actions WHERE id=:id AND phone_call_id=:call FOR UPDATE
        """), {"id": action_id, "call": call["id"]}).mappings().one_or_none()
        if offer is None or not proposal_hash or not hmac.compare_digest(offer["proposal_hash"], proposal_hash):
            return self._reply(TEXT["help"])
        if offer["status"] != "PROPOSED":
            return self._reply(self._outcome_text(dict(offer)), operation_status=self._op_status(offer["status"]))
        now = _now()
        if offer["expires_at"] <= now:
            connection.execute(text("UPDATE resolve.retail_actions SET status='EXPIRED' WHERE id=:id"), {"id": action_id})
            return self._reply(f"{TEXT['offer_expired']} {TEXT['anything_else']}")
        if digits == "2":
            connection.execute(text("UPDATE resolve.retail_actions SET status='DECLINED',decided_at=:now WHERE id=:id"),
                               {"now": now, "id": action_id})
            return self._reply(f"{TEXT['pin_declined']} {TEXT['anything_else']}")
        if digits != "1":
            return self._offer_reply(dict(offer), retry=True)
        if call["identity_state"] != "VERIFIED_STRONG":
            return self._reply(TEXT["locked"], transfer=True)
        connection.execute(text("UPDATE resolve.retail_actions SET status='PENDING',decided_at=:now WHERE id=:id"),
                           {"now": now, "id": action_id})
        status, reference, error, delivered = "UNKNOWN", None, None, None
        try:
            result = self._provider.reset_pin(call["sandbox_id"], call["retailer_id"],
                                              idempotency_key=offer["idempotency_key"], language=call["language"])
            status, reference, delivered = result.status, result.provider_reference, result.delivered_to_masked
        except RetailRejected as exc:
            status, error = "FAILED", str(exc)[:80]
        except RetailUnavailable as exc:
            status, error = "UNKNOWN", str(exc)[:80]
        completed = _now()
        receipt = {
            "receipt_type": "RETAIL_ACTION", "action_id": str(action_id), "action_type": offer["action_type"],
            "phone_call_id": str(call["id"]), "caller_masked": call["caller_masked"],
            "consequences": offer["consequences"], "proposal_hash": offer["proposal_hash"],
            "confirmed_by": "KEYPAD", "decided_at": now.isoformat(), "completed_at": completed.isoformat(),
            "status": status, "provider_reference": reference, "delivered_to_masked": delivered, "error_code": error,
        }
        digest = hashlib.sha256(json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        connection.execute(text("""
            UPDATE resolve.retail_actions SET status=:status,completed_at=:completed,provider_reference=:ref,
              error_code=:error,receipt=CAST(:receipt AS jsonb),receipt_digest=:digest WHERE id=:id
        """), {"status": status, "completed": completed, "ref": reference, "error": error,
               "receipt": json.dumps(receipt), "digest": digest, "id": action_id})
        logger.info(json.dumps({"event": "retail_action", "action_id": str(action_id), "status": status,
                                "error_code": error}))
        offer = dict(offer) | {"status": status, "receipt_digest": digest, "delivered_to_masked": delivered}
        if status == "SUCCEEDED":
            return self._reply(f"{self._outcome_text(offer)} {TEXT['anything_else']}", operation_status="SUCCEEDED")
        self._update(connection, call, disposition=f"transfer:{AGENT_QUEUE}")
        return self._reply(self._outcome_text(offer), operation_status=status, transfer=True)

    @staticmethod
    def _op_status(status: str) -> str | None:
        return {"PENDING": "PENDING", "SUCCEEDED": "SUCCEEDED", "FAILED": "FAILED", "UNKNOWN": "UNKNOWN"}.get(status)

    def _outcome_text(self, offer: dict) -> str:
        status = offer["status"]
        if status == "SUCCEEDED":
            last4 = (offer.get("delivered_to_masked") or "")[-4:]
            if not last4 and isinstance(offer.get("receipt"), dict):
                last4 = (offer["receipt"].get("delivered_to_masked") or "")[-4:]
            return TEXT["pin_done"].format(last4=last4, receipt=(offer.get("receipt_digest") or "")[:8].upper())
        if status == "FAILED":
            return TEXT["pin_failed"]
        if status == "DECLINED":
            return TEXT["pin_declined"]
        if status == "EXPIRED":
            return TEXT["offer_expired"]
        return TEXT["pin_unknown"]

    # -- lifecycle ---------------------------------------------------------------------
    def record_lifecycle(self, *, binding_id: UUID, voice_session_id: str, event_id: str, event_type: str,
                         details: dict, request_hash: str) -> dict[str, Any]:
        with self._engine.begin() as connection:
            row = connection.execute(text(
                "SELECT id,ended_at FROM resolve.phone_calls WHERE id=:id AND voice_session_id=:session FOR UPDATE"),
                {"id": binding_id, "session": voice_session_id}).mappings().one_or_none()
            if row is None:
                raise PhoneCallNotFound(str(binding_id))
            prior = self._event(connection, call_id=binding_id, event_id=event_id, kind="LIFECYCLE", request_hash=request_hash)
            if prior is not None:
                return prior
            ack = {"accepted": True, "event_id": event_id}
            if event_type == "usage" and isinstance(details.get("usage"), dict):
                usage = details["usage"]
                try:
                    cost = price(usage)
                except (KeyError, ValueError, TypeError):
                    cost = None
                connection.execute(text("""
                    UPDATE resolve.phone_calls SET duration_seconds=:duration,prompt_tokens=:prompt,
                      response_tokens=:response,usage=CAST(:usage AS jsonb),cost_usd_micros=:usd,
                      cost_lkr_cents=:lkr,price_version=:version WHERE id=:id
                """), {"duration": int(details.get("duration_seconds") or 0),
                       "prompt": int(usage.get("prompt_tokens") or 0), "response": int(usage.get("response_tokens") or 0),
                       "usage": json.dumps(usage), "usd": cost.usd_micros if cost else None,
                       "lkr": cost.lkr_cents if cost else None, "version": cost.price_version if cost else None,
                       "id": binding_id})
            if event_type == "disconnected" and row["ended_at"] is None:
                connection.execute(text("""
                    UPDATE resolve.phone_calls SET ended_at=:now,disposition=COALESCE(disposition,'hangup') WHERE id=:id
                """), {"now": _now(), "id": binding_id})
            safe = {k: v for k, v in details.items() if k in {"duration_seconds", "error_type", "connected_at",
                                                             "ended_at", "usage"}}
            self._record(connection, call_id=binding_id, event_id=event_id, kind="LIFECYCLE",
                         request_hash=request_hash, intent=event_type, detail=safe, response=ack)
            return ack
