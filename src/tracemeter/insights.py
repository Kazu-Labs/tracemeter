"""Local run comparisons and usage summaries. All amounts are in USD."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import groupby
from math import ceil
from statistics import median
from typing import Optional

from tracemeter.advice import Signals, generation, valid as _valid
from tracemeter.pricing.engine import PricingEngine
from tracemeter.regression import comparison
from tracemeter.storage.sqlite_store import SqliteStore


@dataclass
class _Run:
    cost: float
    measured: bool
    latency: Optional[float]
    failed: bool
    tokens: int
    calls: int = 0
    priced_calls: int = 0
    incomplete_tokens: bool = False
    missing_usage: int = 0
    missing_price: int = 0

    @property
    def priced(self):
        return self.measured and not self.missing_usage and not self.missing_price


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
        "measured": sum(r.measured for r in runs),
        "unmeasured": sum(
            not r.measured and not r.missing_usage and not r.missing_price for r in runs
        ),
        "calls": sum(r.calls for r in runs),
        "priced_calls": sum(r.priced_calls for r in runs),
        "complete_usage": all(r.calls and not r.incomplete_tokens for r in runs),
        "no_calls": sum(not r.calls for r in runs),
        "missing_usage": sum(r.missing_usage for r in runs),
        "missing_price": sum(r.missing_price for r in runs),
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


def _periods(runs: list[_Run]) -> list[dict]:
    """Fall back to a before/after comparison for single-model pipelines."""
    size = len(runs) // 2
    if not size:
        return []
    return [
        {"period": "Earlier runs", **_summary(runs[:size])},
        {"period": "Recent runs", **_summary(runs[-size:])},
    ]


def _regression(pipelines):
    """Flag large changes in recent history without inferring a code change."""
    changes = []
    for name, runs in pipelines.items():
        n = min(len(runs) // 2, 50)
        if n < 3:
            continue

        def batch(group):
            return {"totals": _summary(group)}

        diff = comparison(batch(runs[-2 * n : -n]), batch(runs[-n:]))
        changed = {}
        for metric, threshold in (("avg_cost_usd", 20), ("p95_ms", 20), ("error_rate_pct", 10)):
            row = diff["metrics"][metric]
            if row["change"] is not None and round(row["change"], 6) >= threshold:
                changed[metric] = row
        if changed:
            changes.append(dict(kind="regression", name=name, size=n, metrics=changed))
    return max(changes, key=lambda c: (len(c["metrics"]), c["size"]), default=None)


def analyze(store: SqliteStore, *, include_rates: bool = True, **filters) -> dict:
    """Group whole runs, but reprice only measured generation calls."""
    pipelines = defaultdict(list)
    groups = defaultdict(list)

    def sources_for_task():
        return defaultdict(lambda: {"cost": 0, "inputs": 0, "outputs": 0, "calls": 0})

    def ranked(source):
        return sorted(
            [{"model": key, **value} for key, value in source.items()],
            key=lambda row: -row["cost"],
        )

    sources = sources_for_task()
    task_sources = defaultdict(sources_for_task)
    failures = Counter()
    spend = Counter()
    skipped = Counter()
    unknown = 0
    signals = Signals() if include_rates else None
    rows = store.analysis_rows(**filters)
    for _, spans in groupby(rows, key=lambda row: row["trace_id"]):
        trace = list(spans)
        root = trace[0]
        name = root["name"] or "(unnamed trace)"
        end = max((s["end_time"] for s in trace if s["end_time"] is not None), default=None)
        latency = (end - root["started"]) * 1000 if end is not None else None
        run = _Run(0, False, latency, bool(root["error_count"]), 0)
        if signals:
            signals.observe(name, trace)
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
            run.calls += s["model_call"]
            priced = s["cost"] is not None
            if s["model_call"]:
                run.priced_calls += int(priced)
                embedding = (
                    s["operation"] in ("embedding", "embeddings") or "embed" in model.lower()
                )
                if not _valid(inputs) or (not embedding and not _valid(outputs)):
                    run.incomplete_tokens = True
            if priced:
                run.measured = True
                run.cost += s["cost"]
            elif s["unknown"]:
                if s["model_call"] and not (_valid(inputs) or _valid(outputs)):
                    run.missing_usage += 1
                else:
                    run.missing_price += 1
                unknown += 1
            if not generation(model, s["operation"]):
                continue
            models.add(model)
            if not priced or not _valid(inputs) or not _valid(outputs) or inputs + outputs == 0:
                skipped[name] += 1
                continue
            for entry in (sources[model], task_sources[name][model]):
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
    try:
        rates = PricingEngine().generation_rates() if include_rates else []
    except (ValueError, OSError, TypeError, KeyError, AttributeError):
        rates = []
    measured = ranked(sources)
    suggestions = signals.results(pipelines, measured, rates) if signals else []
    if signals:
        change = _regression(pipelines)
        if change:
            suggestions.append(change)
    return {
        "span_count": len(rows),
        "totals": _summary([r for runs in pipelines.values() for r in runs]),
        "started": rows[0]["started"] if rows else None,
        "latest": rows[-1]["started"] if rows else None,
        "pipelines": [
            {
                "name": name,
                "groups": by_pipeline[name],
                "sources": ranked(task_sources[name]),
                "skipped": skipped[name],
                **_summary(pipelines[name]),
            }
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
        "sources": measured,
        "skipped": sum(skipped.values()),
        "rates": rates,
        "recommendations": sorted(
            suggestions,
            key=lambda s: (
                s["kind"] != "switch",
                -(s.get("saved") or s.get("cost") or s.get("latest") or 0),
            ),
        ),
        # Each switch covers one disjoint set of calls. Diagnostic findings can overlap.
        "potential_savings": sum(s["saved"] for s in suggestions if s["kind"] == "switch"),
    }
