"""Opt-in, local cache of standard OpenAI and Anthropic token prices."""

from __future__ import annotations

import json
import logging
import math
import re
import tempfile
import threading
import time
from datetime import datetime, timezone
from functools import lru_cache
from http.client import HTTPException
from pathlib import Path
from urllib.request import urlopen

from tracemeter.pricing.billing import feed_rate, validate_schedule

FEED = "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json"
MAX_BYTES = 16 * 1024 * 1024
DAY = 86400
_RETRY_DELAY = 3600
_PROVIDERS = {"openai", "anthropic"}
UPDATE_ERRORS = (OSError, HTTPException, ValueError, RecursionError, OverflowError)
_lock = threading.Lock()
_retry_after = 0.0


def directory() -> Path:
    return Path.home() / ".tracemeter" / "pricing"


def _valid_rate(value: object, *, zero_allowed: bool = False) -> bool:
    return (
        type(value) in (int, float)
        and (value >= 0 if zero_allowed else value > 0)
        and value <= 10000
        and math.isfinite(value)
    )


def _validate(models: dict) -> None:
    if not isinstance(models, dict) or set(models) != _PROVIDERS:
        raise ValueError("Expected OpenAI and Anthropic pricing")
    for provider, rows in models.items():
        if not isinstance(rows, dict) or len(rows) < 5:
            raise ValueError(f"Incomplete pricing for {provider}")
        for name, rate in rows.items():
            if (
                not isinstance(rate, dict)
                or not _valid_rate(rate.get("input"))
                or not _valid_rate(
                    rate.get("output"), zero_allowed=name.startswith("text-embedding-")
                )
            ):
                raise ValueError(f"Invalid token rates for {name}")
            validate_schedule(rate)


def parse_feed(data: bytes) -> dict:
    feed = json.loads(data)
    if not isinstance(feed, dict):
        raise ValueError("Unexpected pricing feed format")
    models = {provider: {} for provider in sorted(_PROVIDERS)}
    for name, entry in feed.items():
        if not isinstance(entry, dict) or not re.fullmatch(r"[a-zA-Z0-9._-]{1,128}", name):
            continue
        provider = entry.get("litellm_provider")
        if provider not in ("openai", "anthropic"):
            continue
        if entry.get("mode") not in ("chat", "responses", "embedding"):
            continue
        rates = feed_rate(entry)
        if not {"input", "output"} <= rates.keys():
            raise ValueError(f"Missing token rate for {name}")
        models[provider][name] = rates
    _validate(models)
    return models


def refresh(path: Path) -> dict:
    with urlopen(FEED, timeout=10) as response:
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Pricing feed exceeds size limit")
    models = parse_feed(data)
    previous = cached(path)
    if previous:
        for provider, old in previous["models"].items():
            if len(models[provider].keys() & old.keys()) < len(old) * 0.8:
                raise ValueError(f"Too many missing {provider} models. Keeping cached prices.")
    table = {
        "schema_version": 1,
        "as_of": datetime.now(timezone.utc).date().isoformat(),
        "models": models,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    f = tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False)
    temp = Path(f.name)
    try:
        with f:
            json.dump(table, f, sort_keys=True)
        if previous and previous["models"] != models:
            # Archive only validated public rates. No trace data or private overrides.
            from hashlib import sha256

            history = path.parent / "history"
            history.mkdir(exist_ok=True)
            data = json.dumps(previous, sort_keys=True).encode()
            (history / (sha256(data).hexdigest() + ".json")).write_bytes(data)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return table


@lru_cache(maxsize=1)
def _read(path: Path, modified: int) -> dict:
    table = json.loads(path.read_bytes())
    if not isinstance(table, dict) or table.get("schema_version") != 1:
        raise ValueError("Unsupported price cache")
    if not isinstance(table.get("as_of"), str):
        raise ValueError("Missing price cache date")
    datetime.strptime(table["as_of"], "%Y-%m-%d")
    _validate(table.get("models"))
    return table


def cached(path: Path) -> dict:
    try:
        return _read(path, path.stat().st_mtime_ns)
    except UPDATE_ERRORS:
        return {}


def _background(path: Path) -> None:
    try:
        refresh(path)
    except UPDATE_ERRORS as exc:
        logging.getLogger(__name__).warning("Price refresh failed, using local rates: %s", exc)
    finally:
        _lock.release()


def active_prices() -> dict:
    """Never wait for a network request in a traced call."""
    global _retry_after
    try:
        root = directory()
        path = root / "prices.json"
        if not (root / "enabled").is_file():
            return {}
        table = cached(path)
        if table and time.time() - path.stat().st_mtime < DAY:
            return table
    except (OSError, RuntimeError):
        return {}
    if time.monotonic() >= _retry_after and _lock.acquire(blocking=False):
        _retry_after = time.monotonic() + _RETRY_DELAY
        try:
            threading.Thread(target=_background, args=(path,), daemon=True).start()
        except RuntimeError:
            _lock.release()
    return table


def historical_prices(day):
    """Use only local snapshots. A historical lookup never starts a refresh."""
    root = directory()
    if not (root / "enabled").is_file():
        return []
    files = [
        root / "prices.json",
        *sorted(
            (root / "history").glob("*.json"), key=lambda p: p.stat().st_mtime_ns, reverse=True
        ),
    ]
    found = [t for t in map(cached, files) if t and t["as_of"] <= day]
    return sorted(found, key=lambda t: t["as_of"], reverse=True)
