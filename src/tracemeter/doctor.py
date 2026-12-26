"""Offline diagnostics for the interpreter that runs the CLI."""

import json
import math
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
    if not rates or not all(
        type(rate[k]) in (int, float) and math.isfinite(rate[k]) and rate[k] >= 0
        for rate in rates
        for k in ("input", "output")
    ):
        raise ValueError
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
    clients = []
    for sdk in ("openai", "anthropic", "litellm"):
        installed = _package(sdk)
        if installed:
            clients.append(f"{sdk} {installed}")
    if clients:
        add("SDKs", ", ".join(clients))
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
