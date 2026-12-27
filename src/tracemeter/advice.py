"""Deterministic suggestions from measurements only. No prompt or response text."""

from __future__ import annotations

from collections import defaultdict
from math import isfinite
from statistics import median


def valid(value):
    return type(value) in (float, int) and isfinite(value) and value >= 0


def generation(model, operation):
    return (
        bool(model)
        and "embed" not in model.lower()
        and operation
        not in ("embedding", "embeddings", "execute_tool", "tool", "retrieval", "rerank")
    )


def alternative(sources, rates):
    """Compare only within a provider and only for a known generation model."""
    # Prefer a smaller sibling where one exists. A cheaper model may not
    # support the same features, so this is a candidate for evaluation.
    prices = {(r["provider"], r["model"]): r for r in rates}
    candidates = []
    for src in sources:
        model = src["model"]
        matches = [p for p, m in prices if m == model]
        if len(matches) != 1:
            continue
        provider = matches[0]
        targets = {
            "openai": [model + "-mini", model + "-nano", "gpt-4o-mini"],
            "anthropic": ["claude-haiku-4-5"],
            "gemini": ["gemini-2.5-flash", "gemini-2.5-flash-lite"],
            "bedrock": ["amazon.nova-lite-v1:0"],
        }.get(provider, [])
        for name in targets:
            rate = prices.get((provider, name))
            if not rate or model == name:
                continue
            cost = (src["inputs"] * rate["input"] + src["outputs"] * rate["output"]) / 1e6
            if 0 < cost < src["cost"] - 1e-8:
                candidates.append(
                    dict(
                        kind="switch",
                        model=model,
                        target=name,
                        provider=provider,
                        calls=src["calls"],
                        saved=src["cost"] - cost,
                    )
                )
                break
    return max(candidates, key=lambda c: c["saved"], default=None)


class Signals:
    def __init__(self):
        self.repeated = None
        self.spike = None
        self.latest = {}
        self.inputs = defaultdict(list)

    def observe(self, name, trace):
        self.latest[name] = trace[0]["trace_id"]
        steps = defaultdict(list)
        for row in trace:
            model = str(row["model"] or "")
            if not generation(model, row["operation"]):
                continue
            if valid(row["inputs"]):
                self.inputs[name, model].append((row["inputs"], row["trace_id"], row["cost"]))
            if valid(row["cost"]) and not row["unknown"]:
                steps[row["name"], model].append(row["cost"])
        for (step, model), costs in steps.items():
            cost = sum(costs)
            if len(costs) >= 3 and cost > 0 and (not self.repeated or cost > self.repeated["cost"]):
                self.repeated = dict(
                    kind="repeat",
                    name=name,
                    trace_id=trace[0]["trace_id"],
                    step=step,
                    model=model,
                    count=len(costs),
                    cost=cost,
                )

    def results(self, pipelines, sources, rates):
        large = None
        for (name, model), calls in self.inputs.items():
            peak, trace_id, cost = max(calls, key=lambda row: row[0])
            sizes = [row[0] for row in calls]
            typical = median(sizes)
            if peak >= 8000 or (len(sizes) >= 5 and peak >= max(1000, 2 * typical)):
                if not large or peak > large["peak"]:
                    large = dict(
                        kind="input",
                        name=name,
                        trace_id=trace_id,
                        model=model,
                        cost=cost,
                        peak=peak,
                        median=typical,
                    )
        for name, runs in pipelines.items():
            if len(runs) < 6 or not all(r.priced for r in runs[-6:]):
                continue
            typical = median(r.cost for r in runs[-6:-1])
            latest = runs[-1].cost
            if typical > 0 and latest >= 2 * typical:
                if not self.spike or latest - typical > self.spike["latest"] - self.spike["median"]:
                    self.spike = dict(
                        kind="spike",
                        name=name,
                        trace_id=self.latest[name],
                        latest=latest,
                        median=typical,
                    )
        switches = [alternative([src], rates) for src in sources]
        return [s for s in (self.spike, self.repeated, large, *switches) if s]
