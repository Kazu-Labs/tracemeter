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
from tracemeter.storage.sqlite_store import SqliteStore, default_db_path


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
    common.add_argument("--db", type=Path, help="Existing trace database")
    common.add_argument("--name", help="Match traces containing this step name (substring)")
    common.add_argument("--model", help="Match whole traces using this model")
    common.set_defaults(func=_execute)
    check = subparsers.add_parser(
        "check",
        parents=[common],
        help="Check spend, latency, token and error limits in CI",
        epilog="Exit 0 for pass, 1 for failed checks, 2 for invalid input or missing traces.",
    )
    check.add_argument("--max-cost", type=_limit, metavar="USD", help="Total spend")
    check.add_argument("--max-avg-cost", type=_limit, metavar="USD", help="Mean cost per run")
    check.add_argument("--max-p95-ms", type=_limit, metavar="MS", help="95th percentile latency")
    check.add_argument("--max-errors", type=_count, metavar="N", help="Failed runs")
    check.add_argument(
        "--max-tokens", type=_count, metavar="N", help="Total input and output tokens"
    )
    check.add_argument(
        "--baseline", type=Path, help="Reference database for cost regression checks"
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
    check.add_argument("--json", action="store_true", help="Print machine-readable results")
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


def _check(data, args):
    if (args.baseline is None) != (args.max_cost_increase_pct is None):
        raise ValueError("Use --baseline and --max-cost-increase-pct together.")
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

    average = metrics["cost_usd"] / metrics["runs"]
    limit("cost_usd", metrics["cost_usd"], args.max_cost)
    limit("avg_cost_usd", average, args.max_avg_cost)
    if args.baseline:
        if args.baseline.samefile(args.db or default_db_path()):
            raise ValueError("Choose a baseline different from the current database.")
        baseline = _read(args.baseline, args)
        previous = baseline["totals"]
        reference = previous["cost_usd"] / previous["runs"]
        ceiling = round(reference * (1 + args.max_cost_increase_pct / 100), 12)
        if not math.isfinite(ceiling):
            raise ValueError("Baseline cost limit is out of range.")
        limit("relative_avg_cost_usd", round(average, 12), ceiling)
        checks[-1]["baseline"] = reference
        if not args.allow_unpriced:
            limit("baseline_unpriced_spans", baseline["unknown"], 0)
    if checks and not args.allow_unpriced:
        limit("unpriced_spans", data["unknown"], 0)
    if args.max_p95_ms is not None:
        limit("incomplete_runs", metrics["runs"] - metrics["completed"], 0)
        limit("p95_ms", metrics["p95_ms"], args.max_p95_ms)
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
                    checks=checks,
                ),
                allow_nan=False,
            )
        )
    else:
        noun = "run" if metrics["runs"] == 1 else "runs"
        print(
            f"{metrics['runs']} {noun} · ${metrics['cost_usd']:.8f} known spend · "
            f"{data['unknown']} unpriced spans"
        )
        for c in checks:
            mark = "PASS" if c["passed"] else "FAIL"
            actual = "unavailable" if c["actual"] is None else f"{c['actual']:.10g}"
            print(f"{mark}  {c['metric']}  {actual}  (limit {c['limit']:.10g})")
    return 0 if passed else 1


def _execute(args):
    try:
        data = _read(args.db or default_db_path(), args)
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
