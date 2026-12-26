"""Run comparison: cost/latency diff between two traces (e.g. prompt v2
vs v1), matching steps by span name within each trace."""

from __future__ import annotations

from typing import Any

from tracemeter.advice import valid
from tracemeter.storage.sqlite_store import SqliteStore


def trace_totals(detail: dict[str, Any]) -> dict[str, Any]:
    spans = detail["spans"]
    measurements = detail["measurements"]
    prices = [m["known_cost"] for m in measurements if m["known_cost"] is not None]
    cost = sum(prices) if prices and not any(m["unpriced"] for m in measurements) else None
    if spans:
        start = min(s["start_time"] for s in spans)
        end = max(s["end_time"] or s["start_time"] for s in spans)
        latency_ms = (end - start) * 1000.0
    else:
        latency_ms = 0.0
    tokens = []
    calls = 0
    missing_usage = False
    for s, m in zip(spans, measurements):
        if not m["model_call"]:
            continue
        calls += 1
        attrs = s["attributes"]
        usage = [attrs.get(f"gen_ai.usage.{field}_tokens") for field in ("input", "output")]
        available = [n for n in usage if valid(n)]
        model = attrs.get("gen_ai.request.model") or attrs.get("gen_ai.response.model")
        embedding = (
            attrs.get("gen_ai.operation.name") in ("embedding", "embeddings")
            or "embed" in str(model).lower()
        )
        if not valid(usage[0]) or (not valid(usage[1]) and not embedding):
            missing_usage = True
        tokens.extend(available)
    return {
        "cost_usd": cost,
        "latency_ms": latency_ms,
        "span_count": len(spans),
        "tokens": sum(tokens) if tokens else None,
        "missing_usage": missing_usage,
        "calls": calls,
        "failed": any(s["status"] == "error" for s in spans),
        "complete": all(s["end_time"] is not None for s in spans),
    }


def _steps_by_name(detail: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Groups non-root spans by name. The root span represents the whole
    run and is already reflected in the totals, so including it here
    would just add a noisy "only in A/B" row for every comparison."""
    steps: dict[str, dict[str, Any]] = {}
    for s, measurement in zip(detail["spans"], detail["measurements"]):
        if s["parent_span_id"] is None:
            continue
        step = steps.setdefault(s["name"], {"cost_usd": 0.0, "latency_ms": 0.0, "count": 0})
        step["cost_usd"] += measurement["known_cost"] or 0.0
        step["latency_ms"] += s["attributes"].get("tracemeter.latency_ms") or 0.0
        step["count"] += 1
    return steps


def compare_traces(store: SqliteStore, trace_id_a: str, trace_id_b: str) -> dict[str, Any]:
    spans_a = store.trace_detail(trace_id_a)
    spans_b = store.trace_detail(trace_id_b)

    totals_a = trace_totals(spans_a)
    totals_b = trace_totals(spans_b)

    steps_a = _steps_by_name(spans_a)
    steps_b = _steps_by_name(spans_b)

    comparable = totals_a["cost_usd"] is not None and totals_b["cost_usd"] is not None
    step_rows = []
    for name in sorted(set(steps_a) | set(steps_b)):
        a = steps_a.get(name, {"cost_usd": 0.0, "latency_ms": 0.0, "count": 0})
        b = steps_b.get(name, {"cost_usd": 0.0, "latency_ms": 0.0, "count": 0})
        step_rows.append(
            {
                "name": name,
                "a_cost_usd": a["cost_usd"],
                "b_cost_usd": b["cost_usd"],
                "cost_delta_usd": b["cost_usd"] - a["cost_usd"] if comparable else None,
                "a_latency_ms": a["latency_ms"],
                "b_latency_ms": b["latency_ms"],
                "latency_delta_ms": b["latency_ms"] - a["latency_ms"],
                "only_in": "b" if a["count"] == 0 else ("a" if b["count"] == 0 else None),
            }
        )

    return {
        "a": {"trace_id": trace_id_a, **totals_a},
        "b": {"trace_id": trace_id_b, **totals_b},
        "delta": {
            "cost_usd": totals_b["cost_usd"] - totals_a["cost_usd"] if comparable else None,
            "latency_ms": totals_b["latency_ms"] - totals_a["latency_ms"],
        },
        "steps": step_rows,
    }
