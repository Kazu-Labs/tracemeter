"""Local SQLite storage for spans -- the "no collector required" layer.

Traces are written to a local SQLite file by default. No OTel Collector,
no exporter config, no external service is needed to get a working
pipeline: `import tracemeter` -> spans land in `~/.tracemeter/traces.db`.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from pathlib import Path
from typing import Any, Optional

from tracemeter.semconv import MODEL_OPERATIONS

_SCHEMA = """
CREATE TABLE IF NOT EXISTS spans (
    span_id TEXT PRIMARY KEY,
    trace_id TEXT NOT NULL,
    parent_span_id TEXT,
    name TEXT NOT NULL,
    start_time REAL NOT NULL,
    end_time REAL,
    status TEXT NOT NULL DEFAULT 'ok',
    error_message TEXT,
    attributes TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS tracemeter_baselines (
    task TEXT PRIMARY KEY, trace_id TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_spans_trace_id ON spans(trace_id);
CREATE INDEX IF NOT EXISTS idx_spans_parent ON spans(parent_span_id);
CREATE INDEX IF NOT EXISTS idx_spans_start_time ON spans(start_time);
CREATE INDEX IF NOT EXISTS idx_spans_name ON spans(name);
"""


# A timing span carries no evidence of model spend. Preserve an explicit
# zero (e.g. a cache hit) and apply the same rules to imported spans.
_MODEL = """COALESCE(NULLIF(json_extract(attributes, '$."gen_ai.request.model"'), ''),
                     NULLIF(json_extract(attributes, '$."gen_ai.response.model"'), ''))"""
_CALL = f"""({_MODEL} IS NOT NULL OR
    json_extract(attributes, '$."gen_ai.usage.input_tokens"') IS NOT NULL OR
    json_extract(attributes, '$."gen_ai.usage.output_tokens"') IS NOT NULL OR
    COALESCE(json_extract(attributes, '$."gen_ai.operation.name"'), '') IN {MODEL_OPERATIONS})"""
_RAW_COST = """json_extract(attributes, '$."tracemeter.cost.usd"')"""
_UNKNOWN_FLAG = """COALESCE(json_extract(attributes, '$."tracemeter.cost.unknown"'), 0)"""
_COST = f"""CASE WHEN {_UNKNOWN_FLAG} = 0 AND
    json_type(attributes, '$."tracemeter.cost.usd"') IN ('integer','real') AND
    {_RAW_COST} BETWEEN 0 AND 1.7976931348623157e308 THEN {_RAW_COST} END"""
_UNKNOWN = f"""({_UNKNOWN_FLAG} OR ({_COST} IS NULL AND ({_CALL} OR {_RAW_COST} IS NOT NULL)))"""


def default_db_path() -> Path:
    env_path = os.environ.get("TRACEMETER_DB_PATH")
    if env_path:
        return Path(env_path)
    home = Path.home() / ".tracemeter"
    return home / "traces.db"


class SqliteStore:
    """Thread-safe wrapper around a single SQLite file."""

    _instances: dict[str, "SqliteStore"] = {}
    _instances_lock = threading.Lock()

    def __init__(self, db_path: Path, *, read_only: bool = False):
        self.db_path = db_path
        self._lock = threading.Lock()
        if read_only:
            uri = db_path.resolve().as_uri() + "?mode=ro"
            self._conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            return
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    @classmethod
    def default(cls) -> "SqliteStore":
        path = default_db_path()
        key = str(path)
        with cls._instances_lock:
            if key not in cls._instances:
                cls._instances[key] = cls(path)
            return cls._instances[key]

    def revision(self) -> tuple[int, int]:
        """SQLite data_version tracks other connections. Count our own writes too."""
        with self._lock:
            return self._conn.execute("PRAGMA data_version").fetchone()[0], self._conn.total_changes

    def write_span(self, span: Any) -> None:
        self.write_spans([span])

    def write_spans(self, spans) -> None:
        """Commit an entire collector batch or roll it back together."""
        with self._lock, self._conn:
            self._conn.executemany(
                """INSERT OR REPLACE INTO spans
                (span_id, trace_id, parent_span_id, name, start_time,
                 end_time, status, error_message, attributes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    (
                        s.span_id,
                        s.trace_id,
                        s.parent_span_id,
                        s.name,
                        s.start_time,
                        s.end_time,
                        s.status,
                        s.error_message,
                        json.dumps(s.attributes, default=str),
                    )
                    for s in spans
                ),
            )

    def _row_to_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["attributes"] = json.loads(d["attributes"] or "{}")
        return d

    def get_span(self, span_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM spans WHERE span_id = ?", (span_id,)).fetchone()
        return self._row_to_dict(row) if row else None

    def get_trace_spans(self, trace_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM spans WHERE trace_id = ? ORDER BY start_time ASC",
                (trace_id,),
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def capture_since(self, since: float) -> dict[str, Any]:
        """Prefer a new model call over unrelated timing-only runs.

        Restrict by indexed span time before reading usage. Exclude traces already
        in progress when setup began, even if a child arrived afterwards.
        """
        rows = self._read(
            f"""SELECT trace_id AS id, SUM({_CALL}) AS calls,
                   SUM({_CALL} AND {_COST} IS NOT NULL) AS priced,
                   COALESCE(SUM({_COST}), 0) AS cost
                FROM spans AS recent
                WHERE start_time >= ? AND NOT EXISTS (
                    SELECT 1 FROM spans AS old
                    WHERE old.trace_id = recent.trace_id AND old.start_time < ?
                )
                GROUP BY trace_id
                ORDER BY calls > 0 DESC, MIN(start_time) DESC, trace_id LIMIT 1""",
            [since, since],
        )
        return dict(rows[0]) if rows else {}

    def product_history(self, previous: float, start: float) -> dict[str, Any]:
        """Latest activity and the preceding month's whole-trace spend.

        Keep the all-time scan limited to IDs and timestamps. Only decode cost
        attributes for runs that started in the comparison window.
        """
        row = self._read(
            f"""WITH starts AS (
                    SELECT trace_id, MIN(start_time) AS started FROM spans GROUP BY trace_id
                ), prior AS (
                    SELECT trace_id, SUM({_COST}) AS cost, MAX({_UNKNOWN}) AS missing
                    FROM starts JOIN spans USING (trace_id)
                    WHERE started >= ? AND started < ?
                    GROUP BY trace_id
                )
                SELECT (SELECT MAX(started) FROM starts) AS last,
                       ROUND(SUM(cost), 8) AS previous,
                       COALESCE(MAX(missing OR cost IS NULL), 0) AS previous_partial
                FROM prior""",
            [previous, start],
        )[0]
        return dict(row)

    def trace_detail(self, trace_id: str) -> dict[str, Any]:
        """Keep display measurements separate from the original span attributes."""
        rows = self._read(
            f"""SELECT spans.*, {_COST} AS known_cost, {_UNKNOWN} AS unpriced,
                       {_CALL} AS model_call
                FROM spans WHERE trace_id = ? ORDER BY start_time, span_id""",
            [trace_id],
        )
        spans = []
        measurements = []
        for row in rows:
            span = self._row_to_dict(row)
            measurements.append(
                {key: span.pop(key) for key in ("known_cost", "unpriced", "model_call")}
            )
            spans.append(span)
        return {"trace_id": trace_id, "spans": spans, "measurements": measurements}

    @staticmethod
    def _trace_query(
        name_contains: Optional[str] = None,
        model: Optional[str] = None,
        start_after: Optional[float] = None,
        start_before: Optional[float] = None,
        status: Optional[str] = None,
        *,
        totals: bool = True,
        pricing: Optional[str] = None,
        trace_ids: Optional[list[str]] = None,
        error: Optional[str] = None,
        min_ms: Optional[float] = None,
        max_ms: Optional[float] = None,
        min_cost: Optional[float] = None,
        max_cost: Optional[float] = None,
    ) -> tuple[str, list[Any]]:
        """Match entire traces. A window tests the first span's start time.

        Apply filters after grouping so a matching step never removes its
        siblings from the totals, waterfall, or exported data.
        """
        # Export and cost breakdowns only need matching IDs and start times.
        duration_filter = min_ms is not None or max_ms is not None
        cost_filter = min_cost is not None or max_cost is not None
        measures = (
            ""
            if not (totals or duration_filter or cost_filter or pricing)
            else f"""
                   , MAX(end_time) AS ended, COUNT(*) AS span_count,
                   COALESCE(SUM({_COST}), 0) AS cost,
                   COUNT({_COST}) AS priced_steps,
                   SUM({_UNKNOWN}) AS unknown,
                   SUM(COALESCE(json_extract(attributes, '$."gen_ai.usage.input_tokens"'), 0)
                     + COALESCE(json_extract(attributes, '$."gen_ai.usage.output_tokens"'), 0)) AS tokens
        """
        )
        restrict = (
            "WHERE trace_id IN (SELECT value FROM json_each(?))" if trace_ids is not None else ""
        )
        query = f"""
            SELECT trace_id, MIN(start_time) AS started, SUM(status = 'error') AS error_count
                   {measures}
            FROM spans {restrict} GROUP BY trace_id HAVING 1=1
        """
        params: list[Any] = [json.dumps(trace_ids)] if trace_ids is not None else []
        if error:
            query += " AND MAX(instr(lower(error_message), lower(?))) > 0"
            params.append(error)
        if pricing not in (None, "priced", "unpriced", "unmeasured"):
            raise ValueError("Unknown pricing filter")
        if cost_filter or pricing == "priced":
            query += " AND unknown = 0 AND priced_steps > 0"
        if pricing == "unpriced":
            query += " AND unknown > 0"
        elif pricing == "unmeasured":
            query += " AND unknown = 0 AND priced_steps = 0"
        for metric, low, high in (
            ("ROUND((ended - started) * 1000, 3)", min_ms, max_ms),
            ("ROUND(cost, 8)", min_cost, max_cost),
        ):
            if low is not None:
                query += f" AND {metric} >= ?"
                params.append(low)
            if high is not None:
                query += f" AND {metric} <= ?"
                params.append(high)
        if name_contains:
            query += " AND MAX(instr(lower(name), lower(?))) > 0"
            params.append(name_contains)
        if model:
            query += """ AND MAX(COALESCE(
                NULLIF(json_extract(attributes, '$."gen_ai.request.model"'), ''),
                json_extract(attributes, '$."gen_ai.response.model"')) = ?) = 1"""
            params.append(model)
        if start_after is not None:
            query += " AND started >= ?"
            params.append(start_after)
        if start_before is not None:
            query += " AND started <= ?"
            params.append(start_before)
        if status == "error":
            query += " AND error_count > 0"
        elif status == "ok":
            query += " AND error_count = 0"
        return query, params

    def _read(self, sql: str, params: list[Any]) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def list_traces(
        self,
        name_contains: Optional[str] = None,
        model: Optional[str] = None,
        start_after: Optional[float] = None,
        start_before: Optional[float] = None,
        limit: int = 100,
        offset: int = 0,
        status: Optional[str] = None,
        **filters,
    ) -> list[dict[str, Any]]:
        query, params = self._trace_query(
            name_contains, model, start_after, start_before, status, **filters
        )
        rows = self._read(
            f"""
            WITH page AS ({query} ORDER BY started DESC, trace_id LIMIT ? OFFSET ?)
            SELECT trace_id, started AS start_time, ended AS end_time, span_count,
                   error_count, cost AS total_cost_usd, unknown, priced_steps, tokens,
                   (SELECT name FROM spans WHERE trace_id = page.trace_id
                    ORDER BY parent_span_id IS NULL DESC, start_time, span_id LIMIT 1) AS name
            FROM page ORDER BY started DESC, trace_id
        """,
            [*params, limit, offset],
        )
        traces = [dict(row) for row in rows]
        for trace in traces:
            trace["has_unknown_cost"] = bool(trace.pop("unknown"))
            trace["unmeasured"] = not trace.pop("priced_steps") and not trace["has_unknown_cost"]
            trace["name"] = trace["name"] or "(unnamed trace)"
        return traces

    def previous_success(self, trace_id: str) -> Optional[dict[str, Any]]:
        """Find the latest completed run of the same task before this run began."""
        rows = self._read(
            """
            WITH current AS (
                SELECT name, (SELECT MIN(start_time) FROM spans WHERE trace_id = ?) AS started
                FROM spans WHERE trace_id = ? AND parent_span_id IS NULL
                ORDER BY start_time, span_id LIMIT 1
            )
            SELECT candidate.trace_id
            FROM current JOIN spans AS candidate ON candidate.name = current.name
            WHERE candidate.parent_span_id IS NULL AND candidate.start_time < current.started
              AND NOT EXISTS (
                  SELECT 1 FROM spans AS step
                  WHERE step.trace_id = candidate.trace_id
                    AND (step.status = 'error' OR step.end_time IS NULL
                         OR step.end_time > current.started)
              )
            ORDER BY candidate.start_time DESC, candidate.trace_id LIMIT 1
            """,
            [trace_id, trace_id],
        )
        if not rows:
            return None
        return next(iter(self.list_traces(trace_ids=[rows[0]["trace_id"]])), None)

    def cost_summary(
        self,
        group_by: str = "model",
        start_after: Optional[float] = None,
        start_before: Optional[float] = None,
        name_contains: Optional[str] = None,
        model: Optional[str] = None,
        status: Optional[str] = None,
        **filters,
    ) -> list[dict[str, Any]]:
        groups = {
            "model": _MODEL,
            "day": "date(started, 'unixepoch')",
            "name": "name",
        }
        key = groups[group_by]
        query, params = self._trace_query(
            name_contains, model, start_after, start_before, status, totals=False, **filters
        )
        rows = self._read(
            f"""
            WITH matched AS ({query})
            SELECT {key} AS key, COUNT(*) AS call_count,
                   COALESCE(SUM({_COST}), 0) AS cost_usd,
                   COUNT({_COST}) AS priced_steps,
                   SUM({_UNKNOWN}) AS unknown_cost_count,
                   SUM(COALESCE(json_extract(attributes, '$."tracemeter.latency_ms"'),
                                (end_time - start_time) * 1000, 0)) AS total_latency_ms
            FROM spans JOIN matched USING (trace_id)
            GROUP BY key HAVING key IS NOT NULL ORDER BY cost_usd DESC, key
        """,
            params,
        )
        return [
            dict(row, avg_latency_ms=row["total_latency_ms"] / row["call_count"]) for row in rows
        ]

    def stats(
        self,
        name_contains: Optional[str] = None,
        model: Optional[str] = None,
        start_after: Optional[float] = None,
        start_before: Optional[float] = None,
        status: Optional[str] = None,
        **filters,
    ) -> dict[str, Any]:
        """All matching traces and daily trend data, independent of pagination."""
        query, params = self._trace_query(
            name_contains, model, start_after, start_before, status, **filters
        )
        rows = self._read(
            f"""
            WITH matched AS ({query})
            SELECT date(started, 'unixepoch') AS day, COUNT(*) AS trace_count,
                   SUM(span_count) AS span_count, SUM(cost) AS total_cost_usd,
                   SUM(unknown) AS unknown_cost_span_count, SUM(tokens) AS tokens,
                   SUM(priced_steps) AS priced_steps, SUM(priced_steps = 0 AND unknown = 0) AS unmeasured_runs,
                   SUM(error_count > 0) AS error_trace_count,
                   AVG(ended - started) * 1000 AS avg_trace_latency_ms,
                   COUNT(ended) AS completed
            FROM matched GROUP BY day ORDER BY day
        """,
            params,
        )
        daily = [dict(row) for row in rows]
        completed = sum(row["completed"] for row in rows)
        for day in daily:
            del day["completed"]
        # Weight by completed traces, not by number of active days.
        duration = sum((r["avg_trace_latency_ms"] or 0) * r["completed"] for r in rows)
        totals = {
            key: sum(r[key] for r in rows)
            for key in (
                "trace_count",
                "span_count",
                "unknown_cost_span_count",
                "unmeasured_runs",
                "priced_steps",
                "tokens",
                "error_trace_count",
            )
        }
        return {
            **totals,
            "total_cost_usd": round(sum(r["total_cost_usd"] for r in rows), 8),
            "avg_trace_latency_ms": duration / completed if completed else None,
            "daily": daily,
        }

    def analysis_rows(self, **filters) -> list[sqlite3.Row]:
        """Fetch only the measurements needed for group and model analysis.

        Root first, with the same tie-breaker as list_traces. No prompts or
        arbitrary span attributes need to be loaded into the dashboard.
        """
        query, params = self._trace_query(**filters, totals=False)
        return self._read(
            f"""
            WITH matched AS ({query})
            SELECT trace_id, started, error_count, name, end_time,
                   {_MODEL} AS model,
                   json_extract(attributes, '$."gen_ai.operation.name"') AS operation,
                   json_extract(attributes, '$."gen_ai.usage.input_tokens"') AS inputs,
                   json_extract(attributes, '$."gen_ai.usage.output_tokens"') AS outputs,
                   {_COST} AS cost, {_UNKNOWN} AS unknown, {_CALL} AS model_call
            FROM spans JOIN matched USING (trace_id)
            ORDER BY started, trace_id, parent_span_id IS NULL DESC, start_time, span_id
            """,
            params,
        )

    def export_spans(
        self,
        start_after: Optional[float] = None,
        start_before: Optional[float] = None,
        name_contains: Optional[str] = None,
        model: Optional[str] = None,
        status: Optional[str] = None,
        **filters,
    ) -> list[dict[str, Any]]:
        query, params = self._trace_query(
            name_contains, model, start_after, start_before, status, totals=False, **filters
        )
        rows = self._read(
            f"""
            WITH matched AS ({query})
            SELECT spans.* FROM spans JOIN matched USING (trace_id) ORDER BY start_time
        """,
            params,
        )
        return [self._row_to_dict(r) for r in rows]

    def baseline(self, task: str):
        rows = self._read("SELECT trace_id FROM tracemeter_baselines WHERE task = ?", [task])
        return next(iter(self.list_traces(trace_ids=[rows[0][0]])), None) if rows else None

    def manage(self, action, trace_id, revision):
        """Only apply a reviewed change to the same snapshot of this database."""
        with self._lock, self._conn:
            conn = self._conn
            conn.execute("BEGIN IMMEDIATE")
            if revision != [conn.execute("PRAGMA data_version").fetchone()[0], conn.total_changes]:
                raise ValueError("Runs changed. Refresh and try again.")
            if action == "clear":
                conn.execute("DELETE FROM tracemeter_baselines")
                return conn.execute("DELETE FROM spans").rowcount
            row = conn.execute(
                """SELECT name FROM spans WHERE trace_id = ?
                   ORDER BY parent_span_id IS NULL DESC, start_time, span_id LIMIT 1""",
                [trace_id],
            ).fetchone()
            if not row:
                raise ValueError("Run no longer available.")
            if action == "pin":
                conn.execute(
                    "INSERT OR REPLACE INTO tracemeter_baselines VALUES (?, ?)", (row[0], trace_id)
                )
            elif action in ("unpin", "delete"):
                conn.execute("DELETE FROM tracemeter_baselines WHERE trace_id = ?", [trace_id])
                if action == "delete":
                    return conn.execute("DELETE FROM spans WHERE trace_id = ?", [trace_id]).rowcount
            else:
                raise ValueError("Unknown action.")
            return 0

    def close(self) -> None:
        with self._lock:
            self._conn.close()
