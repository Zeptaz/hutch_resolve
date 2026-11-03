"""Retail wallet provider boundary for the retail hotline.

``RetailWalletProvider`` is what Resolve needs from HUTCH's retailer platform:
look up a retailer, read the wallet balance and recent transactions, and reset
the wallet PIN. Two implementations follow the CRM pattern (crm.py/hubspot.py):

* ``PostgresRetailProvider``: the synthetic sandbox used for development, demos
  and load tests (tables ``sandbox.retailers``, ``retail_wallets``,
  ``retail_transactions``, ``retail_pin_resets``, ``sms_outbox``).
* ``HttpRetailProvider`` (retail_http.py): the adapter for HUTCH's real API,
  selected with ``RETAIL_PROVIDER=http``.

PIN handling: Resolve never generates, sees or stores a retailer's new PIN.
``reset_pin`` asks the platform to issue one and deliver it by SMS to the
registered number. The sandbox does exactly that: it generates the PIN, stores
only its scrypt hash and writes the SMS to an encrypted outbox.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID, uuid4

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import Engine, text

# scrypt parameters (RFC 7914): N=2^15, r=8, p=1 uses 32 MiB and ~50 ms per hash,
# within OWASP's password-storage guidance. A 4-6 digit PIN has little entropy, so
# lockout after a few failures is the main control; slow hashing protects a dump.
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 15, 8, 1


def hash_pin(pin: str, *, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(pin.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P,
                            maxmem=64 * 1024 * 1024, dklen=32)
    return "scrypt${}${}${}${}${}".format(SCRYPT_N, SCRYPT_R, SCRYPT_P,
                                          base64.b64encode(salt).decode(), base64.b64encode(digest).decode())


def verify_pin(pin: str, encoded: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = encoded.split("$")
        if scheme != "scrypt":
            return False
        candidate = hashlib.scrypt(pin.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                                   maxmem=64 * 1024 * 1024, dklen=32)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(candidate, base64.b64decode(digest))


class RetailUnavailable(Exception):
    """Transient: the retailer platform could not be reached or timed out. Safe to retry."""


class RetailRejected(Exception):
    """Terminal: the platform refused the request (unknown retailer, suspended, invalid)."""


@dataclass(frozen=True, slots=True)
class Retailer:
    id: UUID
    retailer_code: str
    shop_name: str
    registered_msisdn: str
    preferred_language: str
    status: str  # ACTIVE | SUSPENDED

    @property
    def masked_msisdn(self) -> str:
        return mask_msisdn(self.registered_msisdn)


@dataclass(frozen=True, slots=True)
class WalletBalance:
    amount_minor: int
    currency: str
    as_of: datetime


@dataclass(frozen=True, slots=True)
class WalletTransaction:
    id: str
    occurred_at: datetime
    kind: str  # RELOAD_SALE | COMMISSION | WALLET_TOPUP | REVERSAL
    amount_minor: int  # signed: negative leaves the wallet
    counterparty_masked: str | None
    reference: str


@dataclass(frozen=True, slots=True)
class PinResetResult:
    status: str  # SUCCEEDED | FAILED
    delivered_to_masked: str
    provider_reference: str
    completed_at: datetime


def mask_msisdn(number: str) -> str:
    digits = "".join(ch for ch in number if ch.isdigit())
    return "*" * max(0, len(digits) - 4) + digits[-4:]


def normalise_msisdn(number: str) -> str:
    """Compare Sri Lankan mobile numbers in one form: +94 followed by 9 digits."""
    digits = "".join(ch for ch in number if ch.isdigit())
    if digits.startswith("0") and len(digits) == 10:
        digits = "94" + digits[1:]
    if len(digits) == 9:
        digits = "94" + digits
    return "+" + digits


class RetailWalletProvider(Protocol):
    def find_retailer(self, sandbox_id: UUID, retailer_code: str) -> Retailer | None: ...

    def get_retailer(self, sandbox_id: UUID, retailer_id: UUID) -> Retailer | None: ...

    def get_balance(self, sandbox_id: UUID, retailer_id: UUID) -> WalletBalance: ...

    def list_transactions(self, sandbox_id: UUID, retailer_id: UUID, limit: int) -> list[WalletTransaction]: ...

    def reset_pin(self, sandbox_id: UUID, retailer_id: UUID, *, idempotency_key: UUID,
                  language: str) -> PinResetResult: ...


class SmsProvider(Protocol):
    def send(self, sandbox_id: UUID, *, msisdn: str, template: str, redacted_body: str,
             secret_body: str, idempotency_key: UUID) -> str: ...


def _encrypt(key: bytes, plaintext: str, associated: str) -> bytes:
    nonce = secrets.token_bytes(12)
    return nonce + AESGCM(key).encrypt(nonce, plaintext.encode(), associated.encode())


def decrypt_outbox_body(key: bytes, encrypted: bytes, associated: str) -> str:
    """Testers' helper: read a sandbox SMS (for example the new PIN) back from the outbox."""
    return AESGCM(key).decrypt(encrypted[:12], encrypted[12:], associated.encode()).decode()


class OutboxSmsProvider:
    """Sandbox SMS: the message is written to ``sandbox.sms_outbox``, its body encrypted."""

    def __init__(self, write_engine: Engine, encryption_key: bytes) -> None:
        if len(encryption_key) != 32:
            raise ValueError("SMS outbox key must be 32 bytes")
        self._engine, self._key = write_engine, encryption_key

    def send(self, sandbox_id: UUID, *, msisdn: str, template: str, redacted_body: str,
             secret_body: str, idempotency_key: UUID) -> str:
        message_id = uuid4()
        with self._engine.begin() as connection:
            row = connection.execute(text("""
                INSERT INTO sandbox.sms_outbox(id,sandbox_id,msisdn,template,body_redacted,body_encrypted,idempotency_key,created_at)
                VALUES (:id,:sandbox,:msisdn,:template,:redacted,:encrypted,:key,:now)
                ON CONFLICT (sandbox_id,idempotency_key) DO NOTHING
                RETURNING id
            """), {"id": message_id, "sandbox": sandbox_id, "msisdn": msisdn, "template": template,
                   "redacted": redacted_body, "encrypted": _encrypt(self._key, secret_body, str(message_id)),
                   "key": idempotency_key, "now": datetime.now(UTC)}).scalar_one_or_none()
            if row is None:
                row = connection.execute(text("SELECT id FROM sandbox.sms_outbox WHERE sandbox_id=:s AND idempotency_key=:k"),
                                         {"s": sandbox_id, "k": idempotency_key}).scalar_one()
        return str(row)


PIN_SMS = {
    "en": "HUTCH retailer wallet: your new PIN is {pin}. Change it after your next sale. HUTCH will never ask for your PIN.",
    "si": "HUTCH retailer wallet: ඔබේ නව PIN අංකය {pin}. HUTCH කිසි විටෙක ඔබේ PIN අංකය අසන්නේ නැත.",
    "ta": "HUTCH retailer wallet: உங்கள் புதிய PIN {pin}. HUTCH ஒருபோதும் உங்கள் PIN-ஐக் கேட்காது.",
}


class PostgresRetailProvider:
    """Synthetic retailer platform on the sandbox schema (reads as the app role, writes as the sandbox role)."""

    def __init__(self, read_engine: Engine, write_engine: Engine | None, outbox_key: bytes | None) -> None:
        if outbox_key is not None and len(outbox_key) != 32:
            raise ValueError("SMS outbox key must be 32 bytes")
        self._read, self._write, self._outbox_key = read_engine, write_engine, outbox_key

    def find_retailer(self, sandbox_id: UUID, retailer_code: str) -> Retailer | None:
        with self._read.connect() as connection:
            row = connection.execute(text("""
                SELECT id,retailer_code,shop_name,registered_msisdn,preferred_language,status
                FROM sandbox.retailers WHERE sandbox_id=:sandbox AND retailer_code=:code
            """), {"sandbox": sandbox_id, "code": retailer_code}).mappings().one_or_none()
        return Retailer(**row) if row else None

    def get_retailer(self, sandbox_id: UUID, retailer_id: UUID) -> Retailer | None:
        with self._read.connect() as connection:
            row = connection.execute(text("""
                SELECT id,retailer_code,shop_name,registered_msisdn,preferred_language,status
                FROM sandbox.retailers WHERE sandbox_id=:sandbox AND id=:id
            """), {"sandbox": sandbox_id, "id": retailer_id}).mappings().one_or_none()
        return Retailer(**row) if row else None

    def get_balance(self, sandbox_id: UUID, retailer_id: UUID) -> WalletBalance:
        with self._read.connect() as connection:
            row = connection.execute(text("""
                SELECT balance_minor,currency,updated_at FROM sandbox.retail_wallets
                WHERE sandbox_id=:sandbox AND retailer_id=:retailer
            """), {"sandbox": sandbox_id, "retailer": retailer_id}).mappings().one_or_none()
        if row is None:
            raise RetailRejected("wallet not found")
        return WalletBalance(int(row["balance_minor"]), row["currency"], row["updated_at"])

    def list_transactions(self, sandbox_id: UUID, retailer_id: UUID, limit: int) -> list[WalletTransaction]:
        limit = max(1, min(int(limit), 10))
        with self._read.connect() as connection:
            rows = connection.execute(text("""
                SELECT id,occurred_at,kind,amount_minor,counterparty_masked,reference
                FROM sandbox.retail_transactions WHERE sandbox_id=:sandbox AND retailer_id=:retailer
                ORDER BY occurred_at DESC, id DESC LIMIT :limit
            """), {"sandbox": sandbox_id, "retailer": retailer_id, "limit": limit}).mappings().all()
        return [WalletTransaction(str(r["id"]), r["occurred_at"], r["kind"], int(r["amount_minor"]),
                                  r["counterparty_masked"], r["reference"]) for r in rows]

    def reset_pin(self, sandbox_id: UUID, retailer_id: UUID, *, idempotency_key: UUID,
                  language: str) -> PinResetResult:
        if self._write is None or self._outbox_key is None:
            raise RetailUnavailable("sandbox writer is not configured")
        now = datetime.now(UTC)
        with self._write.begin() as connection:
            prior = connection.execute(text("""
                SELECT status,delivered_to_masked,id,completed_at FROM sandbox.retail_pin_resets
                WHERE sandbox_id=:sandbox AND idempotency_key=:key FOR UPDATE
            """), {"sandbox": sandbox_id, "key": idempotency_key}).mappings().one_or_none()
            if prior is not None:
                return PinResetResult(prior["status"], prior["delivered_to_masked"], str(prior["id"]), prior["completed_at"])
            retailer = connection.execute(text("""
                SELECT registered_msisdn,status FROM sandbox.retailers
                WHERE sandbox_id=:sandbox AND id=:retailer FOR UPDATE
            """), {"sandbox": sandbox_id, "retailer": retailer_id}).mappings().one_or_none()
            if retailer is None or retailer["status"] != "ACTIVE":
                raise RetailRejected("retailer is not active")
            new_pin = f"{secrets.randbelow(10_000):04d}"
            connection.execute(text("""
                UPDATE sandbox.retailers SET pin_hash=:hash,pin_changed_at=:now WHERE sandbox_id=:sandbox AND id=:retailer
            """), {"hash": hash_pin(new_pin), "now": now, "sandbox": sandbox_id, "retailer": retailer_id})
            reset_id = uuid4()
            masked = mask_msisdn(retailer["registered_msisdn"])
            connection.execute(text("""
                INSERT INTO sandbox.retail_pin_resets(id,sandbox_id,retailer_id,idempotency_key,status,delivered_to_masked,completed_at)
                VALUES (:id,:sandbox,:retailer,:key,'SUCCEEDED',:masked,:now)
            """), {"id": reset_id, "sandbox": sandbox_id, "retailer": retailer_id, "key": idempotency_key,
                   "masked": masked, "now": now})
            # Transactional outbox: the new PIN hash and its SMS commit together, so a
            # crash can never leave a changed PIN that was not queued for delivery.
            body = PIN_SMS.get(language, PIN_SMS["en"])
            message_id = uuid4()
            connection.execute(text("""
                INSERT INTO sandbox.sms_outbox(id,sandbox_id,msisdn,template,body_redacted,body_encrypted,idempotency_key,created_at)
                VALUES (:id,:sandbox,:msisdn,'retail_new_pin',:redacted,:encrypted,:key,:now)
            """), {"id": message_id, "sandbox": sandbox_id, "msisdn": retailer["registered_msisdn"],
                   "redacted": body.format(pin="****"),
                   "encrypted": _encrypt(self._outbox_key, body.format(pin=new_pin), str(message_id)),
                   "key": idempotency_key, "now": now})
        del new_pin
        return PinResetResult("SUCCEEDED", masked, str(reset_id), now)
