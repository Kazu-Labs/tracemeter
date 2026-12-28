import json

import pytest

from tracemeter.pricing.billing import bill, feed_rate, validate_schedule
from tracemeter.pricing.engine import PricingEngine
from tracemeter.server.otlp import _maybe_compute_cost


def test_cache_write_subsets_and_context_boundary():
    rate = dict(
        input=2, output=10, cached=1, write=3, write_1h=4, above={"1000": dict(input=4, output=20)}
    )
    assert bill(rate, 1000, 100, cached=200, write=300, write_1h=100) == 0.0032
    assert bill(rate, 1001, 100) == 0.006004
    assert bill(rate, 1001, 100, cached=10) is None
    assert bill(rate, 1000, 100, cached=900, write=101) is None
    assert bill(rate, 1000, 100, write_1h=1) is None
    assert bill(rate, 1000, 100, batch=True) is None
    for bad in (
        dict(cached=-1),
        dict(batch={"input": 1}),
        dict(above={"1000": None}),
        dict(history=[rate]),
    ):
        with pytest.raises(ValueError):
            validate_schedule(dict(rate, **bad))


def test_feed_batch_and_cache():
    rate = feed_rate(
        dict(
            input_cost_per_token=1e-6,
            output_cost_per_token=2e-6,
            cache_read_input_token_cost=1e-7,
            input_cost_per_token_batches=5e-7,
            output_cost_per_token_batches=1e-6,
            input_cost_per_token_above_200k_tokens=2e-6,
            output_cost_per_token_above_200k_tokens=4e-6,
        )
    )
    assert bill(rate, 1000, 200, batch=True) == 0.0007
    assert bill(rate, 1000, 200, cached=100) == 0.00131
    assert bill(rate, 200001, 200) == 0.400802
    assert bill(rate, 1000, 200, batch=True, cached=1) is None


def test_custom_history_and_no_provider_leak(tmp_path):
    path = tmp_path / "custom.json"
    rate = dict(
        input=1,
        output=2,
        effective_from="2025-01-01",
        history=[dict(input=2, output=4, effective_from="2024-01-01")],
    )
    path.write_text(json.dumps({"models": {"local": {"model": rate}}}))
    engine = PricingEngine(str(path))
    assert engine.quote("model", 1000, 1000, as_of="2024-03-01") == dict(
        usd=0.006, source="custom", as_of="2024-01-01"
    )
    assert engine.compute_cost("model", 1000, 1000, as_of="2025-01-01") == 0.003
    assert engine.quote("model", 1000, 1000, as_of="2023-01-01") is None
    assert engine.quote("model", 1000, 1000, system="ollama") is None


def test_otlp_only_priced_when_complete():
    attrs = {"gen_ai.request.model": "gpt-4o", "gen_ai.usage.input_tokens": 1000}
    incomplete = attrs.copy()
    _maybe_compute_cost(incomplete)
    assert incomplete["tracemeter.cost.unknown"]
    attrs.update({"gen_ai.usage.output_tokens": 200, "tracemeter.batch": True})
    _maybe_compute_cost(attrs)
    assert attrs["tracemeter.cost.usd"] == 0.00225
    assert attrs["tracemeter.price.source"] == "bundled"
    assert attrs["tracemeter.price.as_of"]


def test_itemized_charges_keep_original_rates_and_disjoint_usage(tmp_path, monkeypatch):
    from tracemeter.pricing.engine import record_price

    custom = tmp_path / "prices.json"
    rate = dict(
        input=2,
        output=8,
        above={
            "1000": dict(
                input=4, output=16, batch=dict(input=2, output=8, cached=0.2, write=3, write_1h=4)
            )
        },
    )
    custom.write_text(json.dumps({"models": {"local": {"test": rate}}}))
    monkeypatch.setenv("TRACEMETER_PRICING_PATH", str(custom))
    attrs = {
        "tracemeter.batch": True,
        "gen_ai.usage.cache_read.input_tokens": 600,
        "gen_ai.usage.cache_creation.input_tokens": 200,
        "tracemeter.usage.cache_write_1h": 50,
    }
    record_price(attrs, "local", "test", 1200, 100)
    assert attrs["tracemeter.cost.usd"] == 0.00237
    for key, tokens, price in [
        ("input", 400, 2),
        ("cached", 600, 0.2),
        ("write", 150, 3),
        ("write_1h", 50, 4),
        ("output", 100, 8),
    ]:
        assert attrs[f"tracemeter.price.{key}.tokens"] == tokens
        assert attrs[f"tracemeter.price.{key}.per_million"] == price
    missing = {"tracemeter.batch": True}
    record_price(missing, "local", "test", 900, 100)
    assert missing == {"tracemeter.batch": True, "tracemeter.cost.unknown": True}


def test_quoted_breakdown_is_optional():
    engine = PricingEngine()
    quote = engine.quote("gpt-4o", 1000, 200, cached_tokens=500, include_breakdown=True)
    assert quote["breakdown"] == {
        "input": {"tokens": 500, "per_million": 2.5},
        "cached": {"tokens": 500, "per_million": 1.25},
        "output": {"tokens": 200, "per_million": 10},
    }
    assert "breakdown" not in engine.quote("gpt-4o", 1000, 200)
