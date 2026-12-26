"""Open the dashboard only after Uvicorn has bound the requested loopback port."""

from __future__ import annotations

import threading
import webbrowser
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
