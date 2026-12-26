"""Local run comparisons and usage summaries. All amounts are in USD."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import groupby
from math import ceil, isfinite
from statistics import median
from typing import Optional

from tracemeter.pricing.engine import PricingEngine
from tracemeter.storage.sqlite_store import SqliteStore


@dataclass
class _Run:
    cost: float
    priced: bool
    latency: Optional[float]
    failed: bool
    tokens: int


def _summary(runs: list[_Run]) -> dict:
    times = sorted(r.latency for r in runs if r.latency is not None)
    if not runs:
        return {}
    priced = [r.cost for r in runs if r.priced]
    return {
        "runs": len(runs),
        "cost_usd": round(sum(r.cost for r in runs), 8),
        "tokens": sum(r.tokens for r in runs),
        "errors": sum(r.failed for r in runs),
        "priced": len(priced),
        "avg_cost": sum(priced) / len(priced) if priced else None,
        "avg_tokens": sum(r.tokens for r in runs) / len(runs),
        "completed": len(times),
        "median_ms": median(times) if times else None,
        "p95_ms": times[ceil(len(times) * 0.95) - 1] if times else None,
    }


def _trend(name: str, runs: list[_Run]) -> Optional[dict]:
    """Compare equally sized, chronological groups. Ignore the middle odd run."""
    times = [run.latency for run in runs if run.latency is not None and not run.failed]
    n = len(times) // 2
    if n < 3:
        return None
    before, after = median(times[:n]), median(times[-n:])
    if before <= 0 or abs(after - before) < before * 0.1:
        return None
    return {"name": name, "before_ms": before, "after_ms": after, "size": n}


def _valid(value) -> bool:
    return type(value) in (float, int) and isfinite(value) and value >= 0


def _periods(runs: list[_Run]) -> list[dict]:
    """Fall back to a before/after comparison for single-model pipelines."""
    size = len(runs) // 2
    if not size:
        return []
    return [
        {"period": "Earlier runs", **_summary(runs[:size])},
        {"period": "Recent runs", **_summary(runs[-size:])},
    ]


def analyze(store: SqliteStore, *, include_rates: bool = True, **filters) -> dict:
    """Group whole runs, but reprice only measured generation calls."""
    pipelines = defaultdict(list)
    groups = defaultdict(list)
    sources = defaultdict(lambda: {"cost": 0, "inputs": 0, "outputs": 0, "calls": 0})
    failures = Counter()
    spend = Counter()
    skipped = 0
    unknown = 0
    rows = store.analysis_rows(**filters)
    for _, spans in groupby(rows, key=lambda row: row["trace_id"]):
        trace = list(spans)
        root = trace[0]
        name = root["name"] or "(unnamed trace)"
        end = max((s["end_time"] for s in trace if s["end_time"] is not None), default=None)
        latency = (end - root["started"]) * 1000 if end is not None else None
        run = _Run(0, True, latency, bool(root["error_count"]), 0)
        models = set()
        if run.failed:
            failures[name] += 1
        for s in trace:
            model = str(s["model"] or "")
            inputs, outputs = s["inputs"], s["outputs"]
            if _valid(inputs):
                run.tokens += inputs
            if _valid(outputs):
                run.tokens += outputs
            priced = _valid(s["cost"]) and not s["unknown"]
            if priced:
                run.cost += s["cost"]
            elif model or s["unknown"] or inputs or outputs:
                run.priced = False
                unknown += 1
            if (
                not model
                or "embed" in model.lower()
                or s["operation"]
                in ("embedding", "embeddings", "execute_tool", "tool", "retrieval", "rerank")
            ):
                continue
            models.add(model)
            if not priced or not _valid(inputs) or not _valid(outputs) or inputs + outputs == 0:
                skipped += 1
                continue
            entry = sources[model]
            entry["calls"] += 1
            entry["inputs"] += inputs
            entry["outputs"] += outputs
            entry["cost"] += s["cost"]
        pipelines[name].append(run)
        spend[name] += run.cost
        groups[name, tuple(sorted(models))].append(run)

    by_pipeline = defaultdict(list)
    for (name, models), runs in groups.items():
        by_pipeline[name].append({"models": list(models), **_summary(runs)})
    # Prefer the busiest pipeline that has at least two groups to compare.
    ordered = sorted(pipelines, key=lambda k: (len(by_pipeline[k]) < 2, -len(pipelines[k]), k))
    for name, runs in pipelines.items():
        if len(by_pipeline[name]) == 1 and len(runs) > 1:
            by_pipeline[name] = _periods(runs)
    trends = [_trend(name, pipelines[name]) for name in ordered]
    top_failure = failures.most_common(1)
    top_cost = spend.most_common(1)
    return {
        "span_count": len(rows),
        "totals": _summary([r for runs in pipelines.values() for r in runs]),
        "started": rows[0]["started"] if rows else None,
        "latest": rows[-1]["started"] if rows else None,
        "pipelines": [
            {"name": name, "groups": by_pipeline[name], **_summary(pipelines[name])}
            for name in ordered
        ],
        "trend": max(
            (item for item in trends if item),
            key=lambda item: abs(item["after_ms"] - item["before_ms"]),
            default=None,
        ),
        "failure": dict(zip(("name", "count"), top_failure[0])) if top_failure else None,
        "driver": (
            {"name": top_cost[0][0], "cost": top_cost[0][1], "total": sum(spend.values())}
            if top_cost and top_cost[0][1] > 0
            else None
        ),
        "unknown": unknown,
        "sources": sorted(
            [{"model": key, **value} for key, value in sources.items()],
            key=lambda row: -row["cost"],
        ),
        "skipped": skipped,
        "rates": PricingEngine().generation_rates() if include_rates else [],
    }
