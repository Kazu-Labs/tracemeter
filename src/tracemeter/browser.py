"""Open the dashboard only after Uvicorn has bound the requested loopback port."""

from __future__ import annotations

import os
import socket
import sqlite3
import sys
import threading
import time
import webbrowser
from contextlib import ExitStack, contextmanager
from ipaddress import ip_address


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


def serve(app, args, uvicorn):
    options = dict(host=args.host, port=args.port, log_level="warning")
    if not args.open:
        uvicorn.run(app, **options)
        return

    class DashboardServer(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            if self.started and not self.should_exit:
                port = self.servers[0].sockets[0].getsockname()[1]
                url = local_url(args.host, port)
                if url:
                    print(f"Open {url} in your browser.", flush=True)
                    threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()

    DashboardServer(uvicorn.Config(app, **options)).run()


class DashboardError(Exception):
    """The local dashboard could not start."""


@contextmanager
def run_dashboard(path, project, port):
    """Bind before executing user code. Only keep the console open on success."""
    try:
        import uvicorn
        from tracemeter.server.app import create_app
    except ImportError as exc:
        raise DashboardError(
            'Install the dashboard with python -m pip install "tracemeter[server]"'
        ) from exc

    from tracemeter.storage.sqlite_store import SqliteStore

    with socket.socket() as sock, ExitStack() as stack:
        try:
            if os.name == "posix":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
            sock.listen()
        except (OSError, OverflowError) as exc:
            raise DashboardError(f"Cannot use port {port}. Try --port 0 for a free port.") from exc
        try:
            store = SqliteStore(path)
        except (OSError, sqlite3.Error) as exc:
            raise DashboardError(f"Cannot open {path}. Check it with tracemeter doctor.") from exc
        stack.callback(store.close)
        app = create_app(store, project=project)
        server = uvicorn.Server(
            uvicorn.Config(
                app, log_config=None, access_log=False, log_level="warning", loop="asyncio"
            )
        )
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            while not server.started:
                if not thread.is_alive():
                    raise DashboardError("Could not start the local dashboard.")
                time.sleep(0.01)

            def focus(root):
                app.state.running = {"id": root.trace_id, "name": root.name}
                url = f"http://127.0.0.1:{sock.getsockname()[1]}/#traces?run={root.trace_id}"
                print(f"Open {url} in your browser.", file=sys.stderr, flush=True)
                threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()

            yield focus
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
