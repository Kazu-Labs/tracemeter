"""Named local databases. A project never changes the default trace file."""

from __future__ import annotations

import argparse
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from tracemeter.storage.sqlite_store import SqliteStore, default_db_path


def project_name(text: str) -> str:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", text) or re.fullmatch(
        r"con|prn|aux|nul|com[1-9]|lpt[1-9]", text
    ):
        raise argparse.ArgumentTypeError(
            "Choose a project name like support-bot (1–48 lowercase letters, digits, "
            "hyphens or underscores, starting with a letter or digit)."
        )
    return text


def directory() -> Path:
    return Path.home() / ".tracemeter" / "projects"


def project_path(name: str) -> Path:
    return directory() / (project_name(name) + ".db")


def database(args) -> Path:
    if args.project:
        return project_path(args.project)
    return args.db or default_db_path()


def add_database(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--db", type=Path, help="Path to a SQLite trace database")
    group.add_argument("--project", type=project_name, help="Named local project, e.g. support-bot")


def project_files():
    for path in sorted(directory().glob("*.db")):
        if not path.is_file() or path.is_symlink():
            continue
        try:
            project_name(path.stem)
        except argparse.ArgumentTypeError:
            continue
        yield path


def list_projects(args):
    rows = []
    for path in project_files():
        try:
            with closing(SqliteStore(path, read_only=True)) as store:
                stats = store.stats()
            spend = f"${stats['total_cost_usd']:.6f}"
            if not stats["priced_steps"]:
                spend = "—"
            if stats["unmeasured_runs"]:
                spend += f" ({stats['unmeasured_runs']} without cost data)"
            if stats["unknown_cost_span_count"]:
                spend += " + unpriced"
            rows.append((path.stem, stats["trace_count"], stats["error_trace_count"], spend))
        except sqlite3.Error:
            rows.append((path.stem, "-", "-", "unavailable"))
    if not rows:
        print("Start a project with tracemeter run --project support-bot --name task app.py")
        return 0
    width = max(10, max(len(row[0]) for row in rows))
    for name, runs, errors, cost in [("Project", "Runs", "Failed", "Known spend"), *rows]:
        print(f"{name:<{width}}  {runs:>6}  {errors:>6}  {cost}")
    print(f"\nOpen a project with tracemeter serve --project {rows[0][0]}")
    return 0
