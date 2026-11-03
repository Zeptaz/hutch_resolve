"""Price a call's model usage.

Prices are configuration, not code: ``MODEL_PRICING_JSON`` holds USD per million
tokens by direction and modality, with a version label, and ``LKR_PER_USD`` the
exchange rate. Each priced call stores the version it used, so a later price
change never rewrites the cost of past calls.

Defaults are Google list prices for the Gemini Live preview model used in the
pilot (checked 2026-11-03 against third-party listings of Google's table; Google bills audio at 25 tokens/s): audio in
$3.00, text in $0.75, audio out $12.00, text out $4.50 per million tokens. They
must be re-checked against the price page before quoting a client.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

DEFAULT_PRICING = {
    "version": "gemini-live-preview-2026-11-03",
    "prompt": {"AUDIO": 3.00, "TEXT": 0.75, "DEFAULT": 0.75},
    "response": {"AUDIO": 12.00, "TEXT": 4.50, "DEFAULT": 12.00},
    "cached_discount": 0.25,
}


@dataclass(frozen=True, slots=True)
class CallCost:
    usd_micros: int
    lkr_cents: int
    price_version: str


def pricing() -> tuple[dict, float]:
    raw = os.getenv("MODEL_PRICING_JSON", "").strip()
    table = json.loads(raw) if raw else DEFAULT_PRICING
    rate = float(os.getenv("LKR_PER_USD", "300"))
    if rate <= 0:
        raise ValueError("LKR_PER_USD must be positive")
    return table, rate


def price(usage: dict, table: dict | None = None, lkr_per_usd: float | None = None) -> CallCost:
    if table is None or lkr_per_usd is None:
        table, lkr_per_usd = pricing()
    usd = 0.0
    for direction, key in (("prompt", "prompt_by_modality"), ("response", "response_by_modality")):
        rates = table[direction]
        by_modality = usage.get(key) or {}
        counted = sum(int(v) for v in by_modality.values())
        total = int(usage.get(f"{direction}_tokens") or 0)
        for modality, tokens in by_modality.items():
            usd += int(tokens) * rates.get(str(modality).upper(), rates["DEFAULT"]) / 1_000_000
        if total > counted:  # tokens without a modality breakdown
            usd += (total - counted) * rates["DEFAULT"] / 1_000_000
    cached = int(usage.get("cached_tokens") or 0)
    if cached:
        usd -= cached * table["prompt"]["DEFAULT"] * (1 - table.get("cached_discount", 1.0)) / 1_000_000
    usd = max(usd, 0.0)
    return CallCost(round(usd * 1_000_000), round(usd * lkr_per_usd * 100), str(table.get("version", "unversioned")))
