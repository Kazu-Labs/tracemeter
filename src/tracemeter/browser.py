"""Open the dashboard only after Uvicorn has bound the requested loopback port."""

from __future__ import annotations

import errno
import os
import shlex
import socket
import sqlite3
import sys
import threading
import time
import webbrowser
from contextlib import ExitStack, contextmanager, suppress
from ipaddress import ip_address
from urllib.parse import quote

from tracemeter.installation import DASHBOARD_INSTALL


def local_url(host, port):
    if host == "localhost":
        return f"http://localhost:{port}"
    try:
        ip = ip_address(host)
    except ValueError:
        return None
    if not ip.is_loopback or "%" in host:
        return None
    return f"http://[{ip}]:{port}" if ip.version == 6 else f"http://{ip}:{port}"


def dashboard_url(base, trace_id):
    if not trace_id:
        return base
    return f"{base}/#traces?run={quote(trace_id, safe='')}"


def bind_local(sock, port):
    """Only fall back when the default port is busy. Honor explicit ports."""
    try:
        sock.bind(("127.0.0.1", 8765 if port is None else port))
    except OSError as exc:
        if port is not None or exc.errno != errno.EADDRINUSE:
            raise
        sock.bind(("127.0.0.1", 0))


def serve(app, args, uvicorn):
    options = dict(host=args.host, port=args.port or 0, log_level="warning")
    if not args.open and args.port and args.command != "start":
        with suppress(KeyboardInterrupt):
            uvicorn.run(app, **options)
        return

    class DashboardServer(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            if self.started and not self.should_exit:
                port = self.servers[0].sockets[0].getsockname()[1]
                local = local_url(args.host, port)
                url = dashboard_url(
                    local or f"http://{args.host}:{port}", getattr(args, "trace", None)
                )
                print(f"Open {url} in your browser.", flush=True)
                if local and args.open:
                    threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()

    with suppress(KeyboardInterrupt):
        server = DashboardServer(uvicorn.Config(app, **options))
        if args.port is None:
            with socket.socket() as sock:
                if os.name == "posix":
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                bind_local(sock, None)
                server.run(sockets=[sock])
        else:
            server.run()


class DashboardError(Exception):
    """The local dashboard could not start."""


@contextmanager
def run_dashboard(path, project, port, *, switch_projects):
    """Bind before executing user code. Only keep the console open on success."""
    try:
        import uvicorn
        from tracemeter.server.app import create_app
    except ImportError as exc:
        raise DashboardError(f"Install the dashboard with {DASHBOARD_INSTALL}") from exc

    from tracemeter.storage.sqlite_store import SqliteStore
    from tracemeter.server.workspace import workspace

    with socket.socket() as sock, ExitStack() as stack:
        try:
            if os.name == "posix":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            bind_local(sock, port)
            sock.listen()
        except (OSError, OverflowError) as exc:
            raise DashboardError(f"Cannot use port {port}. Try --port 0 for a free port.") from exc
        try:
            store = SqliteStore(path)
        except (OSError, sqlite3.Error) as exc:
            raise DashboardError(f"Cannot open {path}. Check it with tracemeter doctor.") from exc
        stack.callback(store.close)
        app = create_app(store, project=project, managed=True)
        server = uvicorn.Server(
            uvicorn.Config(
                workspace(app) if switch_projects else app,
                log_config=None,
                access_log=False,
                log_level="warning",
                loop="asyncio",
            )
        )
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            while not server.started:
                if not thread.is_alive():
                    raise DashboardError("Could not start the local dashboard.")
                time.sleep(0.01)

            bound_port = sock.getsockname()[1]
            base = local_url("127.0.0.1", bound_port)

            def focus(root):
                app.state.running = {"id": root.trace_id, "name": root.name}
                url = dashboard_url(base, root.trace_id)
                print(f"Open {url} in your browser.", file=sys.stderr, flush=True)
                threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()

            try:
                yield focus
            except BaseException:
                # Keep the original failure and exit code, even if stderr is closed.
                if app.state.running:
                    command = ["tracemeter", "serve", "--open", "--trace", app.state.running["id"]]
                    command += ["--project", project] if project else ["--db", str(path)]
                    if bound_port != 8765:
                        command += ["--port", str(bound_port)]
                    try:
                        print(
                            "Reopen this run with " + shlex.join(command),
                            file=sys.stderr,
                            flush=True,
                        )
                    except (OSError, ValueError, AttributeError):
                        pass
                raise
            app.state.running = None
            print("Run complete. Press Ctrl+C to stop the dashboard.", file=sys.stderr, flush=True)
            try:
                while thread.is_alive():
                    time.sleep(0.25)
            except KeyboardInterrupt:
                pass
        finally:
            server.should_exit = True
            thread.join(timeout=5)
