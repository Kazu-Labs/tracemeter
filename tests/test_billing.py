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
