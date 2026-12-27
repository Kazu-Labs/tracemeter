"""Comparable, sample-size-aware measurements for two batches of traces."""

from __future__ import annotations

from tracemeter.report import _duration, _money


def comparison(before, after):
    def metrics(data):
        totals = data["totals"]
        complete = totals["completed"] == totals["runs"]
        return {
            "avg_cost_usd": None if totals["priced"] != totals["runs"] else totals["avg_cost"],
            "avg_tokens": totals["avg_tokens"] if totals.get("complete_usage") else None,
            "median_ms": totals["median_ms"] if complete else None,
            "p95_ms": totals["p95_ms"] if complete else None,
            "error_rate_pct": 100 * totals["errors"] / totals["runs"],
        }

    left, right = metrics(before), metrics(after)
    rows = {}
    for key, old in left.items():
        new = right[key]
        delta = None
        if old is not None and new is not None:
            if key == "error_rate_pct":
                delta = new - old
            elif old:
                delta = (new / old - 1) * 100
            elif not new:
                delta = 0
        rows[key] = dict(
            baseline=old, current=new, change=delta, unit="pp" if key == "error_rate_pct" else "%"
        )
    return dict(
        baseline_runs=before["totals"]["runs"], current_runs=after["totals"]["runs"], metrics=rows
    )


def print_comparison(report):
    def size(n):
        return f"{n} run" + ("s" if n != 1 else "")

    print(f"Baseline {size(report['baseline_runs'])} · Current {size(report['current_runs'])}")
    print(f"{'Metric':<16} {'Baseline':>14} {'Current':>14} {'Change':>12}")
    for key, label, fmt in (
        ("avg_cost_usd", "Cost per run", _money),
        ("avg_tokens", "Tokens per run", lambda n: f"{n:,.1f}"),
        ("median_ms", "Median latency", _duration),
        ("p95_ms", "P95 latency", _duration),
        ("error_rate_pct", "Error rate", lambda n: f"{n:.2f}%"),
    ):
        row = report["metrics"][key]
        old, new = row["baseline"], row["current"]
        change = row["change"]
        if old is None or new is None:
            text = "unavailable"
        elif change is None:
            text = "from zero"
        elif abs(change) < 1e-9:
            text = "unchanged"
        else:
            text = f"{change:+.2f}{row['unit']}"
        a = "—" if old is None else fmt(old)
        b = "—" if new is None else fmt(new)
        print(f"{label:<16} {a:>14} {b:>14} {text:>12}")
    if any(r["current"] is None or r["baseline"] is None for r in report["metrics"].values()):
        print("Missing usage, prices or timings prevent a full comparison.")
    if min(report["baseline_runs"], report["current_runs"]) < 5:
        print("Small sample. Compare similar workloads before drawing conclusions.")


def markdown(report, monthly_runs=None):
    """Only allow aggregate numeric measurements into a pull request."""
    before, after = report["baseline_runs"], report["current_runs"]
    lines = [
        "## TraceMeter comparison",
        "",
        f"Baseline {before:,} runs · Current {after:,} runs",
        "",
        "| Metric | Baseline | Current | Change |",
        "| --- | ---: | ---: | ---: |",
    ]
    for key, label, fmt in (
        ("avg_cost_usd", "Cost per run", _money),
        ("avg_tokens", "Tokens per run", lambda n: f"{n:,.1f}"),
        ("median_ms", "Median latency", _duration),
        ("p95_ms", "P95 latency", _duration),
        ("error_rate_pct", "Error rate", lambda n: f"{n:.2f}%"),
    ):
        row = report["metrics"][key]
        old, new, delta = row["baseline"], row["current"], row["change"]
        change = (
            "—"
            if old is None or new is None
            else "From zero"
            if delta is None
            else f"{delta:+.2f}{row['unit']}"
        )
        cells = [
            label,
            fmt(old) if old is not None else "—",
            fmt(new) if new is not None else "—",
            change,
        ]
        lines.append("| " + " | ".join(cells) + " |")
    cost = report["metrics"]["avg_cost_usd"]
    if monthly_runs and None not in (cost["baseline"], cost["current"]):
        delta = (cost["current"] - cost["baseline"]) * monthly_runs
        lines.extend(
            [
                "",
                f"Estimated change at {monthly_runs:,} similar runs per month · **{'+$' if delta > 0 else '-$' if delta < 0 else '$'}{abs(delta):,.2f}**",
            ]
        )
    lines.extend(["", "A dash indicates incomplete measurements. Compare equivalent workloads."])
    if min(before, after) < 5:
        lines.append("Small sample. Repeat the evaluation before drawing conclusions.")
    return "\n".join(lines)
