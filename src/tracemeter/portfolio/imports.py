"""Normalize daily billing exports. Never persist an uploaded file or a provider credential."""

from __future__ import annotations

import csv
import io
import json
import re
from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

from tracemeter.pricing.engine import PricingEngine


class InvalidExport(ValueError):
    """A validation error that is safe to display without exposing uploaded content."""


def _day(value):
    raw = str(value).strip()
    if re.fullmatch(r"\d{10}", raw):
        return datetime.fromtimestamp(int(raw), timezone.utc).date().isoformat()
    if len(raw) == 10:
        return date.fromisoformat(raw).isoformat()
    stamp = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise InvalidExport("Use UTC dates or timestamps with a timezone.")
    return stamp.astimezone(timezone.utc).date().isoformat()


def _rows(text):
    text = text.lstrip("\ufeff \n\r\t")
    if text.startswith("{"):
        data = json.loads(text, parse_float=Decimal)
        if data.get("has_more") or data.get("next_page"):
            raise InvalidExport("Combine all pages before importing a daily costs export.")
        for bucket in data["data"]:
            for item in bucket["results"]:
                yield dict(
                    date=bucket["start_time"],
                    cost_usd=item["amount"]["value"],
                    currency=item["amount"]["currency"],
                    project_id=item.get("project_id"),
                )
        return
    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    headers = [key.strip().lower() for key in reader.fieldnames or []]
    if len(set(headers)) != len(headers):
        raise InvalidExport("Duplicate CSV headers.")
    reader.fieldnames = headers
    for row in reader:
        if None in row or None in row.values():
            raise InvalidExport("Check the number of columns in each row.")
        yield row


def parse(text, source, product):
    """Each source supplies a complete daily total for one product and one kind of cost."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}", source):
        raise InvalidExport("Use a lowercase source name, e.g. openai-main.")
    engine = PricingEngine()
    daily = defaultdict(Decimal)
    projects = set()
    kinds = set()
    count = 0
    try:
        for count, row in enumerate(_rows(text), 1):
            if count > 10000:
                raise InvalidExport("Import at most 10,000 records per file.")
            day = _day(row.get("date") or row.get("start_time"))
            if not "1970" <= day[:4] <= "9998":
                raise InvalidExport("Use dates from 1970 through 9998.")
            if row.get("product") and row["product"] != product:
                raise InvalidExport("The product column must match the selected product key.")
            projects.add(row.get("project_id") or "")
            if len(projects) > 1:
                raise InvalidExport("Split provider projects into separate files before importing.")
            currency = row.get("currency", row.get("amount_currency", "USD"))
            if currency.strip().upper() != "USD":
                raise InvalidExport("Only USD imports are supported.")
            value = row.get("cost_usd", row.get("amount_value"))
            if value is None:
                kinds.add("usage")
                inputs = int(row["input_tokens"])
                outputs = int(row["output_tokens"])
                if not 0 <= min(inputs, outputs) <= max(inputs, outputs) <= 10**12:
                    raise InvalidExport("Invalid token totals.")
                value = engine.compute_cost(
                    row["model"], inputs, outputs, system=row.get("provider") or None
                )
                if value is None:
                    raise InvalidExport("Unknown model. Use a cost_usd export instead.")
            else:
                kinds.add("bill")
            amount = Decimal(str(value))
            if not amount.is_finite() or not 0 <= amount <= 10**10:
                raise InvalidExport("Use nonnegative finite USD amounts.")
            daily[day] += amount
    except (
        csv.Error,
        InvalidOperation,
        TypeError,
        KeyError,
        AttributeError,
        OverflowError,
        OSError,
        RecursionError,
        ValueError,
    ) as exc:
        help_text = "Use date,cost_usd or date,model,input_tokens,output_tokens."
        if isinstance(exc, InvalidExport):
            help_text = str(exc)
        raise InvalidExport(f"Invalid record {count or 1}. {help_text}") from None
    if not daily or len(kinds) != 1:
        raise ValueError("Provide one file of daily charges or one file of token usage.")
    return dict(
        source=source,
        kind=kinds.pop(),
        records=count,
        days={key: float(daily[key]) for key in sorted(daily)},
    )
