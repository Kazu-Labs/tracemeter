"""Text billing rules. Input counts include cache reads and writes."""

from datetime import date
from math import isfinite
import re


def money(value):
    return type(value) in (int, float) and 0 <= value <= 1e9 and isfinite(value)


def selected_rate(rate, as_of=None):
    """A dated override replaces the entire schedule, including special rates."""
    day = date.fromisoformat(as_of) if as_of is not None else date.today()
    choices = [rate, *rate.get("history", [])]
    dated = [(date.fromisoformat(row.get("effective_from", "0001-01-01")), row) for row in choices]
    return max(
        (pair for pair in dated if pair[0] <= day), key=lambda p: p[0], default=(None, None)
    )[1]


def bill(rate, inputs, outputs, *, cached=0, write=0, write_1h=0, batch=False, breakdown=None):
    """One tier per request. Do not infer discounts for unsupported combinations."""
    counts = (inputs, outputs, cached, write, write_1h)
    if any(type(n) is not int or not 0 <= n <= 10**15 for n in counts):
        return None
    if cached + write > inputs or write_1h > write or type(batch) is not bool:
        return None
    tiers = rate.get("above", {})
    threshold = max((int(k) for k in tiers if inputs > int(k)), default=None)
    if threshold is not None:
        rate = tiers[str(threshold)]
    if batch:
        rate = rate.get("batch", {})
    by_kind = dict(
        input=inputs - cached - write,
        output=outputs,
        cached=cached,
        write=write - write_1h,
        write_1h=write_1h,
    )
    if any(not money(rate.get(k)) for k, v in by_kind.items() if v or k in ("input", "output")):
        return None
    # Capture only the rates actually charged. Never reprice an old trace for display.
    if breakdown is not None:
        for key, tokens in by_kind.items():
            if tokens:
                breakdown[key] = {"tokens": tokens, "per_million": rate[key]}
    return round(sum(n * rate[k] for k, n in by_kind.items() if n) / 1e6, 8)


def feed_rate(entry):
    """Normalize explicit LiteLLM text rates into USD per million tokens."""
    fields = {
        "input": "input_cost_per_token",
        "output": "output_cost_per_token",
        "cached": "cache_read_input_token_cost",
        "write": "cache_creation_input_token_cost",
        "write_1h": "cache_creation_input_token_cost_above_1hr",
    }

    def values(suffix):
        result = {}
        for key, source in fields.items():
            if source + suffix not in entry:
                continue
            price = entry[source + suffix]
            if not money(price) or price > 0.01:
                raise ValueError(f"Invalid {key} token rate")
            result[key] = round(price * 1e6, 10)
        return result

    def tier(suffix):
        rates = values(suffix)
        batch = values(suffix + "_batches")
        if batch:
            rates["batch"] = batch
        return rates

    rates = tier("")
    for key in entry:
        match = re.fullmatch(r"(?:input|output)_cost_per_token_above_(\d+)(k?)_tokens", key)
        if match:
            n = int(match[1]) * (1000 if match[2] else 1)
            rates.setdefault("above", {})[str(n)] = tier(key[key.index("_above_") :])
    return rates


def validate_schedule(rate):
    """Check every optional rate, even if no corresponding calls were captured yet."""

    def check(row):
        if not isinstance(row, dict) or any(
            not money(row.get(key))
            for key in ("input", "output", "cached", "write", "write_1h")
            if key in ("input", "output") or key in row
        ):
            raise ValueError("Invalid token prices")

    if not isinstance(rate, dict) or not isinstance(rate.get("history", []), list):
        raise ValueError("Expected a price schedule with optional history")
    dates = set()
    for entry in [rate, *rate.get("history", [])]:
        check(entry)
        start = entry.get("effective_from")
        if start is not None or entry is not rate:
            if (
                not isinstance(start, str)
                or date.fromisoformat(start).isoformat() != start
                or start in dates
            ):
                raise ValueError("Invalid or duplicate effective date")
            dates.add(start)
        tiers = entry.get("above", {})
        if not isinstance(tiers, dict) or any(
            not re.fullmatch(r"[1-9][0-9]{0,14}", k) for k in tiers
        ):
            raise ValueError("Invalid context threshold")
        for tier in [entry, *tiers.values()]:
            check(tier)
            if "batch" in tier:
                check(tier["batch"])
