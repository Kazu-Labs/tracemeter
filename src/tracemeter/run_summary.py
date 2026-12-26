"""Collect only this launch's completed measurements, including worker threads."""

from __future__ import annotations

import os
import shlex
import sys
import threading
import time
from collections import Counter, defaultdict
from contextlib import contextmanager

from tracemeter import semconv as sc, tracer
from tracemeter.advice import alternative, generation, valid
from tracemeter.pricing.engine import PricingEngine
from tracemeter.report import _money


def _label(value):
    return "".join(c for c in value if c.isprintable())[:80]


class Measurements:
    def __init__(self):
        self.lock = threading.Lock()
        self.started = time.monotonic()
        self.calls = self.tokens = self.errors = self.unknown = self.spans = 0
        self.priced = 0
        self.cost = 0.0
        self.spend = Counter()
        self.sources = defaultdict(lambda: dict(calls=0, inputs=0, outputs=0, cost=0.0))

    def record(self, span):
        attrs = span.attributes
        model = attrs.get(sc.GEN_AI_REQUEST_MODEL) or attrs.get(sc.GEN_AI_RESPONSE_MODEL)
        operation = attrs.get(sc.GEN_AI_OPERATION_NAME)
        inputs, outputs = (
            attrs.get(sc.GEN_AI_USAGE_INPUT_TOKENS),
            attrs.get(sc.GEN_AI_USAGE_OUTPUT_TOKENS),
        )
        cost = attrs.get(sc.TRACEMETER_COST_USD)
        with self.lock:
            self.spans += 1
            call = (
                bool(model)
                or inputs is not None
                or outputs is not None
                or operation in sc.MODEL_OPERATIONS
            )
            if call:
                self.calls += 1
                self.errors += span.status == "error"
                self.tokens += sum(n for n in (inputs, outputs) if valid(n))
            unknown = attrs.get(sc.TRACEMETER_COST_UNKNOWN)
            if not valid(cost) or unknown:
                if call or unknown or cost is not None:
                    self.unknown += 1
                return
            self.priced += 1
            model = str(model or ("Unknown model" if call else "Manual cost"))
            self.cost += cost
            self.spend[model] += cost
            if (
                generation(model, operation)
                and valid(inputs)
                and valid(outputs)
                and inputs + outputs
            ):
                source = self.sources[model]
                source["calls"] += 1
                source["inputs"] += inputs
                source["outputs"] += outputs
                source["cost"] += cost

    def lines(self, args, failed):
        elapsed = time.monotonic() - self.started
        yield f"TraceMeter · {elapsed:.2f}s" + (" · script failed" if failed else "")
        if self.calls or self.priced or self.unknown:
            spend = _money(self.cost) if self.priced else ""
            if self.unknown:
                spend += (" + " if spend else "") + f"{self.unknown} unpriced"
            yield (
                f"{self.calls} model call{'s' if self.calls != 1 else ''} · "
                f"{self.tokens:,} tokens · {self.errors} failed · {spend}"
            )
            if self.cost:
                model, spend = self.spend.most_common(1)[0]
                safe = _label(model)
                yield f"{safe} accounts for {spend / self.cost:.0%} of known spend."
                if not (failed or self.errors or self.unknown):
                    yield (
                        f"Estimated monthly cost {_money(self.cost * 10000)} for 10,000 "
                        "similar runs at the same rates."
                    )
                sources = [dict(model=m, **s) for m, s in self.sources.items()]
                if sources and not (failed or self.errors or self.unknown):
                    suggestion = alternative(sources, PricingEngine().generation_rates())
                    if suggestion:
                        yield (
                            f"Try {_label(suggestion['target'])} for {_label(suggestion['model'])}. "
                            f"Estimated savings {_money(suggestion['saved'])} at the same token "
                            "counts. Verify quality first."
                        )
        else:
            yield "No model calls recorded. Check your client with tracemeter doctor or use --provider litellm for LiteLLM."
        if self.spans and not args.open:
            command = "tracemeter serve --open"
            if args.project:
                command += f" --project {args.project}"
            elif args.db:
                command += " --db " + shlex.quote(str(args.db))
            yield f"Dashboard  {command}"


@contextmanager
def summarize(args):
    metrics = Measurements()
    previous = tracer._observer
    pid = os.getpid()
    tracer._observer = metrics.record
    failed = True
    try:
        yield
        failed = False
    finally:
        tracer._observer = previous
        if os.getpid() == pid:
            try:
                for line in metrics.lines(args, failed):
                    print(line, file=sys.stderr)
            except Exception:
                # A closed stderr or unreadable price table must not mask the script's exit.
                pass
