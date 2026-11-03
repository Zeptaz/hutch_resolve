"""HTTP adapter for HUTCH's retailer platform (``RETAIL_PROVIDER=http``).

HUTCH has not yet shared its retailer API, so the paths below are the
*integration contract we propose*; mapping them onto the real endpoints is one
file's work once the specification arrives. What is fixed regardless of the
real API:

* bearer-token (or mTLS, terminated by the platform gateway) authentication;
* short connect/read timeouts, no automatic retries of a PIN reset;
* ``Idempotency-Key`` on the PIN reset, so a retry after a timeout cannot issue
  a second PIN;
* HTTP status mapped to ``RetailUnavailable`` (retry/transfer) or
  ``RetailRejected`` (terminal), exactly like the HubSpot adapter.

Proposed contract (JSON):
  GET  /retailers?code={retailer_code}            -> {id, retailer_code, shop_name, registered_msisdn, preferred_language, status}
  GET  /retailers/{id}                             -> same shape
  GET  /retailers/{id}/wallet                      -> {balance_minor, currency, as_of}
  GET  /retailers/{id}/transactions?limit={n<=10}  -> {items: [{id, occurred_at, kind, amount_minor, counterparty_masked, reference}]}
  POST /retailers/{id}/pin-resets  (Idempotency-Key, body {language}) -> {status, delivered_to_masked, reference, completed_at}
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from .retail import PinResetResult, Retailer, RetailRejected, RetailUnavailable, WalletBalance, WalletTransaction


@dataclass(frozen=True, slots=True)
class HttpRetailConfig:
    base_url: str
    token: str
    connect_timeout: float = 2.0
    read_timeout: float = 5.0

    @classmethod
    def from_environment(cls) -> HttpRetailConfig:
        base = os.getenv("RETAIL_HTTP_BASE_URL", "").strip().rstrip("/")
        token = os.getenv("RETAIL_HTTP_TOKEN", "").strip()
        if not base or not token:
            raise RuntimeError("RETAIL_HTTP_BASE_URL and RETAIL_HTTP_TOKEN must be set when RETAIL_PROVIDER=http")
        parts = urlsplit(base)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.query:
            raise RuntimeError("RETAIL_HTTP_BASE_URL must be an HTTPS URL without credentials or query")
        return cls(base, token, float(os.getenv("RETAIL_HTTP_CONNECT_TIMEOUT", "2")),
                   float(os.getenv("RETAIL_HTTP_READ_TIMEOUT", "5")))


class HttpRetailProvider:
    def __init__(self, config: HttpRetailConfig, transport: httpx.BaseTransport | None = None) -> None:
        self._http = httpx.Client(
            base_url=config.base_url,
            timeout=httpx.Timeout(config.read_timeout, connect=config.connect_timeout),
            headers={"Authorization": f"Bearer {config.token}", "Accept": "application/json"},
            transport=transport,
        )

    def close(self) -> None:
        self._http.close()

    def _request(self, method: str, path: str, *, not_found_ok: bool = False, **kwargs: Any) -> dict | None:
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.TimeoutException:
            raise RetailUnavailable("RETAIL_TIMEOUT") from None
        except httpx.HTTPError:
            raise RetailUnavailable("RETAIL_UNAVAILABLE") from None
        status = response.status_code
        if status == 404 and not_found_ok:
            return None
        if status == 429 or status >= 500:
            raise RetailUnavailable(f"RETAIL_HTTP_{status}")
        if status >= 400:
            raise RetailRejected(f"RETAIL_HTTP_{status}")
        try:
            body = response.json()
        except ValueError:
            raise RetailUnavailable("RETAIL_INVALID_RESPONSE") from None
        if not isinstance(body, dict):
            raise RetailUnavailable("RETAIL_INVALID_RESPONSE")
        return body

    def find_retailer(self, sandbox_id: UUID, retailer_code: str) -> Retailer | None:
        del sandbox_id
        return self._retailer(self._request("GET", "/retailers", params={"code": retailer_code}, not_found_ok=True))

    def get_retailer(self, sandbox_id: UUID, retailer_id: UUID) -> Retailer | None:
        del sandbox_id
        return self._retailer(self._request("GET", f"/retailers/{retailer_id}", not_found_ok=True))

    @staticmethod
    def _retailer(body: dict | None) -> Retailer | None:
        if body is None:
            return None
        try:
            return Retailer(UUID(str(body["id"])), str(body["retailer_code"]), str(body["shop_name"]),
                            str(body["registered_msisdn"]), str(body.get("preferred_language", "en")),
                            str(body["status"]))
        except (KeyError, ValueError) as exc:
            raise RetailUnavailable("RETAIL_INVALID_RESPONSE") from exc

    def get_balance(self, sandbox_id: UUID, retailer_id: UUID) -> WalletBalance:
        del sandbox_id
        body = self._request("GET", f"/retailers/{retailer_id}/wallet")
        try:
            return WalletBalance(int(body["balance_minor"]), str(body["currency"]),
                                 datetime.fromisoformat(str(body["as_of"])))
        except (KeyError, ValueError, TypeError) as exc:
            raise RetailUnavailable("RETAIL_INVALID_RESPONSE") from exc

    def list_transactions(self, sandbox_id: UUID, retailer_id: UUID, limit: int) -> list[WalletTransaction]:
        del sandbox_id
        body = self._request("GET", f"/retailers/{retailer_id}/transactions", params={"limit": max(1, min(limit, 10))})
        try:
            return [WalletTransaction(str(item["id"]), datetime.fromisoformat(str(item["occurred_at"])),
                                      str(item["kind"]), int(item["amount_minor"]),
                                      item.get("counterparty_masked"), str(item.get("reference", "")))
                    for item in body["items"]]
        except (KeyError, ValueError, TypeError) as exc:
            raise RetailUnavailable("RETAIL_INVALID_RESPONSE") from exc

    def reset_pin(self, sandbox_id: UUID, retailer_id: UUID, *, idempotency_key: UUID,
                  language: str) -> PinResetResult:
        del sandbox_id
        body = self._request("POST", f"/retailers/{retailer_id}/pin-resets", json={"language": language},
                             headers={"Idempotency-Key": str(idempotency_key)})
        try:
            return PinResetResult(str(body["status"]), str(body["delivered_to_masked"]), str(body["reference"]),
                                  datetime.fromisoformat(str(body["completed_at"])))
        except (KeyError, ValueError, TypeError) as exc:
            raise RetailUnavailable("RETAIL_INVALID_RESPONSE") from exc
