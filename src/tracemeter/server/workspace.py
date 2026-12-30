"""Loopback launcher. Each project has its own app, SQLite connection and URL."""

from contextlib import asynccontextmanager, closing
import sqlite3
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.staticfiles import StaticFiles

from tracemeter.portfolio.core import Portfolio
from tracemeter.portfolio.reports import worker
from tracemeter.portfolio.routes import router
from tracemeter.demo import populate_demo_data
from tracemeter.projects import project_files, project_path
from tracemeter.server.app import create_app, _STATIC_DIR
from tracemeter.storage.sqlite_store import SqliteStore, default_db_path


def projects():
    return [path.stem for path in project_files()]


def workspace(root=None):
    local_path = default_db_path().resolve()
    opened = {}
    portfolio = Portfolio()
    if root is not None:
        key = "p-" + root.state.project if root.state.project else "local"
        opened[key] = root

    @asynccontextmanager
    async def lifespan(app):
        try:
            with worker(portfolio):
                yield
        finally:
            for child in opened.values():
                if child is root:
                    continue
                child.state.store.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    app.include_router(router(portfolio))

    @app.get("/capture")
    def capture(since: float):
        # Never count a simulated call or create a new file during onboarding.
        if not local_path.is_file():
            return {}
        try:
            with closing(SqliteStore(local_path, read_only=True)) as store:
                result = store.capture_since(since)
                result.pop("cost", None)
                return result
        except sqlite3.Error:
            return JSONResponse({"error": "Database unavailable"}, 503)

    @app.get("/projects")
    def choices():
        return projects()

    async def dispatch(scope, receive, send):
        key = scope["path_params"]["space"]
        if key not in opened:
            name = None
            if key == "sample":
                path = Path(":memory:")
            elif key == "local":
                path = local_path
            elif key.startswith("p-") and key[2:] in projects():
                name = key[2:]
                path = project_path(name)
            else:
                return await JSONResponse({"error": "Project unavailable"}, 404)(
                    scope, receive, send
                )
            store = SqliteStore(path)
            if key == "sample":
                populate_demo_data(store)
            child = create_app(
                store, demo=key == "sample", project=name, managed=True, custom_db=False
            )
            child.state.workspace = True
            opened[key] = child
        await opened[key](scope, receive, send)

    app.mount("/space/{space}", dispatch)
    if root is not None:
        root.state.workspace = True
        app.mount("/", root)
    else:
        app.mount("/static", StaticFiles(directory=_STATIC_DIR))

        @app.get("/", response_class=HTMLResponse)
        def home():
            return (_STATIC_DIR / "home.html").read_text(encoding="utf-8")

    return app
