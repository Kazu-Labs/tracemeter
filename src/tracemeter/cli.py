"""tracemeter CLI: `tracemeter serve` launches the local dashboard.

Zero required config: run it, get a URL, see your traces. No collector,
no exporter, no account.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from tracemeter.browser import dashboard_url, local_url, serve as serve_dashboard
from tracemeter.installation import DASHBOARD_INSTALL
from tracemeter.projects import add_database, database, list_projects, project_name, project_path
from tracemeter.storage.sqlite_store import default_db_path


def _cmd_team(args):
    from tracemeter.portfolio.team import run_team

    return run_team(args)


def _cmd_send(args):
    from tracemeter.portfolio.collect import send

    return send(args)


def _cmd_start(args):
    import uvicorn
    from tracemeter.server.workspace import workspace

    serve_dashboard(workspace(), args, uvicorn)
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    try:
        import uvicorn
        from tracemeter.server.app import create_app
    except ImportError:
        print(
            f"Reinstall TraceMeter to restore the dashboard.\n{DASHBOARD_INSTALL}",
            file=sys.stderr,
        )
        return 1

    from tracemeter.storage.sqlite_store import SqliteStore

    focus = args.trace is not None or args.last or args.last_error
    if focus and not database(args).is_file():
        print("No database found. Check --db or --project.", file=sys.stderr)
        return 1
    store = SqliteStore(database(args)) if args.db or args.project else SqliteStore.default()
    if focus:
        rows = store.list_traces(
            trace_ids=[args.trace] if args.trace is not None else None,
            status="error" if args.last_error else None,
            limit=1,
        )
        if not rows:
            target = "failed traces" if args.last_error else "matching traces"
            print(f"No {target} in {store.db_path}. Check --db or --project.", file=sys.stderr)
            return 1
        args.trace = rows[0]["trace_id"]
    local = bool(local_url(args.host, args.port))
    app = create_app(store=store, project=args.project, managed=local)
    if args.host in {"127.0.0.1", "localhost"} and not args.db:
        from tracemeter.server.workspace import workspace

        app = workspace(app)

    print(f"TraceMeter dashboard: reading {store.db_path}")
    if not args.open and args.port:
        url = local_url(args.host, args.port) or f"http://{args.host}:{args.port}"
        print(f"Serving at {dashboard_url(url, args.trace)}", flush=True)
    serve_dashboard(app, args, uvicorn)
    return 0


def _cmd_mcp(args: argparse.Namespace) -> int:
    try:
        from tracemeter.mcp_server import create_mcp_server
    except ImportError:
        print(
            "The MCP server requires extra dependencies (Python 3.10+).\n"
            "Install them with: pip install 'tracemeter[mcp]'",
            file=sys.stderr,
        )
        return 1

    from tracemeter.storage.sqlite_store import SqliteStore

    store = SqliteStore(database(args)) if args.db or args.project else SqliteStore.default()
    # stdio transport uses stdout for the JSON-RPC protocol itself -- any
    # stray print() to stdout here would corrupt the stream, so status
    # goes to stderr only.
    print(f"TraceMeter MCP server: reading {store.db_path}", file=sys.stderr)
    create_mcp_server(store=store).run(transport="stdio")
    return 0


def _print_demo_summary(store) -> None:
    from tracemeter.insights import analyze

    data = analyze(store, include_rates=False)
    totals = data["totals"]
    print(
        f"\n{totals['runs']} sample runs  |  {totals['errors']} failed  |  "
        f"${totals['cost_usd']:.4f} known spend"
    )
    if data["unknown"]:
        print(f"Unpriced steps excluded from spend   {data['unknown']}")
    if data["driver"]:
        driver = data["driver"]
        print(f"Highest spend   {driver['name']}  (${driver['cost']:.4f})")
    if data["failure"]:
        failure = data["failure"]
        print(f"Most failures   {failure['name']}  ({failure['count']} failed runs)")
    print("\nTo trace your own Python script, replace app.py with its path.")
    print("Your script makes its usual calls and may incur charges.")
    print("  python -m tracemeter run --name first_run app.py")


def _cmd_demo(args: argparse.Namespace) -> int:
    from tracemeter.demo import populate_demo_data
    from tracemeter.storage.sqlite_store import SqliteStore

    if args.summary and args.db:
        print("--summary runs in memory. Use --no-serve to save a database.", file=sys.stderr)
        return 2

    server_available = False
    if not args.no_serve and not args.summary:
        try:
            import uvicorn
            from tracemeter.server.app import create_app
        except ImportError:
            if args.db or args.open:
                print(
                    "Reinstall TraceMeter to restore the dashboard. Run\n"
                    f"  {DASHBOARD_INSTALL}\n"
                    "For a terminal preview, run python -m tracemeter demo --summary.",
                    file=sys.stderr,
                )
                return 1
        else:
            server_available = True

    # Keep the default demo disposable. Never truncate a database chosen
    # by the user, even if another process creates it during startup.
    db_path = Path(":memory:")
    if args.db or args.no_serve:
        db_path = Path(args.db) if args.db else default_db_path().parent / "demo.db"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            db_path.touch(exist_ok=False)
        except FileExistsError:
            print(
                f"Refusing to overwrite {db_path}. Choose a new --db path or "
                f"run tracemeter serve --db {db_path} to inspect it.",
                file=sys.stderr,
            )
            return 1

    store = SqliteStore(db_path)
    try:
        summary = populate_demo_data(store)
        print("Synthetic data. No API key or model calls required.")
        if args.no_serve:
            print(f"Seeded {summary.trace_count} demo traces into {db_path}")
            print(f"Run `tracemeter serve --db {db_path}` to view it.")
            return 0

        if not server_available:
            _print_demo_summary(store)
            if not args.summary:
                print("\nFor the interactive dashboard, run")
                print(f"  {DASHBOARD_INSTALL}")
                print("  python -m tracemeter demo")
            return 0

        app = create_app(store=store, demo=True, managed=bool(local_url(args.host, args.port)))
        if args.open or not args.port:
            print(f"Explore {summary.trace_count} sample runs.")
        else:
            url = local_url(args.host, args.port) or f"http://{args.host}:{args.port}"
            print(f"Open {url} to explore {summary.trace_count} sample runs.")
        print("Try Insights to compare models. Press Ctrl+C to stop the demo.", flush=True)
        serve_dashboard(app, args, uvicorn)
        return 0
    finally:
        store.close()


def _cmd_prices(args: argparse.Namespace) -> int:
    import os

    from tracemeter.pricing import updates

    root = updates.directory()
    marker = root / "enabled"
    path = root / "prices.json"
    try:
        if args.action == "history":
            from tracemeter.pricing.engine import _load_prices, _prices_path

            for label, table in [
                ("local", _load_prices(_prices_path())),
                ("feed", updates.cached(path)),
            ]:
                if table:
                    print(
                        label,
                        table.get("as_of", "undated"),
                        sum(map(len, table["models"].values())),
                        "models",
                    )
                    for provider, models in table["models"].items():
                        for model, rate in models.items():
                            for row in ([rate] if "effective_from" in rate else []) + rate.get(
                                "history", []
                            ):
                                print(
                                    provider,
                                    model,
                                    row["effective_from"],
                                    row["input"],
                                    row["output"],
                                )
            for file in sorted((root / "history").glob("*.json")):
                table = updates.cached(file)
                if table:
                    print("archived", table["as_of"], file)
            return 0
        if args.action == "disable":
            marker.unlink(missing_ok=True)
        elif args.action in ("enable", "refresh"):
            updates.refresh(path)
            if args.action == "enable":
                marker.touch()
        enabled = marker.is_file()
    except updates.UPDATE_ERRORS + (TypeError, KeyError, AttributeError) as exc:
        print(f"Could not update prices: {exc}", file=sys.stderr)
        return 1

    print(f"Automatic pricing: {'enabled' if enabled else 'disabled'}")
    if os.environ.get("TRACEMETER_PRICING_PATH"):
        print("TRACEMETER_PRICING_PATH overrides automatic and bundled prices.")
    table = updates.cached(path)
    if table:
        count = sum(len(rows) for rows in table["models"].values())
        print(f"LiteLLM cache: {count} models, downloaded {table['as_of']} UTC")
    elif enabled:
        print("No valid cache. Using bundled rates until the next successful refresh.")
    return 0


def _cmd_where(args: argparse.Namespace) -> int:
    print(project_path(args.project) if args.project else default_db_path())
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tracemeter",
        description="Explore the cost and latency of local LLM traces.",
        epilog="Run tracemeter to open the launcher, or tracemeter demo for sample runs.",
    )
    from tracemeter import __version__

    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    start = subparsers.add_parser("start", help="Open sample data, your app or previous runs")
    start.add_argument("--port", type=int, help="Prefer 8765, then a free port")
    start.add_argument("--no-open", dest="open", action="store_false", help="Print the URL only")
    start.set_defaults(func=_cmd_start, host="127.0.0.1")

    team = subparsers.add_parser(
        "team", help="Run a private workspace with sign-in and OTLP collection"
    )
    team.add_argument(
        "--directory", type=Path, required=True, help="Absolute path to private team storage"
    )
    team.add_argument("--port", type=int, default=8787)
    team.add_argument("--origin", help="Public HTTPS origin behind your reverse proxy")
    team.set_defaults(func=_cmd_team)
    send = subparsers.add_parser(
        "send", help="Send one named project's measurements to its team collector"
    )
    send.add_argument("--project", type=project_name, required=True)
    send.add_argument("--endpoint", required=True)
    run = send.add_mutually_exclusive_group(required=True)
    run.add_argument("--last", action="store_true")
    run.add_argument("--trace")
    send.set_defaults(func=_cmd_send)

    serve = subparsers.add_parser("serve", help="Launch the local dashboard")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    add_database(serve)
    serve.set_defaults(func=_cmd_serve)
    serve.add_argument("--open", action="store_true", help="Open the local dashboard in a browser")

    focus = serve.add_mutually_exclusive_group()
    focus.add_argument("--trace", metavar="ID", help="Focus the dashboard link on a specific trace")
    focus.add_argument("--last", action="store_true", help="Focus on the most recent trace")
    focus.add_argument(
        "--last-error", action="store_true", help="Focus on the most recent failed trace"
    )

    demo = subparsers.add_parser(
        "demo", help="Explore sample runs in the dashboard or terminal without an API key"
    )
    demo.add_argument("--host", default="127.0.0.1")
    demo.add_argument("--port", type=int, default=8765)
    demo.add_argument(
        "--db", default=None, help="Save demo data to a new file (default: in memory)"
    )
    mode = demo.add_mutually_exclusive_group()
    mode.add_argument("--open", action="store_true", help="Open the local dashboard in a browser")
    mode.add_argument(
        "--summary",
        action="store_true",
        help="Show sample spend and failures in the terminal without saving data",
    )
    mode.add_argument(
        "--no-serve",
        action="store_true",
        help="Save without serving (default: demo.db beside your trace database)",
    )
    demo.set_defaults(func=_cmd_demo)

    prices = subparsers.add_parser(
        "prices",
        help="Manage automatic OpenAI and Anthropic pricing updates",
        description="Manage optional LiteLLM pricing downloads. No API key is required.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "enable   Download standard rates and check daily during use.\n"
            "status   Show the current setting and last download (default).\n"
            "refresh  Download rates now without changing the setting.\n"
            "history  List local prices, effective dates and archived snapshots.\n"
            "disable  Stop automatic checks and use bundled rates.\n\n"
            "TRACEMETER_PRICING_PATH overrides bundled and downloaded prices."
        ),
    )
    prices.add_argument(
        "action",
        choices=["enable", "disable", "status", "refresh", "history"],
        default="status",
        nargs="?",
    )
    prices.set_defaults(func=_cmd_prices)

    from tracemeter.launcher import add_command
    from tracemeter.reporting import add_commands

    from tracemeter.doctor import diagnose
    from tracemeter.evaluation import add_evaluation

    add_evaluation(subparsers)

    doctor = subparsers.add_parser("doctor", help="Check local setup without making API calls")
    add_database(doctor)
    doctor.add_argument("--json", action="store_true", help="Print machine-readable checks")
    doctor.add_argument(
        "--test", action="store_true", help="Run an offline capture and pricing test in memory"
    )
    doctor.set_defaults(func=diagnose)
    add_command(subparsers)
    add_commands(subparsers)
    where = subparsers.add_parser("where", help="Print the default trace DB path")
    where.add_argument("--project", type=project_name)
    projects = subparsers.add_parser("projects", help="Compare runs and spend by local project")
    projects.set_defaults(func=list_projects)
    where.set_defaults(func=_cmd_where)

    mcp = subparsers.add_parser(
        "mcp", help="Launch the MCP server (stdio) for agent access to trace/cost data"
    )
    add_database(mcp)
    mcp.set_defaults(func=_cmd_mcp)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args(sys.argv[1:] or ["start"])
    if getattr(args, "open", False) and not local_url(args.host, args.port):
        parser.error("--open requires localhost or a loopback address.")
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
