"""Offline diagnostics for the interpreter that runs the CLI."""

import json
import os
import platform
import sqlite3
import sys
import tempfile
from contextlib import closing
from importlib.metadata import PackageNotFoundError, version
from importlib.util import find_spec
from pathlib import Path

from tracemeter import __version__
from tracemeter.installation import DASHBOARD_INSTALL, app_install
from tracemeter.pricing import updates
from tracemeter.pricing.billing import validate_schedule
from tracemeter.pricing.engine import _prices_path
from tracemeter.projects import database


def _probe(path):
    # Never initialize or migrate a user's database during diagnostics.
    if path.exists():
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=1)) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
                    conn.execute(
                        "SELECT span_id,trace_id,parent_span_id,name,start_time,end_time,"
                        "status,error_message,attributes FROM spans LIMIT 0"
                    )
            finally:
                conn.rollback()
        return "Writable"
    parent = next(p for p in path.parents if p.exists())
    with tempfile.TemporaryDirectory(dir=parent) as folder:
        with closing(sqlite3.connect(str(Path(folder) / "probe.db"))) as conn:
            conn.execute("CREATE TABLE probe(id INTEGER)")
    return "Can create"


def _pricing():
    table = json.loads(Path(_prices_path()).read_bytes())
    rates = [rate for models in table["models"].values() for rate in models.values()]
    if not rates:
        raise ValueError
    for rate in rates:
        validate_schedule(rate)
    if os.environ.get("TRACEMETER_PRICING_PATH"):
        return f"Custom rates for {len(rates)} models"
    root = updates.directory()
    if (root / "enabled").is_file():
        cache = updates.cached(root / "prices.json")
        if cache:
            return f"Automatic rates cached {cache['as_of']} UTC plus bundled rates"
        return None
    return f"Bundled rates for {len(rates)} models"


def _package(name):
    if find_spec(name) is None:
        return None
    try:
        return version(name)
    except PackageNotFoundError:
        return "local"


def diagnose(args):
    checks = []

    def add(name, message, status="ok", fix=None):
        checks.append(dict(name=name, status=status, message=message, fix=fix))

    source, _ = app_install()
    add("TraceMeter", f"{__version__} · {source}")
    add("Python", f"{platform.python_version()} · {sys.executable}")
    if getattr(args, "test", False):
        if offline_test():
            add("Capture", "Offline sample priced, recorded and read back in memory")
        else:
            add("Capture", "Sample capture failed", "error", "Reinstall TraceMeter")
    installed = clients()
    if installed:
        add("SDKs", ", ".join(installed))
    else:
        add(
            "SDKs",
            "No supported client detected. Manual spans and the demo still work.",
            "optional",
            "Activate your app environment or run python -m pip install openai",
        )
    path = database(args).resolve()
    try:
        add("Database", f"{_probe(path)} · {path}")
    except (OSError, sqlite3.Error) as exc:
        add(
            "Database",
            f"{path} · {exc}",
            "error",
            "Check permissions and locks or select another --db file.",
        )
    try:
        prices = _pricing()
        if prices:
            add("Pricing", prices)
        else:
            add(
                "Pricing",
                "Using bundled rates while the cache is unavailable.",
                "warning",
                "tracemeter prices refresh",
            )
    except (OSError, KeyError, ValueError, TypeError, AttributeError, OverflowError):
        add(
            "Pricing",
            "Unreadable or invalid price table.",
            "error",
            "Check TRACEMETER_PRICING_PATH or reinstall TraceMeter.",
        )
    api, server = _package("fastapi"), _package("uvicorn")
    if api and server:
        add("Dashboard", f"FastAPI {api} · Uvicorn {server}")
    else:
        add(
            "Dashboard",
            "Dashboard dependencies missing.",
            "optional",
            DASHBOARD_INSTALL,
        )
    if args.json:
        print(json.dumps(checks))
    else:
        for row in checks:
            print(f"{row['name']:<11} {row['status']:<9} {row['message']}")
            if row["fix"]:
                print(" " * 22 + row["fix"])
    return int(any(row["status"] == "error" for row in checks))


def offline_test():
    """Exercise a local quote, span write and readback in an isolated database."""
    from tracemeter.pricing.engine import PricingEngine, _DEFAULT_PRICES_PATH
    from tracemeter.storage.sqlite_store import SqliteStore
    from tracemeter.tracer import Tracer

    cost = PricingEngine(str(_DEFAULT_PRICES_PATH)).compute_cost("gpt-4o", 1000, 200)
    with closing(SqliteStore(Path(":memory:"))) as store:
        with Tracer(store).span(
            "offline_sample",
            **{
                "gen_ai.request.model": "gpt-4o",
                "gen_ai.usage.input_tokens": 1000,
                "gen_ai.usage.output_tokens": 200,
                "tracemeter.cost.usd": cost,
            },
        ) as step:
            pass
        row = store.trace_detail(step.trace_id)["measurements"][0]
        return cost is not None and row["model_call"] and row["known_cost"] == cost


def setup_status():
    """Public-safe subset. The server and application may use different Python installations."""
    from time import time

    try:
        prices = _pricing() or "Using bundled rates until the cache refreshes"
    except (ValueError, OSError, KeyError, TypeError, AttributeError, OverflowError):
        prices = "Check your price table with tracemeter doctor"
    return dict(
        python=platform.python_version(),
        version=__version__,
        clients=clients(),
        pricing=prices,
        since=time(),
    )


def clients():
    installed = []
    for sdk in (
        "openai",
        "anthropic",
        "litellm",
        "boto3",
        "ollama",
        "langchain_core",
        "llama_index",
        "google-genai",
    ):
        if sdk == "google-genai":
            if find_spec("google") is None:
                continue
            try:
                release = version(sdk)
            except PackageNotFoundError:
                continue
        else:
            release = _package(sdk)
        if release:
            installed.append(f"{sdk} {release}")
    return installed
