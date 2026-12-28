"""Compare text responses on a shared exact-match dataset. Offline by default."""

import hashlib
import json
import math
import os
import re
import sys
from pathlib import Path
from statistics import median
from time import monotonic

from tracemeter.advice import valid
from tracemeter.pricing.engine import PricingEngine


EXAMPLES = Path(__file__).with_name("examples")


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_cases(path):
    cases = _load(path)
    if not isinstance(cases, list) or not cases:
        raise ValueError("Provide a nonempty array of cases.")
    by_id = {}
    for case in cases:
        if not isinstance(case, dict) or any(
            not isinstance(case.get(k), str) or not case[k].strip()
            for k in ("id", "prompt", "expected")
        ):
            raise ValueError("Each case requires text id, prompt and expected.")
        if case["id"] in by_id:
            raise ValueError("Case IDs must be unique.")
        by_id[case["id"]] = case
    return by_id


def _model(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,149}", value):
        raise ValueError("Invalid model identifier.")
    return value


def _limits(minimum, max_median_ms):
    if max_median_ms is not None and not valid(max_median_ms):
        raise ValueError("Choose a finite non-negative median latency in milliseconds.")
    if not valid(minimum) or minimum > 100:
        raise ValueError("Choose a minimum score from 0 to 100.")


def score(cases, rows, minimum, max_median_ms=None):
    _limits(minimum, max_median_ms)
    if not isinstance(rows, list) or not rows:
        raise ValueError("Provide recorded answers for every case.")
    grouped = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Expected one object per answer.")
        group = grouped.setdefault(_model(row.get("model")), {})
        key = row.get("id")
        if not isinstance(key, str) or key not in cases or key in group:
            raise ValueError("Unknown or duplicate case for a model.")
        if not valid(row.get("latency_ms")) or not isinstance(row.get("answer"), str):
            raise ValueError("Each result needs answer and non-negative latency_ms.")
        if row.get("cost_usd") is not None and not valid(row["cost_usd"]):
            raise ValueError("Cost must be non-negative or null.")
        group[key] = row
    results = []
    for model, answers in grouped.items():
        if answers.keys() != cases.keys():
            raise ValueError("Each model must have exactly one result for each case.")
        passed = sum(
            answers[k]["answer"].strip() == case["expected"].strip() for k, case in cases.items()
        )
        prices = [r.get("cost_usd") for r in answers.values()]
        cost = None if None in prices else 1000 * math.fsum(prices) / len(cases)
        results.append(
            dict(
                model=model,
                passed=passed,
                pass_pct=100 * passed / len(cases),
                median_ms=median(r["latency_ms"] for r in answers.values()),
                cost_per_1000=cost,
            )
        )
    results.sort(
        key=lambda r: (
            r["cost_per_1000"] is None,
            r["cost_per_1000"] or 0,
            -r["pass_pct"],
            r["median_ms"],
            r["model"],
        )
    )
    best = next(
        (
            r["model"]
            for r in results
            if r["cost_per_1000"] is not None
            and r["pass_pct"] >= minimum
            and (max_median_ms is None or r["median_ms"] <= max_median_ms)
        ),
        None,
    )
    report = dict(cases=len(cases), minimum=minimum, recommended=best, models=results)
    if max_median_ms is not None:
        report["max_median_ms"] = max_median_ms
    return report


def plan(cases, models, limit):
    if len(set(models)) != len(models) or not models or not 16 <= limit <= 16384:
        raise ValueError("Choose distinct models and 16–16,384 output tokens.")
    engine = PricingEngine()
    estimates = {}
    for model in models:
        _model(model)
        rates = [
            r
            for r in engine.generation_rates()
            if r["provider"] == "openai" and r["model"] == model
        ]
        if not rates:
            raise ValueError("Choose a priced OpenAI generation model.")
        # Deliberately conservative estimate for plain text. This is not a billing cap.
        prices = [
            engine.compute_cost(model, len(c["prompt"].encode()) + 32, limit, system="openai")
            for c in cases.values()
        ]
        if None in prices:
            raise ValueError("Cannot estimate this workload.")
        estimates[model] = sum(prices)
    fingerprint = json.dumps([cases, models, limit, estimates], ensure_ascii=True)
    return dict(
        calls=len(cases) * len(models),
        estimated_usd=math.fsum(estimates.values()),
        by_model=estimates,
        approval=hashlib.sha256(fingerprint.encode()).hexdigest()[:16],
    )


def live_results(cases, models, limit):
    try:
        from openai import OpenAI
    except ImportError:
        raise ValueError("Install openai>=1.66.0 in this environment.") from None
    if not os.environ.get("OPENAI_API_KEY"):
        raise ValueError("Set OPENAI_API_KEY to run the approved evaluation.")
    engine = PricingEngine()
    # Explicit provider destination. Never use an environment-supplied proxy base URL.
    try:
        client = OpenAI(base_url="https://api.openai.com/v1", max_retries=0, timeout=60)
    except Exception:
        raise ValueError("Could not initialize OpenAI. Check your SDK and environment.") from None
    rows = []
    try:
        for model in models:
            for key, case in cases.items():
                start = monotonic()
                response = client.responses.create(
                    model=model, input=case["prompt"], max_output_tokens=limit, store=False
                )
                elapsed = (monotonic() - start) * 1000
                usage = response.usage
                if response.status != "completed" or not usage or not response.output_text:
                    raise ValueError("No completed answer.")
                cost = engine.compute_cost(
                    model,
                    usage.input_tokens,
                    usage.output_tokens,
                    system="openai",
                    cached_tokens=getattr(
                        getattr(usage, "input_tokens_details", None), "cached_tokens", 0
                    )
                    or 0,
                )
                rows.append(
                    dict(
                        model=model,
                        id=key,
                        answer=response.output_text,
                        latency_ms=elapsed,
                        cost_usd=cost,
                    )
                )
    except Exception:
        raise ValueError(
            f"Stopped after {len(rows)} completed answers. Calls may be billable. Check provider access and the output limit."
        ) from None
    finally:
        client.close()
    return rows


def run(args):
    try:
        if args.example or args.init:
            if args.cases or args.approve:
                raise ValueError("Omit the cases path and approval when using examples.")
            if args.init:
                if args.output:
                    raise ValueError("Use --output only when scoring answers.")
                args.init.mkdir()
                for name in ("cases.json", "answers.json"):
                    (args.init / name).write_bytes((EXAMPLES / name).read_bytes())
                print(
                    json.dumps({"directory": str(args.init)})
                    if args.json
                    else f"Created cases.json and answers.json in {args.init}"
                )
                return 0
            args.cases = EXAMPLES / "cases.json"
            args.recorded = EXAMPLES / "answers.json"
        if not args.cases:
            raise ValueError("Provide a cases JSON file or use --example.")
        cases = load_cases(args.cases)
        _limits(args.min_pass, args.max_median_ms)
        if args.output and args.output.exists():
            raise ValueError("Choose a new report filename.")
        if args.output and not args.output.parent.is_dir():
            raise ValueError("Choose an existing output folder.")
        if args.recorded:
            if args.approve:
                raise ValueError("Approval applies only to live evaluations.")
            rows = _load(args.recorded)
        else:
            summary = plan(cases, args.live, args.max_output)
            if args.approve != summary["approval"]:
                print(
                    json.dumps(summary)
                    if args.json
                    else f"Preview only · {summary['calls']} OpenAI requests · estimated ${summary['estimated_usd']:.6f}\n"
                    "Assumes one token per prompt byte plus 32 and the full output allowance. Actual charges may differ.\n"
                    f"To send the prompts to OpenAI, repeat with --approve {summary['approval']}"
                )
                return 2 if args.approve else 0
            rows = live_results(cases, args.live, args.max_output)
        report = score(cases, rows, args.min_pass, args.max_median_ms)
        payload = json.dumps(report, indent=2, allow_nan=False)
        if args.output:
            with args.output.open("x", encoding="utf-8") as f:
                print(payload, file=f)
        if args.json:
            print(payload)
        else:
            print(f"{len(cases)} cases per model · Exact match · Minimum {args.min_pass:g}%")
            if args.max_median_ms is not None:
                print(f"Maximum median latency · {args.max_median_ms:g} ms")
            for r in report["models"]:
                cost = (
                    "unpriced"
                    if r["cost_per_1000"] is None
                    else f"${r['cost_per_1000']:.4f} / 1,000"
                )
                print(
                    f"{r['model']} · {r['pass_pct']:.1f}% · {r['median_ms']:.0f} ms median · {cost}"
                )
            print("Lowest cost meeting limits ·", report["recommended"] or "No eligible model")
            if not report["recommended"]:
                print(
                    "Check missing costs and compare each model’s pass rate and median latency with your limits."
                )
        return 0 if report["recommended"] else 1
    except (ValueError, OSError, OverflowError) as exc:
        print(f"Evaluation failed. {exc}", file=sys.stderr)
        return 2


def add_evaluation(subparsers):
    parser = subparsers.add_parser("evaluate", help="Compare answer quality, latency and cost")
    parser.add_argument("cases", nargs="?", type=Path)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--example", action="store_true", help="Compare two sample models offline")
    source.add_argument(
        "--init", type=Path, metavar="DIRECTORY", help="Create a new folder of editable examples"
    )
    source.add_argument("--recorded", type=Path, help="JSON answers from a previous evaluation")
    source.add_argument(
        "--live", nargs="+", metavar="MODEL", help="Preview OpenAI calls and their cost"
    )
    parser.add_argument("--approve", help="Approval code from the matching preview")
    parser.add_argument("--max-output", type=int, default=128)
    parser.add_argument(
        "--max-median-ms", type=float, help="Maximum eligible median latency in milliseconds"
    )
    parser.add_argument("--min-pass", type=float, default=90, help="Minimum exact match percentage")
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "-o", "--output", type=Path, help="New JSON file with aggregate metrics only"
    )
    parser.set_defaults(func=run)
