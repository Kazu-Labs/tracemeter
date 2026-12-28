"""Trace SDK clients created by a Python script or module in this process only."""

from __future__ import annotations

import argparse
import os
import runpy
import sys
from contextlib import nullcontext
from functools import wraps
from importlib.machinery import PathFinder
from pathlib import Path

from tracemeter.integrations.providers import (
    instrument_bedrock,
    instrument_gemini,
    instrument_ollama,
    instrument_openrouter,
)
from tracemeter.browser import DashboardError, run_dashboard
from tracemeter.projects import add_database, database
from tracemeter.run_summary import summarize
from tracemeter import instrument_anthropic, instrument_litellm, instrument_openai, span


def add_command(subparsers):
    parser = subparsers.add_parser(
        "run",
        help="Trace an existing Python script or module without changing its code",
        description="Run Python with automatic tracing in this environment.",
        epilog="Examples: tracemeter run app.py --verbose | tracemeter run --name eval python -m myapp",
    )
    add_database(parser)
    parser.add_argument(
        "--open", action="store_true", help="Watch this run in the local dashboard until Ctrl+C"
    )
    parser.add_argument(
        "--port", type=int, help="Dashboard port with --open (default 8765 or a free port)"
    )
    parser.set_defaults(host="127.0.0.1")
    parser.add_argument(
        "--summary",
        action=argparse.BooleanOptionalAction,
        help="Print a run summary to stderr (default: interactive terminals)",
    )
    parser.add_argument("--name", help="Group calls under one named run")
    parser.add_argument(
        "--provider",
        choices=[
            "auto",
            "openai",
            "anthropic",
            "litellm",
            "gemini",
            "openrouter",
            "ollama",
            "bedrock",
        ],
        default="auto",
        help="Auto traces OpenAI and Anthropic. Select another provider to trace only that integration.",
    )
    parser.add_argument("-m", "--module", action="store_true", help="Run a Python module")
    parser.add_argument("program", nargs=argparse.REMAINDER, help="Script and its arguments")
    parser.set_defaults(func=_run)


def _wrap_constructor(cls, instrument):
    original = cls.__init__
    if getattr(original, "_tracemeter_auto", False):
        return

    @wraps(original)
    def create(client, *args, **kwargs):
        original(client, *args, **kwargs)
        instrument(client)

    create._tracemeter_auto = True
    cls.__init__ = create


def _instrument(module, provider):
    if module.__name__ == "litellm":
        if callable(getattr(module, "completion", None)):
            instrument_litellm(module)
        return
    if module.__name__ == "boto3":
        session = module.session.Session
        original = session.client
        if getattr(original, "_tracemeter_auto", False):
            return

        @wraps(original)
        def client(self, service_name, *args, **kwargs):
            obj = original(self, service_name, *args, **kwargs)
            if service_name == "bedrock-runtime":
                instrument_bedrock(obj)
            return obj

        client._tracemeter_auto = True
        session.client = client
        return
    if module.__name__ == "google.genai":
        names, wrap = ("Client",), instrument_gemini
    elif module.__name__ == "ollama":
        instrument_ollama(module)
        names, wrap = ("Client", "AsyncClient"), instrument_ollama
    elif module.__name__ == "openai":
        names, wrap = (
            ("OpenAI", "AsyncOpenAI"),
            instrument_openrouter if provider == "openrouter" else instrument_openai,
        )
    else:
        names, wrap = ("Anthropic", "AsyncAnthropic"), instrument_anthropic
    for name in names:
        cls = getattr(module, name, None)
        if isinstance(cls, type):
            _wrap_constructor(cls, wrap)


class _SDKLoader:
    """Delegate normal loading, then wrap clients before a from-import returns."""

    def __init__(self, loader, provider):
        self.provider = provider
        self.loader = loader

    def create_module(self, spec):
        return self.loader.create_module(spec)

    def exec_module(self, module):
        self.loader.exec_module(module)
        _instrument(module, self.provider)

    def __getattr__(self, name):
        return getattr(self.loader, name)


class _SDKFinder:
    def __init__(self, names, provider):
        self.provider = provider
        self.names = names

    def find_spec(self, fullname, path=None, target=None):
        if fullname not in self.names:
            return None
        spec = PathFinder.find_spec(fullname, path, target)
        if spec and hasattr(spec.loader, "exec_module"):
            spec.loader = _SDKLoader(spec.loader, self.provider)
        return spec


def _install(provider):
    # Do not import optional SDKs just to instrument them. Importing an SDK
    # can read application settings before the user's script configures them.
    module = {"gemini": "google.genai", "bedrock": "boto3", "openrouter": "openai"}.get(
        provider, provider
    )
    names = {"openai", "anthropic"} if provider == "auto" else {module}
    for name in names:
        if sys.modules.get(name) is not None:
            _instrument(sys.modules[name], provider)
    sys.meta_path.insert(sys.meta_path.index(PathFinder), _SDKFinder(names, provider))


def _run(args):
    argv = list(args.program)
    if argv[:1] == ["--"]:
        argv.pop(0)
    if not args.module and argv[:1] in (["python"], ["python3"]):
        argv.pop(0)
        if argv[:1] == ["-m"]:
            args.module = True
            argv.pop(0)
    if not argv or argv[0].startswith("-"):
        print(
            "Usage: tracemeter run [options] script.py [args] or tracemeter run -m module [args]",
            file=sys.stderr,
        )
        return 2
    if not args.module and not Path(argv[0]).is_file():
        print(f"Python script not found: {argv[0]}", file=sys.stderr)
        return 2
    path = database(args).resolve()
    if not args.open:
        if args.db or args.project:
            os.environ["TRACEMETER_DB_PATH"] = str(path)
        return _execute(args, argv)
    args.name = args.name or (argv[0] if args.module else Path(argv[0]).stem)
    try:
        with run_dashboard(path, args.project, args.port, switch_projects=not args.db) as focus:
            # Capture the workspace's default database before redirecting this script.
            os.environ["TRACEMETER_DB_PATH"] = str(path)
            return _execute(args, argv, focus)
    except DashboardError as exc:
        print(exc, file=sys.stderr)
        return 1


def _execute(args, argv, focus=None):
    # This is the console entry point. Only the launched interpreter changes.
    sys.argv = argv
    sys.path.insert(0, str(Path.cwd() if args.module else Path(argv[0]).resolve().parent))
    _install(args.provider)
    show = args.summary if args.summary is not None else bool(sys.stderr and sys.stderr.isatty())
    summary = summarize(args) if show else nullcontext()
    group = span(args.name) if args.name else nullcontext()
    with summary, group as root:
        if focus:
            focus(root)
        try:
            if args.module:
                runpy.run_module(argv[0], run_name="__main__", alter_sys=True)
            else:
                runpy.run_path(argv[0], run_name="__main__")
        except SystemExit as exc:
            if exc.code is not None and exc.code != 0:
                raise
    return 0
