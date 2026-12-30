"""Local and team snapshots. No report delivery or destructive defaults."""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from html import escape

from .core import label

LOG = logging.getLogger(__name__)
UTC = timezone.utc


def next_due(now, schedule):
    if schedule == "off":
        return 0
    today = datetime.fromtimestamp(now, UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    delta = 1 if schedule == "daily" else 7 - today.weekday()
    return int((today + timedelta(days=delta)).timestamp())


def configure(space, name, schedule, retention=0, confirm=None):
    if schedule not in ("daily", "weekly", "off"):
        raise ValueError("Choose daily, weekly or off.")
    if type(retention) is not int or retention not in (0, 30, 90, 180, 365):
        raise ValueError("Invalid retention period.")
    if retention and not space.team:
        raise ValueError("Automatic deletion is only available on a team server.")
    with space.db(True) as db:
        current = db.execute("SELECT * FROM settings").fetchone()
        if retention and retention != current["retention"] and confirm != "DELETE":
            raise ValueError("Type DELETE to confirm automatic data removal.")
        due = (
            current["next_report"]
            if schedule == current["schedule"]
            else next_due(time.time(), schedule)
        )
        db.execute(
            "UPDATE settings SET name=?,schedule=?,retention=?,next_report=?",
            (label(name), schedule, retention, due),
        )


def snapshot(summary):
    columns = (
        "name",
        "environment",
        "runs",
        "calls",
        "errors",
        "cost",
        "bill",
        "usage",
        "unknown",
        "unmeasured",
        "savings",
        "budget_pct",
        "unavailable",
    )
    return {
        **{k: summary[k] for k in ("month", "environment", "totals", "unavailable")},
        "name": summary["settings"]["name"],
        "products": [{k: r.get(k) for k in columns} for r in summary["products"]],
    }


def html_report(report):
    def money(x):
        return "—" if x is None else f"${x:,.6f}".rstrip("0").rstrip(".")

    def line(p):
        name = escape(p["name"]) + " · " + escape(p["environment"])
        if p["unavailable"]:
            return f"<tr><th>{name}</th><td colspan=7>Unavailable</td></tr>"
        pct = p["budget_pct"]
        usage = f"{pct:.0f}%" if pct is not None else "—"
        return (
            f"<tr><th>{name}</th><td>{p['runs']}</td><td>{p['errors']}</td>"
            f"<td>{money(p['cost'])}</td><td>{money(p['bill'])}</td><td>{money(p['usage'])}</td>"
            f"<td>{money(p['savings'])}</td><td>{usage}</td></tr>"
        )

    t = report["totals"]
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>TraceMeter · {report["month"]}</title>
    <style>body{{font:16px/1.6 system-ui;margin:5%;color:#272723}}th,td{{padding:12px;border-bottom:1px solid #ddd;text-align:right}}
    th:first-child{{text-align:left}}table{{width:100%;border-collapse:collapse}}div{{overflow:auto}}p{{color:#555}}</style>
    <h1>{escape(report["name"])} · {report["month"]} UTC</h1>
    <p>{escape(report["environment"])} · {t["calls"]} calls · {money(t["cost"])} traced · {money(t["bill"])} billed</p>
    <div><table><tr><th>Product</th><th>Runs</th><th>Failed</th><th>Traced</th><th>Billed</th>
    <th>Usage estimate</th><th>Possible savings</th><th>Budget used</th></tr>
    {"".join(line(p) for p in report["products"])}</table></div>
    <p>USD through the time of export. The three cost sources are separate and may overlap.
    Potential savings assume the same tokens at standard rates.
    {t["unknown"]} unpriced steps · {t["unmeasured"]} unmeasured runs · {report["unavailable"]} unavailable products.</p></html>"""


def prune(space, days, now):
    if not space.team or days <= 0:
        raise ValueError("Retention requires an explicit team policy.")
    cutoff = now - days * 86400
    day = datetime.fromtimestamp(cutoff, UTC).date().isoformat()
    for key in space.keys():
        with closing(sqlite3.connect(space.path(key))) as conn, conn:
            conn.execute(
                """DELETE FROM spans WHERE trace_id IN
              (SELECT trace_id FROM spans GROUP BY trace_id HAVING MAX(COALESCE(end_time,start_time)) < ?)""",
                (cutoff,),
            )
            conn.execute(
                "DELETE FROM tracemeter_baselines WHERE trace_id NOT IN (SELECT trace_id FROM spans)"
            )
    with space.db(True) as db:
        db.execute("DELETE FROM charges WHERE day<?", (day,))
        db.execute("DELETE FROM volumes WHERE month<?", (day[:7],))
        db.execute("DELETE FROM reports WHERE created<?", (cutoff,))
        db.execute("DELETE FROM tracking WHERE started<?", (cutoff,))


def maintain(space, now, *, cleanup=False):
    if not space.catalog.exists():
        return
    with space.db() as db:
        state = db.execute("SELECT * FROM settings").fetchone()
    due = state["next_report"]
    if due and due <= now:
        month = datetime.fromtimestamp(due - 1, UTC).strftime("%Y-%m")
        content = json.dumps(snapshot(space.summary(month)), allow_nan=False)
        with space.db(True) as db:
            if db.execute(
                "UPDATE settings SET next_report=? WHERE next_report=?",
                (next_due(now, state["schedule"]), due),
            ).rowcount:
                db.execute("INSERT INTO reports(created,summary) VALUES(?,?)", (int(now), content))
                db.execute(
                    "DELETE FROM reports WHERE id NOT IN (SELECT id FROM reports ORDER BY id DESC LIMIT 52)"
                )
    if cleanup and space.team and state["retention"]:
        with space.db() as db:
            if db.execute("SELECT retention FROM settings").fetchone()[0] == state["retention"]:
                prune(space, state["retention"], now)


@contextmanager
def worker(space):
    stop = threading.Event()

    def run():
        last = None
        while not stop.is_set():
            now = time.time()
            try:
                maintain(space, now, cleanup=last != int(now // 86400))
                last = int(now // 86400)
            except (OSError, sqlite3.Error, ValueError):
                LOG.exception("Workspace maintenance failed")
            stop.wait(60)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=5)
