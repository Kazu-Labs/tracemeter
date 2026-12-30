"""Local dashboard server -- the part OTel doesn't ship.

Serves a REST API over the local SQLite store plus a static single-page
dashboard (timeline/waterfall view, cost & latency breakdowns, run
comparison, filtering, CSV/JSON export). No account, no external
service: `tracemeter serve` and it's on localhost.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import secrets
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from typing import Optional

from tracemeter import __version__
from tracemeter.installation import DASHBOARD_INSTALL, app_install

try:
    from fastapi import Depends, FastAPI, HTTPException, Query, Request
    from fastapi.staticfiles import StaticFiles
    from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        f"Reinstall TraceMeter to restore the dashboard. Run {DASHBOARD_INSTALL}"
    ) from exc

from tracemeter.compare import compare_traces
from tracemeter.demo import priced_example
from tracemeter.insights import analyze
from tracemeter.projects import project_name
from tracemeter.report import render_report
from tracemeter.review import review
from tracemeter.server.otlp import (
    MalformedOtlpPayload,
    parse_export_request_json,
    parse_export_request_protobuf,
)
from tracemeter.storage.sqlite_store import SqliteStore, default_db_path

_STATIC_DIR = Path(__file__).parent / "static"


def create_app(
    store: Optional[SqliteStore] = None,
    *,
    demo: bool = False,
    project: Optional[str] = None,
    managed: bool = False,
    custom_db: Optional[bool] = None,
) -> "FastAPI":
    if project is not None:
        project_name(project)
    app = FastAPI(title="TraceMeter", docs_url="/api/docs")
    app.state.workspace = False
    app.state.project = project
    app.state.store = store or SqliteStore.default()

    app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")

    source, install = app_install()
    # Resolve before a launched script can change the working directory or environment.
    path = app.state.store.db_path.resolve()
    if custom_db is None:
        custom_db = not demo and not project and path != default_db_path().resolve()
    key = "demo" if demo else hashlib.sha256(str(path).encode()).hexdigest()[:24]

    @app.get("/", response_class=HTMLResponse)
    def index():
        html = (_STATIC_DIR / "index.html").read_text(encoding="utf-8")
        html = html.replace("BUDGET_SCOPE", key).replace("CUSTOM_DB", str(custom_db).lower())
        html = html.replace("WORKSPACE_MODE", str(app.state.workspace).lower())
        html = html.replace("DASHBOARD_INSTANCE", instance)
        html = html.replace("MANAGED_MODE", str(managed).lower())
        html = html.replace("INSTALL_SOURCE", source).replace("INSTALL_COMMAND", escape(install))
        html = html.replace("APP_VERSION", escape(__version__))
        html = html.replace("TEAM_MODE", str(getattr(app.state, "team", False)).lower())
        html = html.replace("PROJECT_NAME", project or "")
        return html.replace("Local DB", "Demo data" if demo else project or "Local DB")

    instance = secrets.token_hex(8)
    app.state.running = None

    @app.get("/api/changes")
    def changes():
        return {
            "instance": instance,
            "revision": app.state.store.revision(),
            "running": app.state.running,
        }

    def trace_filters(
        name: Optional[str] = None,
        model: Optional[str] = None,
        start_after: Optional[float] = None,
        start_before: Optional[float] = None,
        status: Optional[str] = Query(default=None, pattern="^(ok|error)$"),
        pricing: Optional[str] = Query(default=None, pattern="^(priced|unpriced|unmeasured)$"),
        error: Optional[str] = Query(default=None, max_length=512),
        ids: Optional[str] = Query(default=None, max_length=8192),
        min_ms: Optional[float] = Query(default=None, ge=0, allow_inf_nan=False),
        max_ms: Optional[float] = Query(default=None, ge=0, allow_inf_nan=False),
        min_cost: Optional[float] = Query(default=None, ge=0, allow_inf_nan=False),
        max_cost: Optional[float] = Query(default=None, ge=0, allow_inf_nan=False),
    ):
        for low, high in ((min_ms, max_ms), (min_cost, max_cost)):
            if low is not None and high is not None and low > high:
                raise HTTPException(422, "Minimum must not exceed maximum")
        trace_ids = None
        if ids is not None:
            try:
                trace_ids = json.loads(ids)
            except (ValueError, RecursionError):
                raise HTTPException(422, "Invalid trace IDs") from None
            if not isinstance(trace_ids, list) or not all(isinstance(i, str) for i in trace_ids):
                raise HTTPException(422, "Expected a list of trace IDs")
        return dict(
            trace_ids=trace_ids,
            pricing=pricing,
            error=error,
            min_ms=min_ms,
            max_ms=max_ms,
            min_cost=min_cost,
            max_cost=max_cost,
            name_contains=name,
            model=model,
            start_after=start_after,
            start_before=start_before,
            status=status,
        )

    @app.get("/api/traces")
    def list_traces(
        limit: int = Query(default=100, ge=1, le=1000),
        offset: int = Query(default=0, ge=0),
        filters: dict = Depends(trace_filters),
    ):
        return app.state.store.list_traces(limit=limit, offset=offset, **filters)

    def details(trace_id):
        running = app.state.running
        store = app.state.store
        stamp = store.revision()
        detail = review(
            app.state.store,
            trace_id,
            active=bool(running and running["id"] == trace_id),
            managed=managed,
        )
        if managed and detail.get("review"):
            detail["management"] = dict(instance=instance, revision=stamp)
        return detail

    if managed:
        from tracemeter.doctor import setup_status, offline_test

        from tracemeter.server.node_sdk import node_package

        app.get("/api/setup")(setup_status)

        @app.get("/api/setup/tracemeter-node.tgz")
        def download_node_sdk():
            return Response(
                node_package(),
                media_type="application/gzip",
                headers={"Content-Disposition": 'attachment; filename="tracemeter-node.tgz"'},
            )

        @app.get("/api/setup/test")
        def test_capture():
            return {"passed": bool(offline_test())}

        @app.post("/api/manage")
        def manage(request: Request, body: dict):
            if (
                request.url.hostname not in {"localhost", "127.0.0.1", "::1"}
                or request.headers.get("origin") != f"http://{request.headers['host']}"
                or request.headers.get("x-tracemeter") != instance
            ):
                raise HTTPException(403, "Reopen this dashboard on localhost.")
            action, trace_id = body.get("action"), body.get("id")
            if action not in ("pin", "unpin", "delete", "clear") or (
                action != "clear" and not isinstance(trace_id, str)
            ):
                raise HTTPException(400, "Invalid action.")
            if action in ("delete", "clear") and body.get("confirm") != "DELETE":
                raise HTTPException(400, "Deletion requires confirmation.")
            running = app.state.running
            if running and (action == "clear" or running["id"] == trace_id):
                raise HTTPException(409, "Wait for the current run to finish.")
            try:
                count = app.state.store.manage(action, trace_id, body.get("revision"))
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from exc
            return {"removed": count}

    @app.get("/api/traces/{trace_id}")
    def get_trace(trace_id: str):
        detail = details(trace_id)
        if not detail["spans"]:
            return JSONResponse({"error": "trace not found"}, status_code=404)
        return detail

    app.get("/api/example")(priced_example)

    @app.get("/api/watch")
    def watch(trace_id: str):
        # A live trace may be waiting for its first completed span.
        return details(trace_id)

    @app.get("/api/previous-success")
    def previous_success(trace_id: str):
        return app.state.store.previous_success(trace_id)

    @app.get("/api/compare")
    def compare(trace_a: str, trace_b: str):
        result = compare_traces(app.state.store, trace_a, trace_b)
        if not result["a"]["span_count"] or not result["b"]["span_count"]:
            return JSONResponse({"error": "one or both traces not found"}, status_code=404)
        return result

    @app.get("/api/stats")
    def stats(filters: dict = Depends(trace_filters)):
        return app.state.store.stats(**filters)

    @app.get("/api/cost_summary")
    def cost_summary(
        group_by: str = Query(default="model", pattern="^(model|day|name)$"),
        filters: dict = Depends(trace_filters),
    ):
        return app.state.store.cost_summary(group_by=group_by, **filters)

    @app.get("/api/insights")
    def insights(filters: dict = Depends(trace_filters)):
        return analyze(app.state.store, **filters)

    @app.get("/api/budget")
    def budget(period: str = Query(default="monthly", pattern="^(daily|monthly)$")):
        now = datetime.now(timezone.utc)
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        if period == "monthly":
            start = start.replace(day=1)
        stats = app.state.store.stats(start_after=start.timestamp(), start_before=now.timestamp())
        return {
            "spent": stats["total_cost_usd"],
            "unknown": stats["unknown_cost_span_count"],
            "unmeasured": stats["unmeasured_runs"],
            "priced_steps": stats["priced_steps"],
            "since": start.isoformat(),
        }

    @app.get("/api/export")
    def export(
        format: str = Query(default="json", pattern="^(json|csv|html)$"),
        filters: dict = Depends(trace_filters),
    ):
        if format == "html":
            data = analyze(app.state.store, include_rates=False, **filters)
            if not data["totals"]:
                return JSONResponse({"error": "No matching traces"}, status_code=404)
            return HTMLResponse(
                render_report(data),
                headers={"Content-Disposition": 'attachment; filename="tracemeter.html"'},
            )
        spans = app.state.store.export_spans(**filters)
        if format == "json":
            return JSONResponse(spans)

        buf = io.StringIO()
        fieldnames = [
            "span_id",
            "trace_id",
            "parent_span_id",
            "name",
            "start_time",
            "end_time",
            "status",
            "error_message",
            "attributes",
        ]
        writer = csv.DictWriter(buf, fieldnames=fieldnames)
        writer.writeheader()
        for s in spans:
            row = dict(s)
            row["attributes"] = json.dumps(row["attributes"])
            writer.writerow(row)
        return PlainTextResponse(buf.getvalue(), media_type="text/csv")

    @app.post("/v1/traces")
    async def ingest_traces(request: Request):
        """OTLP/HTTP trace ingest. Point any OTel SDK's OTLP exporter at
        OTEL_EXPORTER_OTLP_ENDPOINT=http://<host>:<port> to use TraceMeter
        as a local backend without its own SDK. Both protobuf (the
        default wire format of mainstream exporters) and JSON are
        supported, dispatched on Content-Type."""
        content_type = request.headers.get("content-type", "")
        raw_body = await request.body()
        try:
            if "application/json" in content_type:
                import json

                spans = parse_export_request_json(json.loads(raw_body))
            else:
                spans = parse_export_request_protobuf(raw_body)
        except MalformedOtlpPayload as exc:
            return JSONResponse({"error": f"malformed OTLP payload: {exc}"}, status_code=400)
        except RuntimeError as exc:
            return JSONResponse({"error": str(exc)}, status_code=501)
        except Exception as exc:
            return JSONResponse({"error": f"malformed OTLP payload: {exc}"}, status_code=400)

        for span in spans:
            app.state.store.write_span(span)
        return JSONResponse({"spans_written": len(spans)})

    return app
