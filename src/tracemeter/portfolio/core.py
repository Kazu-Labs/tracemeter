"""Workspace catalog and monthly summaries. Trace databases remain independently usable."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path

from tracemeter.insights import analyze
from tracemeter.projects import directory, project_name
from tracemeter.storage.sqlite_store import SqliteStore
from .imports import parse

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
 id INTEGER PRIMARY KEY CHECK (id=1), name TEXT NOT NULL, schedule TEXT NOT NULL,
 retention INTEGER NOT NULL, next_report INTEGER NOT NULL);
INSERT OR IGNORE INTO settings VALUES(1,'My workspace','off',0,0);
CREATE TABLE IF NOT EXISTS products (
 key TEXT PRIMARY KEY, name TEXT NOT NULL, environment TEXT NOT NULL,
 budget REAL, basis TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS volumes (
 key TEXT, month TEXT, customers INTEGER, conversations INTEGER, documents INTEGER, revenue REAL,
 PRIMARY KEY(key,month));
CREATE TABLE IF NOT EXISTS charges (
 key TEXT, source TEXT, kind TEXT, day TEXT, amount REAL NOT NULL,
 PRIMARY KEY(key,source,kind,day));
CREATE TABLE IF NOT EXISTS tracking (
 key TEXT PRIMARY KEY, started REAL, baseline REAL, runs INTEGER, suggestion TEXT);
CREATE TABLE IF NOT EXISTS reports (id INTEGER PRIMARY KEY, created INTEGER, summary TEXT);
"""
ENVIRONMENTS = ("production", "staging", "development")
UTC = timezone.utc


def month_window(month):
    try:
        start = datetime.strptime(month, "%Y-%m").replace(tzinfo=UTC)
        if start.strftime("%Y-%m") != month or not 1970 <= start.year <= 9998:
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("Choose a calendar month.") from None
    end = (start + timedelta(days=32)).replace(day=1)
    return start, end


def label(value):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 64
        or not value.isprintable()
    ):
        raise ValueError("Use 1–64 printable characters for the name.")
    return value.strip()


def number(value, integer=False):
    if value is None:
        return None
    if (
        type(value) not in (int, float)
        or not 1e-6 <= value <= 10**12
        or (integer and int(value) != value)
    ):
        raise ValueError("Use positive counts and dollar amounts or leave the field empty.")
    return value


def key_name(name):
    try:
        return project_name(name)
    except (argparse.ArgumentTypeError, TypeError):
        raise ValueError("Use a product key like support-bot, up to 48 characters.") from None


def defaults(key):
    return dict(key=key, name=key, environment="development", budget=None, basis="traces")


class Portfolio:
    def __init__(self, root: Path | None = None):
        self.team = root is not None
        self.folder = root if self.team else directory().parent
        self.projects = self.folder / "projects"
        self.catalog = self.folder / "workspace.db"

    @contextmanager
    def db(self, write=False):
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.catalog.is_symlink():
            raise ValueError("Invalid catalog path.")
        with closing(sqlite3.connect(self.catalog, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='settings'").fetchone():
                db.executescript(SCHEMA)
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db

    def path(self, key, *, exists=True):
        path = self.projects / (key_name(key) + ".db")
        if self.projects.is_symlink() or path.is_symlink() or (exists and not path.is_file()):
            raise ValueError("Product unavailable.")
        return path

    def keys(self):
        found = []
        for path in sorted(self.projects.glob("*.db")):
            try:
                if self.path(path.stem) == path:
                    found.append(path.stem)
            except ValueError:
                continue
        return found

    def product(self, key, name, environment, budget=None, basis="traces", *, create=False):
        name = label(name)
        if environment not in ENVIRONMENTS or basis not in ("traces", "bill"):
            raise ValueError("Select an environment and a cost source.")
        budget = number(budget)
        path = self.path(key, exists=not create)
        with self.db(True) as db:
            if create:
                if (
                    path.exists()
                    or db.execute("SELECT 1 FROM products WHERE key=?", (key,)).fetchone()
                ):
                    raise ValueError("That product key is already in use.")
                SqliteStore(path).close()
            db.execute(
                "INSERT OR REPLACE INTO products VALUES(?,?,?,?,?)",
                (key, name, environment, budget, basis),
            )

    def volumes(self, key, month, customers=None, conversations=None, documents=None, revenue=None):
        self.path(key)
        month_window(month)
        with self.db(True) as db:
            db.execute(
                "INSERT OR REPLACE INTO volumes VALUES(?,?,?,?,?,?)",
                (
                    key,
                    month,
                    number(customers, True),
                    number(conversations, True),
                    number(documents, True),
                    number(revenue),
                ),
            )

    def invoice(self, key, source, text, confirm=None, *, use_bill=False):
        self.path(key)
        preview = parse(text, source, key)
        days = preview.pop("days")
        kind = preview["kind"]
        with self.db(write=confirm is not None) as db:
            before = dict(
                db.execute(
                    "SELECT day,amount FROM charges WHERE key=? AND source=? AND kind=? AND day BETWEEN ? AND ?",
                    (key, source, kind, min(days), max(days)),
                )
            )
            replaced = {day: before[day] for day in days if day in before}
            digest = hashlib.sha256(
                json.dumps([key, source, kind, days, replaced], sort_keys=True).encode()
            ).hexdigest()
            if confirm is not None:
                if confirm != digest:
                    raise ValueError(
                        "The file or stored charges changed. Preview the import again."
                    )
                if use_bill:
                    if kind != "bill":
                        raise ValueError(
                            "Only actual bills can be used for budgets and unit costs."
                        )
                    # Preserve settings, including the budget, if another owner edited them.
                    db.execute(
                        """INSERT INTO products VALUES(?, ?, 'development', NULL, 'bill')
                        ON CONFLICT(key) DO UPDATE SET basis='bill'""",
                        (key, key),
                    )
                db.executemany(
                    "INSERT OR REPLACE INTO charges VALUES(?,?,?,?,?)",
                    [(key, source, kind, day, value) for day, value in days.items()],
                )
        return dict(
            **preview,
            first=min(days),
            last=max(days),
            days=len(days),
            amount=sum(days.values()),
            replaced=len(replaced),
            previous=sum(replaced.values()),
            confirm=digest,
        )

    def track(self, key, month, model=None):
        path = self.path(key)
        if model is None:
            with self.db(True) as db:
                db.execute("DELETE FROM tracking WHERE key=?", (key,))
            return
        start, end = month_window(month)
        now = time.time()
        with closing(SqliteStore(path, read_only=True)) as store:
            analysis = analyze(
                store, start_after=start.timestamp(), start_before=min(now, end.timestamp() - 1e-6)
            )
        suggestion = next(
            (
                s
                for s in analysis["recommendations"]
                if s["kind"] == "switch" and s["model"] == model
            ),
            None,
        )
        t = analysis["totals"]
        if not suggestion or t["priced"] != t["runs"] or t["completed"] != t["runs"]:
            raise ValueError(
                "Tracking needs completed, fully priced runs and a current recommendation."
            )
        with self.db(True) as db:
            if db.execute("SELECT 1 FROM tracking WHERE key=?", (key,)).fetchone():
                raise ValueError("Stop the existing comparison before starting another.")
            db.execute(
                "INSERT INTO tracking VALUES(?,?,?,?,?)",
                (key, now, t["avg_cost"], t["runs"], json.dumps(suggestion)),
            )

    def summary(self, month, environment="all"):
        start, end = month_window(month)
        previous = (start - timedelta(days=1)).replace(day=1)
        if environment not in (*ENVIRONMENTS, "all"):
            raise ValueError("Unknown environment.")
        with self.db() as db:
            settings = dict(db.execute("SELECT * FROM settings").fetchone())
            products = {r["key"]: dict(r) for r in db.execute("SELECT * FROM products")}
            volumes = {
                r["key"]: dict(r)
                for r in db.execute("SELECT * FROM volumes WHERE month=?", (month,))
            }
            charges = {}
            for r in db.execute(
                """SELECT key,source,kind,COUNT(*) days,SUM(amount) amount,
                MIN(day) first,MAX(day) last FROM charges WHERE day>=? AND day<?
                GROUP BY key,kind,source""",
                (start.date().isoformat(), end.date().isoformat()),
            ):
                charges.setdefault(r["key"], []).append(dict(r))
            tracking = {r["key"]: dict(r) for r in db.execute("SELECT * FROM tracking")}
        rows = []
        for key in sorted(set(self.keys()) | set(products)):
            row = products.get(key, defaults(key))
            if environment != "all" and row["environment"] != environment:
                continue
            try:
                with closing(SqliteStore(self.path(key), read_only=True)) as store:
                    data = analyze(
                        store, start_after=start.timestamp(), start_before=end.timestamp() - 1e-6
                    )
                    row.update(store.product_history(previous.timestamp(), start.timestamp()))
                    if key in tracking:
                        item = tracking[key]
                        item["suggestion"] = json.loads(item["suggestion"])
                        after = analyze(
                            store,
                            include_rates=False,
                            start_after=item["started"],
                            start_before=time.time(),
                        )["totals"]
                        item.update(
                            after=after.get("avg_cost"),
                            count=after.get("priced", 0),
                            change=None,
                            total=after.get("runs", 0),
                        )
                        if after and after["priced"] == after["runs"] == after["completed"]:
                            item["change"] = (item["baseline"] - item["after"]) * item["count"]
                        row["tracking"] = item
                aggregate(row, data, volumes.get(key, {}), charges.get(key, []))
            except (sqlite3.Error, OSError, ValueError, TypeError, OverflowError):
                row["unavailable"] = True
            rows.append(row)
        available = [p for p in rows if not p.get("unavailable")]
        totals = {
            field: sum(r[field] or 0 for r in available)
            for field in (
                "runs",
                "calls",
                "errors",
                "priced_calls",
                "savings",
                "unknown",
                "unmeasured",
            )
        }
        for field in ("cost", "bill", "usage"):
            values = [r[field] for r in available if r[field] is not None]
            totals[field] = sum(values) if values else None
        rows.sort(key=lambda r: (r.get("cost") is None, -(r.get("cost") or 0), r["name"]))
        return dict(
            settings=settings,
            month=month,
            environment=environment,
            products=rows,
            totals=totals,
            unavailable=len(rows) - len(available),
        )


def aggregate(row, data, volumes, charges):
    t = data["totals"]
    for field in ("runs", "calls", "errors", "priced_calls", "unmeasured"):
        row[field] = t.get(field, 0)
    row.update(
        unknown=data["unknown"],
        cost=t["cost_usd"] if t.get("measured") else None,
        savings=data["potential_savings"],
        volumes=volumes,
        charges=charges,
        opportunities=[s for s in data["recommendations"] if s["kind"] == "switch"],
    )
    for kind in ("bill", "usage"):
        values = [r["amount"] for r in charges if r["kind"] == kind]
        row[kind] = sum(values) if values else None
    row["gap"] = None if row["bill"] is None or row["cost"] is None else row["bill"] - row["cost"]
    spend = row["bill"] if row["basis"] == "bill" else row["cost"]
    row["budget_pct"] = (
        round(100 * spend / row["budget"], 8) if row["budget"] and spend is not None else None
    )
    complete = row["basis"] == "bill" or (not row["unknown"] and not row["unmeasured"])

    def unit(n):
        return spend / n if n and spend is not None and complete else None

    row["units"] = {k: unit(volumes.get(k)) for k in ("customers", "conversations", "documents")}
    row["units"]["revenue_pct"] = unit(volumes["revenue"] / 100) if volumes.get("revenue") else None
    row["units"]["successful_task"] = (
        unit(row["runs"] - row["errors"]) if row["runs"] == t.get("completed") else None
    )
