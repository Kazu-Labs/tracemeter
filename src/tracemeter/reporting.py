"""Read-only CLI for CI thresholds and aggregate HTML snapshots."""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from tracemeter.insights import analyze
from tracemeter.projects import add_database, database, project_name, project_path
from tracemeter.regression import comparison, print_comparison, markdown
from tracemeter.storage.sqlite_store import SqliteStore


def _limit(text):
    value = float(text)
    if not math.isfinite(value) or value < 0:
        raise argparse.ArgumentTypeError("expected a finite, non-negative number")
    return value


def _count(text):
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("expected a non-negative count")
    return value


def add_commands(subparsers):
    common = argparse.ArgumentParser(add_help=False)
    add_database(common)
    common.add_argument("--name", help="Match traces containing this step name (substring)")
    common.add_argument("--model", help="Match whole traces using this model")
    common.set_defaults(func=_execute)
    check = subparsers.add_parser(
        "check",
        parents=[common],
        help="Check spend, latency, token and error limits in CI",
        epilog="Exit 0 for pass, 1 for failed checks, 2 for invalid input or missing traces.",
    )
    check.add_argument(
        "--require-model-calls",
        action="store_true",
        help="Require at least one recorded model call per run",
    )
    check.add_argument("--max-cost", type=_limit, metavar="USD", help="Total spend")
    check.add_argument("--max-avg-cost", type=_limit, metavar="USD", help="Mean cost per run")
    check.add_argument("--max-p95-ms", type=_limit, metavar="MS", help="95th percentile latency")
    check.add_argument("--max-errors", type=_count, metavar="N", help="Failed runs")
    check.add_argument(
        "--max-tokens", type=_count, metavar="N", help="Total input and output tokens"
    )
    compare = subparsers.add_parser(
        "compare",
        parents=[common],
        help="Compare cost, latency and error rate with a previous batch",
    )
    compare.add_argument(
        "--markdown", action="store_true", help="Write a private Markdown summary to stdout"
    )
    compare.add_argument(
        "--monthly-runs", type=_count, help="Project the difference at this volume"
    )
    for parser in (compare, check):
        group = parser.add_mutually_exclusive_group(required=parser is compare)
        group.add_argument("--baseline", type=Path, help="Reference database")
        group.add_argument("--baseline-project", type=project_name, help="Reference project")
        parser.add_argument("--json", action="store_true", help="Print machine-readable results")
    check.add_argument(
        "--max-p95-increase-pct",
        type=_limit,
        metavar="PCT",
        help="Allowed increase in P95 latency versus baseline",
    )
    check.add_argument(
        "--max-error-increase-pp",
        type=_limit,
        metavar="PP",
        help="Allowed increase in error rate in percentage points",
    )
    check.add_argument(
        "--max-cost-increase-pct",
        type=_limit,
        metavar="PCT",
        help="Allowed increase in average cost per run versus --baseline",
    )
    check.add_argument(
        "--allow-unpriced",
        action="store_true",
        help="Allow partial costs in cost checks, counting known spend only",
    )
    report = subparsers.add_parser(
        "report", parents=[common], help="Create a standalone HTML report for sharing"
    )
    report.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("tracemeter.html"),
        help="New HTML file (default: tracemeter.html)",
    )
    report.add_argument("--include-names", action="store_true", help="Show original pipeline names")


def _read(path, args):
    if not path.is_file():
        raise ValueError(f"No database at {path}. Record traces first or check --db.")
    with closing(SqliteStore(path, read_only=True)) as store:
        data = analyze(store, include_rates=False, name_contains=args.name, model=args.model)
    if not data["totals"]:
        raise ValueError(f"No matching traces in {path}. Check your filters or record a run.")
    return data


def _baseline(args):
    path = project_path(args.baseline_project) if args.baseline_project else args.baseline
    if not path:
        return None
    if path.samefile(database(args)):
        raise ValueError("Choose a baseline different from the current database.")
    return _read(path, args)


def _check(data, args):
    baseline = _baseline(args)
    relative = any(
        v is not None
        for v in (args.max_cost_increase_pct, args.max_p95_increase_pct, args.max_error_increase_pp)
    )
    if bool(baseline) != relative:
        raise ValueError("Use a baseline and at least one relative limit together.")
    changes = comparison(baseline, data) if baseline else None
    metrics = data["totals"]
    checks = []

    def limit(name, actual, maximum):
        if maximum is not None:
            checks.append(
                dict(
                    metric=name,
                    actual=actual,
                    limit=maximum,
                    passed=actual is not None and actual <= maximum,
                )
            )

    def average_cost(batch):
        if not args.allow_unpriced and batch["priced"] < batch["measured"]:
            return None
        # Partial-spend mode uses only runs with at least one recorded price.
        observed = batch["measured"]
        return batch["cost_usd"] / observed if observed else None

    average = average_cost(metrics)
    limit("cost_usd", metrics["cost_usd"] if metrics["measured"] else None, args.max_cost)
    limit("avg_cost_usd", average, args.max_avg_cost)

    def relative_limit(name, old, new, pct):
        ceiling = round(old * (1 + pct / 100), 12) if old is not None else 0
        if not math.isfinite(ceiling):
            raise ValueError("Baseline limit is out of range.")
        limit(name, round(new, 12) if new is not None and old is not None else None, ceiling)
        checks[-1]["baseline"] = old

    if args.max_cost_increase_pct is not None:
        previous = baseline["totals"]
        reference = average_cost(previous)
        relative_limit("relative_avg_cost_usd", reference, average, args.max_cost_increase_pct)
        if not args.allow_unpriced:
            limit("baseline_unpriced_spans", baseline["unknown"], 0)
            limit("baseline_unmeasured_runs", previous["unmeasured"], 0)
    if checks and not args.allow_unpriced:
        limit("unpriced_spans", data["unknown"], 0)
        limit("unmeasured_runs", metrics["unmeasured"], 0)
    if args.require_model_calls:
        limit("runs_without_model_calls", metrics["no_calls"], 0)
        if baseline:
            limit("baseline_runs_without_model_calls", baseline["totals"]["no_calls"], 0)
    if args.max_p95_ms is not None or args.max_p95_increase_pct is not None:
        limit("incomplete_runs", metrics["runs"] - metrics["completed"], 0)
        limit("p95_ms", metrics["p95_ms"], args.max_p95_ms)
    if args.max_p95_increase_pct is not None:
        previous = baseline["totals"]
        limit("baseline_incomplete_runs", previous["runs"] - previous["completed"], 0)
        relative_limit(
            "relative_p95_ms", previous["p95_ms"], metrics["p95_ms"], args.max_p95_increase_pct
        )
    if args.max_error_increase_pp is not None:
        rate = changes["metrics"]["error_rate_pct"]
        limit("error_increase_pp", round(rate["change"], 12), args.max_error_increase_pp)
    limit("failed_runs", metrics["errors"], args.max_errors)
    limit("tokens", metrics["tokens"], args.max_tokens)
    if not checks:
        raise ValueError("Choose at least one limit. Run tracemeter check --help for options.")

    passed = all(c["passed"] for c in checks)
    if args.json:
        print(
            json.dumps(
                dict(
                    passed=passed,
                    runs=metrics["runs"],
                    unpriced_spans=data["unknown"],
                    unmeasured_runs=metrics["unmeasured"],
                    runs_without_model_calls=metrics["no_calls"],
                    priced_runs=metrics["priced"],
                    checks=checks,
                    **({"comparison": changes} if changes else {}),
                ),
                allow_nan=False,
            )
        )
    else:
        noun = "run" if metrics["runs"] == 1 else "runs"
        spend = (
            f"${metrics['cost_usd']:.8f} known spend"
            if metrics["measured"]
            else "No recorded prices"
        )
        print(f"{metrics['runs']} {noun} · {spend} · {data['unknown']} unpriced spans")
        if metrics["unmeasured"]:
            missing = metrics["unmeasured"]
            print(
                f"{missing} {'run' if missing == 1 else 'runs'} had no recorded model call or cost. "
                "Check client instrumentation with tracemeter doctor."
            )
        if metrics["missing_usage"]:
            print("Missing token usage. Request usage and finish reading any streams.")
        if metrics["missing_price"]:
            print("Missing cost. Check the model ID and tracemeter prices status.")
        if changes:
            print_comparison(changes)
        for c in checks:
            mark = "PASS" if c["passed"] else "FAIL"
            actual = "unavailable" if c["actual"] is None else f"{c['actual']:.10g}"
            print(f"{mark}  {c['metric']}  {actual}  (limit {c['limit']:.10g})")
    return 0 if passed else 1


def _execute(args):
    try:
        data = _read(database(args), args)
        if args.command == "compare":
            changes = comparison(_baseline(args), data)
            if args.markdown and args.json:
                raise ValueError("Choose either --json or --markdown.")
            if args.monthly_runs is not None and not args.markdown:
                raise ValueError("--monthly-runs needs --markdown.")
            if args.markdown:
                print(markdown(changes, args.monthly_runs))
            elif args.json:
                print(json.dumps(changes, allow_nan=False))
            else:
                print_comparison(changes)
            return 0
        if args.command == "check":
            return _check(data, args)
        from tracemeter.report import render_report

        html = render_report(data, include_names=args.include_names)
        with args.output.open("x", encoding="utf-8") as f:
            f.write(html)
        runs = data["totals"]["runs"]
        noun = "run" if runs == 1 else "runs"
        print(f"Saved {runs} {noun} to {args.output}")
        return 0
    except (ValueError, OSError, sqlite3.Error) as exc:
        if getattr(args, "json", False):
            print(json.dumps({"passed": False, "error": str(exc)}))
        else:
            print(f"TraceMeter: {exc}", file=sys.stderr)
        return 2
