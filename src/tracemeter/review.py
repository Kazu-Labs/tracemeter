"""Explain one recorded run. No model requests or prompt inspection."""

from collections import defaultdict

from tracemeter.advice import alternative, generation, valid
from tracemeter.compare import trace_totals
from tracemeter.pricing.engine import PricingEngine


def _models(spans):
    return {str(model) for s in spans if (model := _model(s))}


def _model(span):
    attrs = span["attributes"]
    return attrs.get("gen_ai.request.model") or attrs.get("gen_ai.response.model")


def _analysis(detail, totals, previous, previous_models):
    repeated = defaultdict(list)
    inputs, times, findings = [], [], []
    sources = defaultdict(lambda: dict(cost=0, inputs=0, outputs=0, calls=0))
    for i, (span, m) in enumerate(zip(detail["spans"], detail["measurements"])):
        if not m["model_call"]:
            continue
        model = str(_model(span) or "")
        attrs = span["attributes"]
        duration = (span["end_time"] or span["start_time"]) - span["start_time"]
        times.append((duration, i))
        n, out = attrs.get("gen_ai.usage.input_tokens"), attrs.get("gen_ai.usage.output_tokens")
        if valid(n):
            inputs.append((n, i))
        if not generation(model, attrs.get("gen_ai.operation.name")):
            continue
        repeated[span["name"], model].append(i)
        if m["known_cost"] is not None and valid(n) and valid(out) and n + out:
            src = sources[model]
            src["calls"] += 1
            src["cost"] += m["known_cost"]
            src["inputs"] += n
            src["outputs"] += out

    cost = totals["cost_usd"]
    if previous:
        old = previous["total_cost_usd"]
        if (
            cost is not None
            and not previous["has_unknown_cost"]
            and not previous["unmeasured"]
            and cost > old
            and cost >= old * 1.2
        ):
            findings.append(dict(kind="cost", before=old, after=cost))
        current = _models(detail["spans"])
        if previous_models and current and previous_models != current:
            findings.append(
                dict(kind="models", before=sorted(previous_models), after=sorted(current))
            )
    most = max(repeated.values(), key=len, default=[])
    if len(most) >= 3:
        findings.append(dict(kind="repeat", count=len(most), step=most[0]))
    if inputs and max(inputs)[0] >= 8000:
        size, step = max(inputs)
        findings.append(dict(kind="input", size=size, step=step))
    if times and max(times)[0] >= 3:
        duration, step = max(times)
        findings.append(dict(kind="slow", ms=duration * 1000, step=step))

    suggestion = None
    if cost and sources and not totals["failed"] and totals["complete"]:
        try:
            rates = PricingEngine().generation_rates()
        except (ValueError, OSError, KeyError, TypeError, AttributeError):
            rates = []
        suggestion = alternative([dict(model=model, **s) for model, s in sources.items()], rates)
        if suggestion:
            # Reprice only the matching calls, keeping all other costs unchanged.
            suggestion["projected"] = max(0, cost - suggestion["saved"])
    return findings, suggestion


def review(store, trace_id, *, active=False, managed=False):
    detail = store.trace_detail(trace_id)
    spans = detail["spans"]
    if not spans or active:
        return detail
    root = next((s for s in spans if not s["parent_span_id"]), spans[0])
    totals = trace_totals(detail)
    previous = store.previous_success(trace_id)
    prior = _models(store.get_trace_spans(previous["trace_id"])) if previous else set()
    findings, suggestion = _analysis(detail, totals, previous, prior)
    detail["review"] = dict(
        **totals,
        previous=previous,
        findings=findings,
        suggestion=suggestion,
        baseline=store.baseline(root["name"]) if managed else None,
    )
    return detail
