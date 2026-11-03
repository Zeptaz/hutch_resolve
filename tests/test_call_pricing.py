"""Per-call model cost from Gemini usage."""

from backend.resolve.services.call_pricing import DEFAULT_PRICING, price


def test_three_turn_call_is_priced_by_modality_in_usd_and_lkr():
    # Roughly the cost review's measured 3-turn call: ~1 min of audio each way plus context text.
    usage = {"prompt_tokens": 9200, "response_tokens": 1500,
             "prompt_by_modality": {"AUDIO": 1500, "TEXT": 7700}, "response_by_modality": {"AUDIO": 1500}}
    cost = price(usage, DEFAULT_PRICING, 300.0)
    expected_usd = (1500 * 3.00 + 7700 * 0.75 + 1500 * 12.00) / 1_000_000
    assert cost.usd_micros == round(expected_usd * 1_000_000)
    assert cost.lkr_cents == round(expected_usd * 300 * 100)
    assert cost.price_version == DEFAULT_PRICING["version"]


def test_tokens_without_modality_use_the_default_rate_and_cache_discounts_apply():
    no_breakdown = price({"prompt_tokens": 1_000_000, "response_tokens": 0}, DEFAULT_PRICING, 1.0)
    assert no_breakdown.usd_micros == 750_000
    cached = price({"prompt_tokens": 1_000_000, "response_tokens": 0, "cached_tokens": 1_000_000}, DEFAULT_PRICING, 1.0)
    assert cached.usd_micros == round(0.75 * 0.25 * 1_000_000)
