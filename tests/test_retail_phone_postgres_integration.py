"""Opt-in end-to-end test of the retail hotline against a disposable migrated PostgreSQL.

Drives the signed integration API exactly as the Voice telephony gateway does:
open a call, speak, type a retailer ID, request a PIN reset, read the one-time
code from the sandbox SMS outbox, confirm with keypad 1, then check the PIN
really changed, the new PIN reached the outbox, and no secret was stored in the
call's event history.
"""

from __future__ import annotations

import os
import re
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from backend.resolve.app.config import Settings
from backend.resolve.app.database import Database
from backend.resolve.app.main import create_app
from backend.resolve.app.voice_security import canonical_json, signed_headers
from backend.resolve.providers.retail import decrypt_outbox_body, verify_pin

pytestmark = pytest.mark.skipif(
    not (os.getenv("RETAIL_IT_DATABASE_URL") and os.getenv("RETAIL_IT_SANDBOX_URL")),
    reason="requires disposable migrated PostgreSQL (RETAIL_IT_DATABASE_URL, RETAIL_IT_SANDBOX_URL)",
)

VOICE_SECRET = b"retail-phone-postgres-test-secret-value-32-bytes+"
APP_SECRET = b"retail-phone-postgres-app-secret-value-32-bytes+++"
RETAIL_KEY = b"0123456789abcdef0123456789abcdef"


def fresh_retailer(engine, service, *, skip: str | None = None) -> dict:
    """An active retailer whose ID has no recent failed checks (lockouts persist across calls by design)."""
    with engine.connect() as connection:
        rows = connection.execute(text(
            "SELECT retailer_code,registered_msisdn,shop_name FROM sandbox.retailers WHERE status='ACTIVE' "
            "ORDER BY retailer_code")).all()
        for code, msisdn, shop in rows:
            if code == skip:
                continue
            failures = connection.execute(text("""
                SELECT count(*) FROM resolve.retail_identity_failures
                WHERE retailer_code_hash=:h AND created_at>now()-interval '30 minutes'
            """), {"h": service._pseudonym("retailer_code", code)}).scalar_one()
            if failures == 0:
                return {"code": code, "msisdn": msisdn, "shop": shop}
    pytest.skip("every seeded retailer has recent failed checks; reset the test database")


def random_caller() -> str:
    return "+9477" + str(uuid4().int)[:7]


class NoModel:
    """Rules only: the test must not depend on a language model."""


def _settings(url: str, sandbox_url: str) -> Settings:
    return Settings(database_url=url, app_origins=frozenset({"http://localhost:5173"}), app_secret_key=APP_SECRET,
                    cookie_secure=False, session_minutes=30, demo_identities={}, sandbox_database_url=sandbox_url,
                    voice_base_url="http://voice.test", voice_hmac_secret=VOICE_SECRET,
                    retail_enabled=True, retail_provider="mock", retail_secret=RETAIL_KEY,
                    retail_hotline_numbers=frozenset({"1717"}))


class Gateway:
    """Signs requests like Voice's telephony worker."""

    def __init__(self, client: TestClient) -> None:
        self.client = client
        self.binding = self.session = None

    def post(self, path: str, payload: dict, *, expect: int = 200):
        body = canonical_json(payload)
        response = self.client.post(path, content=body, headers=signed_headers(VOICE_SECRET, payload["event_id"], body))
        assert response.status_code == expect, response.text
        return response.json(), payload

    def open(self, caller: str, *, call_id: str | None = None) -> dict:
        data, _ = self.post("/api/v1/integrations/telephony/sessions", {
            "event_id": str(uuid4()), "call_id": call_id or str(uuid4()), "caller_number": caller, "dialed_number": "1717"})
        self.binding, self.session = data["binding_id"], data["voice_session_id"]
        return data

    def say(self, transcript: str, language: str = "en") -> dict:
        return self.post("/api/v1/integrations/voice/turns", {
            "binding_id": self.binding, "voice_session_id": self.session, "event_id": str(uuid4()),
            "turn_id": str(uuid4()), "transcript": transcript, "language": language, "is_final": True,
            "presented_proposal_id": None, "presented_proposal_hash": None})[0]

    def keypad(self, purpose: str, digits: str, proposal: dict | None = None, *, event_id: str | None = None):
        return self.post("/api/v1/integrations/telephony/keypad", {
            "binding_id": self.binding, "voice_session_id": self.session, "event_id": event_id or str(uuid4()),
            "purpose": purpose, "digits": digits,
            "proposal_id": proposal["proposal_id"] if proposal else None,
            "proposal_hash": proposal["proposal_hash"] if proposal else None})


def _latest_sms(engine, template: str) -> str:
    with engine.connect() as connection:
        row = connection.execute(text("""
            SELECT id,body_encrypted FROM sandbox.sms_outbox WHERE template=:t ORDER BY created_at DESC LIMIT 1
        """), {"t": template}).mappings().one()
    return decrypt_outbox_body(RETAIL_KEY, bytes(row["body_encrypted"]), str(row["id"]))


def test_retailer_checks_balance_and_transactions_then_resets_pin_by_keypad():
    url, sandbox_url = os.environ["RETAIL_IT_DATABASE_URL"], os.environ["RETAIL_IT_SANDBOX_URL"]
    engine, sandbox = create_engine(url), create_engine(sandbox_url)
    app = create_app(database=Database(engine), settings=_settings(url, sandbox_url))
    app.state  # noqa: B018 - lifespan builds the retail service
    with TestClient(app) as client:
        client.app.state.retail_classifier._model = None
        RETAILER = fresh_retailer(engine, client.app.state.retail_phone)
        gw = Gateway(client)
        opening = gw.open(RETAILER["msisdn"])
        assert opening["opening"]["keypad"]["purpose"] == "retailer_id"
        assert "AI assistant" in opening["opening"]["reply_text"]

        # Asked before identifying: remembered, then answered once the ID is typed.
        early = gw.say("what's my wallet balance?")
        assert early["keypad"]["purpose"] == "retailer_id" and "balance" not in early["reply_text"].lower()
        verified, _ = gw.keypad("retailer_id", RETAILER["code"])
        with engine.connect() as connection:
            balance = connection.execute(text("""
                SELECT w.balance_minor FROM sandbox.retail_wallets w JOIN sandbox.retailers r ON r.id=w.retailer_id
                WHERE r.retailer_code=:code"""), {"code": RETAILER["code"]}).scalar_one()
        assert RETAILER["shop"] in verified["reply_text"]
        assert f"LKR {balance / 100:,.2f}" in verified["reply_text"]

        txns = gw.say("read my last three transactions")
        assert "last 3 wallet transactions" in txns["reply_text"]

        otp_prompt = gw.say("I forgot my PIN, please reset it")
        assert otp_prompt["keypad"]["purpose"] == "otp" and otp_prompt["reply_text"].endswith("keypad.")
        otp = "".join(ch for ch in _latest_sms(sandbox, "retail_otp") if ch.isdigit())[:6]

        wrong, _ = gw.keypad("otp", "000000" if otp != "000000" else "111111")
        assert wrong["keypad"]["purpose"] == "otp"
        offer, _ = gw.keypad("otp", otp)
        assert offer["proposal"]["action_type"] == "RESET_RETAILER_PIN"
        assert offer["keypad"]["purpose"] == "decision"

        decision = {"proposal_id": offer["keypad"]["proposal_id"], "proposal_hash": offer["keypad"]["proposal_hash"]}
        event = str(uuid4())
        done, _ = gw.keypad("decision", "1", decision, event_id=event)
        assert done["operation_status"] == "SUCCEEDED" and f"ending {RETAILER['msisdn'][-4:]}" in done["reply_text"]
        replay, _ = gw.keypad("decision", "1", decision, event_id=event)
        assert replay == done  # same event replays; the PIN is reset once
        gw.post("/api/v1/integrations/telephony/keypad", {
            "binding_id": gw.binding, "voice_session_id": gw.session, "event_id": event, "purpose": "decision",
            "digits": "2", **decision}, expect=409)

        new_pin = "".join(ch for ch in _latest_sms(sandbox, "retail_new_pin").split("is ")[1] if ch.isdigit())[:4]
        with engine.connect() as connection:
            stored = connection.execute(text("SELECT pin_hash FROM sandbox.retailers WHERE retailer_code=:c"),
                                        {"c": RETAILER["code"]}).scalar_one()
            history = connection.execute(text("""
                SELECT detail::text || COALESCE(response::text,'') FROM resolve.phone_events e
                JOIN resolve.phone_calls c ON c.id=e.phone_call_id WHERE c.id=:binding
            """), {"binding": gw.binding}).scalars().all()
            action = connection.execute(text("""
                SELECT status,receipt_digest,receipt FROM resolve.retail_actions WHERE phone_call_id=:b
            """), {"b": gw.binding}).mappings().one()
        assert verify_pin(new_pin, stored)
        assert action["status"] == "SUCCEEDED" and len(action["receipt_digest"]) == 64
        # Strip UUIDs and timestamps (they contain digit runs), then look for the secrets as whole numbers.
        blob = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|\d{4}-\d{2}-\d{2}T[\d:.+]+",
                      " ", " ".join(history))
        for secret in (otp, new_pin, RETAILER["code"]):
            assert not re.search(rf"(?<!\d){secret}(?!\d)", blob)

        bye = gw.say("no thanks, that's all")
        assert bye["end_session"] is True
        gw.post("/api/v1/integrations/voice/events", {
            "binding_id": gw.binding, "voice_session_id": gw.session, "event_id": str(uuid4()),
            "event_type": "usage", "details": {"duration_seconds": 95, "usage": {
                "prompt_tokens": 9200, "response_tokens": 1500, "prompt_by_modality": {"AUDIO": 1500, "TEXT": 7700},
                "response_by_modality": {"AUDIO": 1500}, "model": "test", "channel": "phone"}}})
        ack, _ = gw.post("/api/v1/integrations/voice/events", {
            "binding_id": gw.binding, "voice_session_id": gw.session, "event_id": str(uuid4()),
            "event_type": "disconnected", "details": {"ended_at": 1}})
        assert ack["accepted"] is True
        with engine.connect() as connection:
            call = connection.execute(text(
                "SELECT duration_seconds,cost_lkr_cents,price_version,ended_at,disposition FROM resolve.phone_calls WHERE id=:b"),
                {"b": gw.binding}).mappings().one()
        assert call["duration_seconds"] == 95 and call["cost_lkr_cents"] > 0 and call["price_version"]
        assert call["ended_at"] is not None and call["disposition"] == "hangup"


def test_wrong_number_or_unknown_id_locks_after_three_tries_and_transfers():
    url, sandbox_url = os.environ["RETAIL_IT_DATABASE_URL"], os.environ["RETAIL_IT_SANDBOX_URL"]
    engine = create_engine(url)
    app = create_app(database=Database(engine), settings=_settings(url, sandbox_url))
    with TestClient(app) as client:
        client.app.state.retail_classifier._model = None
        retailer = fresh_retailer(engine, client.app.state.retail_phone)
        gw = Gateway(client)
        gw.open(random_caller())  # not this retailer's registered number
        first, _ = gw.keypad("retailer_id", retailer["code"])
        second, _ = gw.keypad("retailer_id", "999999")
        assert first["reply_text"] == second["reply_text"]  # no hint whether the ID exists
        third, _ = gw.keypad("retailer_id", retailer["code"])
        assert third["transfer_to"] == "retail_agents" and third["keypad"] is None
        later = gw.say("what's my balance")
        assert later["transfer_to"] == "retail_agents" and "LKR" not in later["reply_text"]


def test_suspended_retailer_is_sent_to_an_agent():
    url, sandbox_url = os.environ["RETAIL_IT_DATABASE_URL"], os.environ["RETAIL_IT_SANDBOX_URL"]
    engine = create_engine(url)
    with engine.connect() as connection:
        code, number = connection.execute(text(
            "SELECT retailer_code,registered_msisdn FROM sandbox.retailers WHERE status='SUSPENDED' LIMIT 1")).one()
    app = create_app(database=Database(engine), settings=_settings(url, sandbox_url))
    with TestClient(app) as client:
        client.app.state.retail_classifier._model = None
        gw = Gateway(client)
        gw.open(number)
        reply, _ = gw.keypad("retailer_id", code)
        assert reply["transfer_to"] == "retail_agents" and "not active" in reply["reply_text"]


def test_calls_to_numbers_that_are_not_the_hotline_are_refused():
    url, sandbox_url = os.environ["RETAIL_IT_DATABASE_URL"], os.environ["RETAIL_IT_SANDBOX_URL"]
    app = create_app(database=Database(create_engine(url)), settings=_settings(url, sandbox_url))
    with TestClient(app) as client:
        gw = Gateway(client)
        gw.post("/api/v1/integrations/telephony/sessions", {
            "event_id": str(uuid4()), "call_id": str(uuid4()), "caller_number": random_caller(),
            "dialed_number": "999"}, expect=404)


def test_agent_sees_phone_calls_with_masked_callers_and_metrics_are_restricted():
    url, sandbox_url = os.environ["RETAIL_IT_DATABASE_URL"], os.environ["RETAIL_IT_SANDBOX_URL"]
    engine = create_engine(url)
    app = create_app(database=Database(engine), settings=_settings(url, sandbox_url))
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        client.app.state.retail_classifier._model = None
        gw = Gateway(client)
        caller = random_caller()
        gw.open(caller)
        from backend.resolve.app.phone_api import call_detail, list_calls
        calls = list_calls(engine, 20)
        mine = next(c for c in calls if c["id"] == gw.binding)
        assert mine["caller_masked"].endswith(caller[-4:]) and caller not in str(mine)
        assert call_detail(engine, UUID(gw.binding))["timeline"][0]["kind"] == "OPENING"
        metrics = client.get("/api/v1/metrics")
        assert metrics.status_code == 200 and "hotline_calls_24h" in metrics.text
        assert client.get("/api/v1/agent/phone-calls").status_code == 401
    with TestClient(app, client=("10.9.9.9", 50000)) as client:
        assert client.get("/api/v1/metrics").status_code == 403
