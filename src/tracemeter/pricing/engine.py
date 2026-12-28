"""Cost calculation from `gen_ai.usage.*` token attributes.

This is the layer OTel's GenAI conventions deliberately leave out: the
spec standardizes *how token counts are reported*, not what they cost.
TraceMeter maintains a versioned, PR-friendly pricing table and computes
cost automatically -- no custom instrumentation required as long as the
spans already carry standard usage attributes.

Unknown models fail open: tokens/latency are still logged, cost is
reported as `None` (surfaced in the UI as "unknown") rather than silently
wrong.
"""

from __future__ import annotations

import json
import math
import os
import re
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Optional

from tracemeter.pricing.billing import bill, selected_rate

_DEFAULT_PRICES_PATH = Path(__file__).parent / "prices.json"

# Matches a dated-snapshot suffix appended to a base model name, e.g. the
# "-2024-08-06" in "gpt-4o-2024-08-06" or the "-20241022" in
# "claude-3-5-sonnet-20241022". Deliberately does NOT match arbitrary
# suffixes like "-mini" -- that distinction is what stops "o1-mini" from
# incorrectly falling back to "o1"'s price (a real bug caught by a test).
_DATED_SUFFIX_RE = re.compile(r"^-(\d{4}-\d{2}-\d{2}|\d{8})$")


@lru_cache(maxsize=1)
def _load_prices(path_str: str) -> dict:
    with open(path_str, "r") as f:
        return json.load(f)


def _prices_path() -> str:
    return os.environ.get("TRACEMETER_PRICING_PATH", str(_DEFAULT_PRICES_PATH))


def _find_model_rate(system: Optional[str], model: str, table: dict) -> Optional[dict]:
    systems = (
        [table["models"][system]]
        if system in table.get("models", {})
        else list(table.get("models", {}).values())
    )
    for models in systems:
        if model in models:
            return models[model]
    # Fallback: dated-snapshot model names (e.g. "gpt-4o-2024-08-06") should
    # still match their base entry ("gpt-4o"). Only strip a suffix that
    # actually looks like a date -- a plain prefix match would also (and
    # incorrectly) match unrelated sibling models like "o1-mini" against "o1".
    best: Optional[dict] = None
    best_len = -1
    for models in systems:
        for key, rate in models.items():
            if model.startswith(key) and len(key) > best_len:
                suffix = model[len(key) :]
                if suffix and not _DATED_SUFFIX_RE.match(suffix):
                    continue
                best = rate
                best_len = len(key)
    return best


class PricingEngine:
    def __init__(self, prices_path: Optional[str] = None):
        self._path = prices_path or _prices_path()
        self._use_updates = not prices_path and not os.environ.get("TRACEMETER_PRICING_PATH")

    def reload(self) -> None:
        _load_prices.cache_clear()

    def generation_rates(self) -> list[dict]:
        """Return a snapshot for the simulator, honoring overrides and cached prices."""
        tables = [_load_prices(self._path)]
        if self._use_updates:
            from tracemeter.pricing.updates import active_prices

            tables.append(active_prices())
        rates = {}
        for table in tables:
            for provider, models in table.get("models", {}).items():
                for model, rate in models.items():
                    rate = selected_rate(rate)
                    if (
                        not rate
                        or "embed" in model.lower()
                        or not all(
                            type(rate.get(key)) in (float, int)
                            and math.isfinite(rate[key])
                            and rate[key] >= 0
                            for key in ("input", "output")
                        )
                    ):
                        continue
                    rates[provider, model] = {
                        "provider": provider,
                        "model": model,
                        "input": rate["input"],
                        "output": rate["output"],
                    }
        return [rates[key] for key in sorted(rates)]

    def quote(
        self,
        model,
        input_tokens=0,
        output_tokens=0,
        reasoning_tokens=0,
        system=None,
        *,
        cached_tokens=0,
        cache_write_tokens=0,
        cache_write_1h_tokens=0,
        batch=False,
        as_of=None,
        include_breakdown=False,
    ):
        """Return an auditable estimate. Cache counts are subsets of input_tokens."""
        if not isinstance(model, str) or not model:
            return None
        if (
            type(output_tokens) is not int
            or type(reasoning_tokens) is not int
            or min(output_tokens, reasoning_tokens) < 0
        ):
            return None
        tables = []
        if as_of is not None:
            as_of = date.fromisoformat(as_of).isoformat()
        if self._use_updates:
            from tracemeter.pricing.updates import active_prices, historical_prices

            if as_of:
                tables.extend(("feed", t) for t in historical_prices(as_of))
            else:
                tables.append(("feed", active_prices()))
        tables.append(("bundled" if self._use_updates else "custom", _load_prices(self._path)))
        for source, table in tables:
            if system in (
                "openai",
                "anthropic",
                "ollama",
                "openrouter",
                "gemini",
                "bedrock",
            ) and system not in table.get("models", {}):
                continue
            if as_of and table.get("as_of", "") > as_of and source != "custom":
                continue
            raw = _find_model_rate(system, model, table)
            if not raw:
                continue
            rate = selected_rate(raw, as_of)
            if not rate:
                return None
            breakdown = {} if include_breakdown else None
            amount = bill(
                rate,
                input_tokens,
                output_tokens + reasoning_tokens,
                cached=cached_tokens,
                write=cache_write_tokens,
                write_1h=cache_write_1h_tokens,
                batch=batch,
                breakdown=breakdown,
            )
            if amount is None:
                return None
            return {
                "usd": amount,
                **({"breakdown": breakdown} if include_breakdown else {}),
                "source": source,
                "as_of": rate.get("effective_from", table.get("as_of", "unspecified")),
            }
        return None

    def compute_cost(
        self,
        model: Optional[str],
        input_tokens: int = 0,
        output_tokens: int = 0,
        reasoning_tokens: int = 0,
        system: Optional[str] = None,
        **options,
    ) -> Optional[float]:
        quote = self.quote(model, input_tokens, output_tokens, reasoning_tokens, system, **options)
        return quote["usd"] if quote else None


def compute_cost(
    model: Optional[str],
    input_tokens: int = 0,
    output_tokens: int = 0,
    reasoning_tokens: int = 0,
    system: Optional[str] = None,
    **options,
) -> Optional[float]:
    return PricingEngine().compute_cost(
        model, input_tokens, output_tokens, reasoning_tokens, system, **options
    )


def record_price(attrs, system, model, inputs, outputs, reasoning=0):
    """Keep the source and effective date with each estimate, even after a refresh."""
    try:
        quote = PricingEngine().quote(
            model,
            inputs,
            outputs,
            reasoning,
            system,
            cached_tokens=attrs.get("gen_ai.usage.cache_read.input_tokens", 0),
            cache_write_tokens=attrs.get("gen_ai.usage.cache_creation.input_tokens", 0),
            cache_write_1h_tokens=attrs.get("tracemeter.usage.cache_write_1h", 0),
            batch=attrs.get("tracemeter.batch", False),
            include_breakdown=True,
        )
    except (OSError, TypeError, ValueError, KeyError, AttributeError, OverflowError):
        quote = None
    if quote:
        attrs["tracemeter.cost.usd"] = quote["usd"]
        for kind, line in quote["breakdown"].items():
            attrs[f"tracemeter.price.{kind}.tokens"] = line["tokens"]
            attrs[f"tracemeter.price.{kind}.per_million"] = line["per_million"]
        attrs["tracemeter.price.source"] = quote["source"]
        attrs["tracemeter.price.as_of"] = quote["as_of"]
    else:
        attrs["tracemeter.cost.unknown"] = True
