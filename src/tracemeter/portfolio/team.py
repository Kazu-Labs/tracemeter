"""Opt-in single-organization server. Isolated data root, no local launcher routes."""

from __future__ import annotations

import json
import os
import sys
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.staticfiles import StaticFiles

from tracemeter.server.app import _STATIC_DIR, create_app
from tracemeter.storage.sqlite_store import SqliteStore
from .access import Access, digest
from .collect import collect
from .core import Portfolio
from .reports import worker
from .routes import bounded, router, same_origin


def team_app(root, origin, admin):
    parsed = urlsplit(origin)
    if parsed.port == 0 or origin != f"{parsed.scheme}://{parsed.netloc}":
        raise ValueError("Use an origin like https://traces.example.com.")
    secure = parsed.scheme == "https"
    if (
        not parsed.hostname
        or parsed.path
        or parsed.query
        or parsed.fragment
        or parsed.username is not None
        or (
            not secure
            and not (parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1"))
        )
    ):
        raise ValueError("Use an HTTPS origin with no path. Only loopback may use HTTP.")
    if not root.is_absolute() or root.is_symlink():
        raise ValueError("Use an absolute, private team data directory.")
    # Always nest under a distinct root, even if the operator chooses their local home.
    root = root / "tracemeter-team"
    if root.is_symlink():
        raise ValueError("Team directory cannot be a symbolic link.")
    space = Portfolio(root)
    access = Access(space, admin)
    cookie = ("__Host-" if secure else "") + "tm_" + digest(origin)[:12]
    opened = {}

    @asynccontextmanager
    async def lifespan(app):
        with worker(space):
            try:
                yield
            finally:
                for child in opened.values():
                    child.state.store.close()

    app = FastAPI(openapi_url=None, lifespan=lifespan)

    @app.middleware("http")
    async def protect(request, call_next):
        if request.headers.get("host", "").lower() != parsed.netloc.lower():
            return JSONResponse({"detail": "Unexpected host."}, 400)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; "
            "base-uri 'none'; form-action 'self'; object-src 'none'"
        )
        return response

    @app.get("/")
    def index():
        return RedirectResponse("/portfolio")

    @app.post("/session")
    async def login(request: Request):
        same_origin(request, origin)
        try:
            body = json.loads(await bounded(request, 1024))
            key = body.get("key")
        except (AttributeError, ValueError, RecursionError):
            raise HTTPException(400, "Expected a key.") from None
        if key is None:
            with space.db(True) as db:
                db.execute(
                    "DELETE FROM sessions WHERE credential=?",
                    (digest(request.cookies.get(cookie, "")),),
                )
            response = JSONResponse({"ok": True})
            response.delete_cookie(cookie, secure=secure, httponly=True, samesite="strict")
            return response
        session, personal = await run_in_threadpool(access.login, key)
        response = JSONResponse({"personal": personal})
        response.set_cookie(
            cookie, session, max_age=43200, secure=secure, httponly=True, samesite="strict"
        )
        return response

    @app.post("/collect/{key}/v1/traces")
    async def ingest(request: Request, key: str):
        await run_in_threadpool(
            access.verify_collector, key, request.headers.get("authorization", "")
        )
        content = request.headers.get("content-type", "").split(";")[0].strip()
        body = await bounded(request)
        try:
            count = await run_in_threadpool(collect, space.path(key), bytes(body), content)
        except RuntimeError:
            raise HTTPException(501, "Install the otlp extra for protobuf.") from None
        except (ValueError, TypeError, AttributeError, OverflowError, RecursionError, KeyError):
            raise HTTPException(
                400, "Invalid OTLP batch. Check IDs, timestamps, usage and size."
            ) from None
        if content == "application/x-protobuf":
            # A successful OTLP ExportTraceServiceResponse has no populated fields.
            return Response(content=b"", media_type=content)
        return {"spans_written": count}

    async def detail(scope, receive, send):
        request = Request(scope)
        user = await run_in_threadpool(access.member, request.cookies.get(cookie))
        if not user:
            if "/api/" in scope["path"]:
                return await JSONResponse({"detail": "Sign in again."}, 401)(scope, receive, send)
            return await RedirectResponse("/portfolio")(scope, receive, send)
        if user["role"] == "viewer" or request.method != "GET":
            return await JSONResponse({"detail": "Read access requires editor role."}, 403)(
                scope, receive, send
            )
        key = scope["path_params"]["product"]
        try:
            path = space.path(key)
        except ValueError:
            return await JSONResponse({"detail": "Product unavailable."}, 404)(scope, receive, send)
        if key not in opened:
            child = create_app(SqliteStore(path, read_only=True), project=key)
            child.state.team = True
            opened[key] = child
        await opened[key](scope, receive, send)

    app.include_router(router(space, access, origin, cookie))
    app.mount("/space/p-{product}", detail)
    app.mount("/static", StaticFiles(directory=_STATIC_DIR))
    return app


def run_team(args):
    import uvicorn

    try:
        if not 1 <= args.port <= 65535:
            raise ValueError("Choose a port between 1 and 65535.")
        app = team_app(
            args.directory,
            args.origin or f"http://127.0.0.1:{args.port}",
            os.environ.get("TRACEMETER_ADMIN_KEY"),
        )
    except (ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 2
    uvicorn.run(app, host="127.0.0.1", port=args.port, proxy_headers=False)
    return 0
