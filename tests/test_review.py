from contextlib import closing

import pytest

from tracemeter.compare import compare_traces
from tracemeter.review import review
from tracemeter.storage.sqlite_store import SqliteStore
from tracemeter.tracer import Span

COST = "tracemeter.cost.usd"
MODEL = "gen_ai.request.model"
INPUT = "gen_ai.usage.input_tokens"
OUTPUT = "gen_ai.usage.output_tokens"
PAID = {MODEL: "gpt-4o", INPUT: 1000, OUTPUT: 200, COST: 0.0045}


def test_projection_preserves_other_costs(tmp_path):
    with closing(SqliteStore(tmp_path / "history.db")) as store:
        root = Span("app", "a", start_time=1, end_time=3, attributes={COST: 0.001})
        store.write_span(root)
        store.write_span(
            Span(
                "generate",
                "a",
                parent_span_id=root.span_id,
                start_time=1,
                end_time=2,
                attributes=PAID,
            )
        )
        data = review(store, "a")["review"]
        assert data["cost_usd"] == pytest.approx(0.0055)
        assert data["tokens"] == 1200 and data["calls"] == 1 and not data["missing_usage"]
        assert data["suggestion"]["target"] == "gpt-4o-mini"
        assert data["suggestion"]["projected"] == pytest.approx(0.00127)
        assert data["findings"] == []
        root.status = "error"
        store.write_span(root)
        assert review(store, "a")["review"]["suggestion"] is None


def test_diagnostics_and_comparison(tmp_path):
    with closing(SqliteStore(tmp_path / "history.db")) as store:
        store.write_span(
            Span("app", "old", start_time=1, end_time=2, attributes={**PAID, MODEL: "gpt-4o-mini"})
        )
        root = Span("app", "new", start_time=3, end_time=9)
        store.write_span(root)
        for i in range(3):
            store.write_span(
                Span(
                    "generate",
                    "new",
                    start_time=3 + i,
                    end_time=6 + i,
                    parent_span_id=root.span_id,
                    attributes={**PAID, INPUT: 8000},
                )
            )
        data = review(store, "new")["review"]
        assert data["previous"]["trace_id"] == "old"
        assert [f["kind"] for f in data["findings"]] == [
            "cost",
            "models",
            "repeat",
            "input",
            "slow",
        ]
        totals = compare_traces(store, "old", "new")
        assert totals["a"]["tokens"] == 1200 and totals["b"]["tokens"] == 24600
        assert totals["b"]["calls"] == 3 and totals["b"]["latency_ms"] == 6000


@pytest.mark.parametrize(
    ("attrs", "missing"),
    [
        ({MODEL: "gpt-4o"}, True),
        ({MODEL: "gpt-4o", INPUT: 14}, True),
        ({MODEL: "text-embedding-3-small", INPUT: 14}, False),
        ({}, False),
    ],
)
def test_no_estimates_for_partial_or_unpriced_runs(tmp_path, attrs, missing):
    with closing(SqliteStore(tmp_path / "history.db")) as store:
        store.write_span(Span("app", "a", start_time=1, end_time=2, attributes=attrs))
        data = review(store, "a")["review"]
        assert data["missing_usage"] is missing
        assert data["cost_usd"] is None and data["suggestion"] is None
