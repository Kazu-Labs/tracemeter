"""Portfolio routes shared by the loopback launcher and isolated team service."""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from starlette.concurrency import run_in_threadpool

from tracemeter.installation import app_install
from tracemeter.server.app import _STATIC_DIR
from tracemeter.server.node_sdk import node_package
from tracemeter.storage.sqlite_store import SqliteStore
from .reports import configure, html_report, snapshot


async def bounded(request, limit=2_000_000):
    body = bytearray()
    async for data in request.stream():
        if len(body) + len(data) > limit:
            raise HTTPException(413, "File too large. Split it by date and try again.")
        body.extend(data)
    return body


def same_origin(request, origin=None):
    expected = origin or str(request.base_url).rstrip("/")
    if (
        request.headers.get("origin") != expected
        or request.headers.get("X-TraceMeter") != "workspace"
    ):
        raise HTTPException(403, "Reload the workspace before making changes.")


def router(space, access=None, origin=None, cookie=None):
    routes = APIRouter()

    def member(request, level="viewer"):
        if not access:
            return dict(name="Local", role="admin")
        user = access.member(request.cookies.get(cookie))
        if not user:
            raise HTTPException(401, "Sign in to your workspace.")
        levels = ["viewer", "editor", "admin"]
        if levels.index(user["role"]) < levels.index(level):
            raise HTTPException(403, "This action requires an " + level + " role.")
        return user

    @routes.get("/portfolio", response_class=HTMLResponse)
    def home():
        return (_STATIC_DIR / "portfolio.html").read_text(encoding="utf-8")

    @routes.get("/portfolio/api")
    def overview(request: Request, month: str = "", environment: str = "all"):
        user = member(request)
        try:
            data = space.summary(month or datetime.now(timezone.utc).strftime("%Y-%m"), environment)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        data.update(user=user, team=space.team, install=app_install()[1], now=time.time())
        with space.db() as db:
            data["reports"] = [
                dict(r) for r in db.execute("SELECT id,created FROM reports ORDER BY id DESC")
            ]
            if access and user["role"] == "admin":
                data["members"] = [
                    dict(r)
                    for r in db.execute("SELECT id,name,role,expires FROM members ORDER BY id")
                ]
                data["collectors"] = [r[0] for r in db.execute("SELECT key FROM collectors")]
        return data

    @routes.get("/portfolio/api/status/{key}")
    def status(request: Request, key: str, since: float):
        member(request, "editor")
        try:
            with closing(SqliteStore(space.path(key), read_only=True)) as store:
                return store.capture_since(since)
        except (ValueError, sqlite3.Error):
            raise HTTPException(404, "Product unavailable.") from None

    @routes.get("/portfolio/api/node.tgz")
    def sdk(request: Request):
        member(request, "editor")
        return Response(
            node_package(),
            media_type="application/gzip",
            headers={"Content-Disposition": 'attachment; filename="tracemeter-node.tgz"'},
        )

    @routes.get("/portfolio/api/report")
    def report(request: Request, month: str = "", environment: str = "all", saved: int = 0):
        member(request)
        if saved:
            with space.db() as db:
                result = db.execute("SELECT summary FROM reports WHERE id=?", (saved,)).fetchone()
                if not result:
                    raise HTTPException(404, "Report unavailable.")
                content = json.loads(result[0])
        else:
            try:
                content = snapshot(space.summary(month, environment))
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from None
        return HTMLResponse(
            html_report(content),
            headers={
                "Content-Disposition": f'attachment; filename="tracemeter-{content["month"]}.html"'
            },
        )

    def change(action, body):
        key = body.get("key")
        if action in ("create", "edit"):
            space.product(
                key,
                body["name"],
                body["environment"],
                body.get("budget"),
                body.get("basis", "traces"),
                create=action == "create",
            )
        elif action == "volumes":
            space.volumes(
                key,
                body["month"],
                body.get("customers"),
                body.get("conversations"),
                body.get("documents"),
                body.get("revenue"),
            )
        elif action == "import":
            if not isinstance(body["text"], str) or not isinstance(body["source"], str):
                raise ValueError("Choose a CSV or JSON file.")
            return space.invoice(
                key,
                body["source"],
                body["text"],
                body.get("confirm"),
                use_bill=body.get("use_bill") is True,
            )
        elif action == "track":
            space.track(key, body["month"], body["model"])
        elif action == "settings":
            configure(
                space, body["name"], body["schedule"], body.get("retention", 0), body.get("confirm")
            )
        elif action == "invite" and access:
            return {"key": access.invite(body["name"], body["role"])}
        elif action == "revoke" and access:
            access.revoke(body["member"])
        elif action == "collector" and access:
            return {"key": access.collector(key, body.get("disable") is True)}
        else:
            raise HTTPException(404, "Action unavailable.")
        return {"ok": True, "now": time.time()}

    @routes.post("/portfolio/api/{action}")
    async def update(request: Request, action: str):
        same_origin(request, origin)
        level = "editor" if action in ("volumes", "import", "track") else "admin"
        user = await run_in_threadpool(member, request, level)
        try:
            body = json.loads(await bounded(request))
            if not isinstance(body, dict):
                raise ValueError("Expected a JSON object.")
            if action == "import" and body.get("use_bill") is True and user["role"] != "admin":
                raise HTTPException(403, "Only an owner can change the product cost source.")
            return await run_in_threadpool(change, action, body)
        except (
            KeyError,
            TypeError,
            OverflowError,
            RecursionError,
            json.JSONDecodeError,
            UnicodeError,
        ):
            raise HTTPException(400, "Check the form values.") from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        except (sqlite3.Error, OSError):
            raise HTTPException(409, "Workspace unavailable. Refresh and retry.") from None

    return routes
