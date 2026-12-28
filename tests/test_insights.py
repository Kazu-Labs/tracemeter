import json

import pytest

from tracemeter.demo import populate_demo_data
from tracemeter.insights import analyze
from tracemeter.pricing.engine import PricingEngine
from tracemeter.storage.sqlite_store import SqliteStore
from tracemeter.tracer import Span


def test_demo_insights(tmp_path):
    store = SqliteStore(tmp_path / "traces.db")
    assert not analyze(store)["pipelines"]
    sample = populate_demo_data(store)
    data = analyze(store)
    assert data["span_count"] == sample.span_count
    assert data["driver"]["total"] == pytest.approx(sample.total_cost_usd)
    assert data["driver"]["name"] == "rag_pipeline"
    assert data["failure"] == {"name": "agent_run", "count": 3}
    assert data["trend"]["after_ms"] < data["trend"]["before_ms"]
    assert data["trend"]["size"] == 22
    assert data["unknown"] == data["skipped"] == 1
    a, b = data["pipelines"][0]["groups"]
    assert (a["runs"], b["runs"]) == (20, 25)
    assert a["models"] == ["gpt-4o"]
    assert a["avg_cost"] > b["avg_cost"]
    assert a["p95_ms"] > a["median_ms"] > b["median_ms"]
    source = data["sources"][0]
    assert source["inputs"] == 31169 and source["outputs"] == 6995
    # Embedding costs count toward whole runs but stay out of simulations.
    assert source["cost"] < a["avg_cost"] * a["runs"]
    assert not any("embed" in s["model"] for s in data["sources"] + data["rates"])
    failed = analyze(store, status="error")
    assert failed["pipelines"][0]["errors"] == 3
    assert not failed["trend"]


def test_partial_pricing_skips_incomplete_calls(tmp_path):
    store = SqliteStore(tmp_path / "traces.db")
    store.write_span(Span("root", "1", span_id="root", start_time=10, end_time=12))
    for i, cost in enumerate([0.5, None, 0.0, 1]):
        attrs = {
            "gen_ai.request.model": "model",
            "gen_ai.usage.input_tokens": 10,
            "sensitive": "secret",
        }
        if cost is not None:
            attrs["tracemeter.cost.usd"] = cost
        if i < 3:
            attrs["gen_ai.usage.output_tokens"] = 0
        store.write_span(
            Span("step", "1", parent_span_id="root", attributes=attrs, start_time=11, end_time=11.5)
        )
    data = analyze(store, model="model")
    assert "secret" not in str(data)
    assert data["pipelines"][0]["avg_cost"] is None
    assert data["pipelines"][0]["median_ms"] == 2000
    assert data["driver"]["cost"] == 1.5
    assert data["unknown"] == 1 and data["skipped"] == 2
    assert data["sources"] == [
        {"model": "model", "cost": 0.5, "calls": 2, "inputs": 20, "outputs": 0}
    ]


def test_single_group_chronological_split(tmp_path):
    store = SqliteStore(tmp_path / "traces.db")
    for i, duration in enumerate([1, 2, 3, 50, 10, 11, 12]):
        store.write_span(Span("run", str(i), start_time=i, end_time=i + duration))
    data = analyze(store)
    a, b = data["pipelines"][0]["groups"]
    assert a["runs"] == b["runs"] == 3
    assert (a["median_ms"], b["median_ms"]) == (2000, 11000)
    assert data["trend"]["before_ms"] == 2000
    assert data["trend"]["after_ms"] == 11000
    assert analyze(store, start_after=2)["trend"] is None
    assert not analyze(store, start_before=-1)["pipelines"]


def test_simulator_custom_prices(tmp_path):
    path = tmp_path / "prices.json"
    path.write_text(
        json.dumps(
            {
                "models": {
                    "local": {
                        "custom": {"input": 0, "output": 2},
                        "missing": {"output": 1},
                        "embedding": {"input": 1, "output": 0},
                    }
                }
            }
        )
    )
    assert PricingEngine(str(path)).generation_rates() == [
        {"provider": "local", "model": "custom", "input": 0, "output": 2}
    ]


def test_savings_do_not_sum_overlapping_findings(tmp_path):
    store = SqliteStore(tmp_path / "signals.db")
    for i, model in enumerate(["gpt-4o", "gpt-4.1"]):
        for j in range(3):
            store.write_span(
                Span(
                    "repeat",
                    str(i),
                    span_id=str(i * 3 + j),
                    start_time=i,
                    end_time=i + 1,
                    attributes={
                        "gen_ai.request.model": model,
                        "gen_ai.usage.input_tokens": 9000,
                        "gen_ai.usage.output_tokens": 20,
                        "tracemeter.cost.usd": 0.1 if i else 0.05,
                    },
                )
            )
    data = analyze(store)
    actions = data["recommendations"]
    assert {a["kind"] for a in actions} >= {"input", "repeat", "switch"}
    assert [a.get("model") for a in actions[:2]] == ["gpt-4.1", "gpt-4o"]
    assert data["potential_savings"] == sum(a["saved"] for a in actions[:2])
    assert data["totals"]["calls"] == data["totals"]["priced_calls"] == 6
