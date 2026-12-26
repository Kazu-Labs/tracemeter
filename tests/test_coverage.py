"""Regression tests for timing-only runs, partial capture, and explicit free calls."""

import json
from contextlib import closing

import pytest

from tracemeter.cli import build_parser
from tracemeter.compare import compare_traces
from tracemeter.insights import analyze
from tracemeter.regression import comparison
from tracemeter.report import render_report
from tracemeter.storage.sqlite_store import SqliteStore
from tracemeter.tracer import Span

COST = "tracemeter.cost.usd"
MODEL = "gen_ai.request.model"
INPUT = "gen_ai.usage.input_tokens"
OUTPUT = "gen_ai.usage.output_tokens"
PAID = {MODEL: "gpt-4o", INPUT: 1000, OUTPUT: 200, COST: 0.0045}


def check(path, *args):
    parsed = build_parser().parse_args(["check", "--db", str(path), *args])
    return parsed.func(parsed)


def write(store, trace, attrs, name="reply", parent=None):
    span = Span(name, trace, start_time=1, end_time=2, attributes=attrs, parent_span_id=parent)
    store.write_span(span)
    return span.span_id


def test_timing_only_does_not_dilute_cost(tmp_path, capsys):
    path = tmp_path / "mixed.db"
    with closing(SqliteStore(path)) as store:
        write(store, "sdk", PAID)
        write(store, "raw", {})
        data = analyze(store, include_rates=False)
        task = data["pipelines"][0]
        assert task["runs"] == 2 and task["priced"] == task["unmeasured"] == 1
        assert task["avg_cost"] * 10000 == pytest.approx(45)
        assert store.stats()["unmeasured_runs"] == 1
        assert store.list_traces(trace_ids=["raw"])[0]["unmeasured"]
        assert store.list_traces(max_cost=0) == []
        assert "1 of 2 runs had no recorded" in render_report(data)
        diff = compare_traces(store, "sdk", "raw")
        assert diff["delta"] == {"cost_usd": None, "latency_ms": 0}
        assert diff["b"]["cost_usd"] is None
        raw = analyze(store, trace_ids=["raw"], include_rates=False)
        assert comparison(raw, data)["metrics"]["avg_cost_usd"]["change"] is None
        assert "$0.00" not in render_report(raw)
    assert check(path, "--max-avg-cost", ".003", "--json") == 1
    report = json.loads(capsys.readouterr().out)
    assert report["priced_runs"] == report["runs_without_model_calls"] == 1
    checks = {c["metric"]: c for c in report["checks"]}
    assert checks["avg_cost_usd"]["actual"] == 0.0045
    assert not checks["unmeasured_runs"]["passed"]
    assert check(path, "--max-cost", "1") == 1
    assert check(path, "--max-avg-cost", ".003", "--allow-unpriced") == 1
    assert check(path, "--max-cost", "1", "--allow-unpriced") == 0
    assert check(path, "--max-errors", "0", "--max-p95-ms", "1000") == 0
    assert check(path, "--require-model-calls") == 1


def test_free_or_manual_cost_and_baseline(tmp_path):
    path, baseline = tmp_path / "current.db", tmp_path / "baseline.db"
    with closing(SqliteStore(path)) as store:
        write(store, "cache", {MODEL: "model", COST: 0})
        assert store.list_traces(max_cost=0)[0]["trace_id"] == "cache"
        assert analyze(store)["totals"]["avg_cost"] == 0
    assert check(path, "--max-cost", "0", "--require-model-calls") == 0
    with closing(SqliteStore(baseline)) as store:
        write(store, "manual", {COST: 0.0})
        assert check(baseline, "--max-cost", "0") == 0
        assert check(baseline, "--require-model-calls") == 1
        args = ["--baseline", str(baseline), "--max-cost-increase-pct", "0"]
        assert check(path, *args) == 0
        assert check(path, *args, "--require-model-calls") == 1
        write(store, "timing", {})
        assert check(path, *args) == 1
        assert check(path, *args, "--allow-unpriced") == 0


@pytest.mark.parametrize(
    "attrs",
    [
        {MODEL: "new-model", INPUT: 2},
        {MODEL: "model", COST: True},
        {MODEL: "model", COST: -1},
        {MODEL: "model", COST: 1, "tracemeter.cost.unknown": True},
        {"gen_ai.operation.name": "responses"},
        {INPUT: 0},
    ],
)
def test_unpriced_call_never_counts_as_free(tmp_path, attrs):
    path = tmp_path / "unpriced.db"
    with closing(SqliteStore(path)) as store:
        write(store, "call", attrs)
        data = analyze(store)
        assert data["unknown"] == 1
        assert data["totals"]["avg_cost"] is None
        assert data["totals"]["unmeasured"] == data["totals"]["no_calls"] == 0
        assert data["totals"]["missing_usage" if INPUT not in attrs else "missing_price"] == 1
        assert store.stats()["unknown_cost_span_count"] == 1
        assert store.stats()["total_cost_usd"] == 0
        detail = store.trace_detail("call")
        assert detail["measurements"] == [{"known_cost": None, "model_call": 1, "unpriced": 1}]
        assert detail["spans"] == store.export_spans()
    assert check(path, "--max-cost", "1") == 1
    assert check(path, "--max-avg-cost", "1", "--allow-unpriced") == 1
    assert check(path, "--require-model-calls") == 0


def test_partial_run_and_task_scope(tmp_path):
    with closing(SqliteStore(tmp_path / "tasks.db")) as store:
        root = write(store, "one", {})
        write(store, "one", PAID, "answer", root)
        write(store, "one", {MODEL: "missing"}, "other", root)
        write(store, "two", {**PAID, COST: 0.001}, "summarize")
        data = analyze(store)
        tasks = {p["name"]: p for p in data["pipelines"]}
        assert tasks["reply"]["avg_cost"] is None
        assert tasks["reply"]["skipped"] == 1
        assert tasks["summarize"]["sources"][0]["cost"] == 0.001
        assert data["sources"][0]["calls"] == 2
        assert data["totals"]["avg_cost"] == 0.001
        assert data["totals"]["cost_usd"] == 0.0055
        assert [r["trace_id"] for r in store.list_traces(min_cost=0)] == ["two"]
