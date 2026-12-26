import sys

import pytest

from tracemeter.cli import build_parser


def test_serve_command_accepts_explicit_db_path(tmp_path, monkeypatch):
    """Regression test: --db was passed straight through to SqliteStore as
    a plain string, but SqliteStore expects a Path (it calls
    `.parent.mkdir(...)` on it) -- `tracemeter serve --db <path>` crashed
    with AttributeError before ever reaching uvicorn.run."""
    db_path = tmp_path / "custom.db"
    monkeypatch.setattr("uvicorn.run", lambda *a, **k: None)

    parser = build_parser()
    args = parser.parse_args(["serve", "--db", str(db_path)])
    exit_code = args.func(args)

    assert exit_code == 0
    assert db_path.exists()


def test_mcp_command_accepts_explicit_db_path(tmp_path, monkeypatch):
    if sys.version_info < (3, 10):
        pytest.skip("mcp requires Python 3.10+")
    pytest.importorskip("mcp")

    db_path = tmp_path / "custom.db"
    monkeypatch.setattr(
        "tracemeter.mcp_server.create_mcp_server",
        lambda store=None: type("FakeServer", (), {"run": lambda self, transport: None})(),
    )

    parser = build_parser()
    args = parser.parse_args(["mcp", "--db", str(db_path)])
    exit_code = args.func(args)

    assert exit_code == 0
    assert db_path.exists()


def test_demo_command_seeds_data_without_serving(tmp_path, capsys):
    db_path = tmp_path / "demo.db"
    parser = build_parser()
    args = parser.parse_args(["demo", "--db", str(db_path), "--no-serve"])

    exit_code = args.func(args)

    assert exit_code == 0
    assert db_path.exists()
    out = capsys.readouterr().out
    assert "Seeded" in out
    assert "demo traces" in out


def test_where_command_prints_a_path(capsys):
    parser = build_parser()
    args = parser.parse_args(["where"])

    exit_code = args.func(args)

    assert exit_code == 0
    assert capsys.readouterr().out.strip()


def test_demo_preserves_existing_file(tmp_path, capsys):
    path = tmp_path / "important.db"
    path.write_bytes(b"keep this")
    args = build_parser().parse_args(["demo", "--db", str(path), "--no-serve"])
    assert args.func(args) == 1
    assert path.read_bytes() == b"keep this"
    assert "Refusing to overwrite" in capsys.readouterr().err


def test_default_demo_is_separate_and_temporary(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("TRACEMETER_DB_PATH", str(tmp_path / "demo.db"))

    def inspect(app, **kwargs):
        c = TestClient(app)
        assert "Demo data" in c.get("/").text
        assert c.get("/api/stats").json()["trace_count"] > 20

    monkeypatch.setattr("uvicorn.run", inspect)
    args = build_parser().parse_args(["demo"])
    assert args.func(args) == 0
    assert not list(tmp_path.iterdir())


def test_terminal_demo_is_disposable(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("TRACEMETER_DB_PATH", str(tmp_path / "real.db"))
    args = build_parser().parse_args(["demo", "--summary"])
    assert args.func(args) == 0
    out = capsys.readouterr().out
    assert "71 sample runs" in out and "3 failed" in out
    assert "rag_pipeline" in out and "agent_run" in out and "Unpriced" in out
    assert not list(tmp_path.iterdir())


def test_terminal_summary_cannot_save(tmp_path):
    path = tmp_path / "demo.db"
    args = build_parser().parse_args(["demo", "--summary", "--db", str(path)])
    assert args.func(args) == 2
    assert not path.exists()
    with pytest.raises(SystemExit):
        build_parser().parse_args(["demo", "--summary", "--no-serve"])


def test_demo_without_dashboard_dependencies(tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "uvicorn", None)
    args = build_parser().parse_args(["demo"])
    assert args.func(args) == 0
    out = capsys.readouterr().out
    assert "71 sample runs" in out and "pip install" in out
    args.db = str(tmp_path / "demo.db")
    assert args.func(args) == 1
    assert not list(tmp_path.iterdir())


def test_python_module_entrypoint():
    import subprocess

    from tracemeter import __version__

    def invoke(*args):
        return subprocess.check_output([sys.executable, "-m", "tracemeter", *args], text=True)

    assert invoke("--version").strip() == f"tracemeter {__version__}"
    assert "tracemeter demo" in invoke("--help")


def test_serve_focus_links(tmp_path, monkeypatch, capsys):
    from tracemeter.storage.sqlite_store import SqliteStore
    from tracemeter.tracer import Tracer

    db = tmp_path / "team.db"
    store = SqliteStore(db)
    with Tracer(store).span("checkout") as failed:
        with Tracer(store).span("payment") as step:
            step.record_exception(ValueError("invalid"))
    with Tracer(store).span("checkout") as latest:
        pass
    store.close()
    parser = build_parser()
    monkeypatch.setattr("tracemeter.cli.serve_dashboard", lambda *args: None)

    def serve(*flags):
        args = parser.parse_args(["serve", "--db", str(db), *flags])
        return args.func(args)

    assert serve("--last-error") == 0
    assert "#traces?run=" + failed.trace_id in capsys.readouterr().out
    assert serve("--last") == 0
    assert "#traces?run=" + latest.trace_id in capsys.readouterr().out
    assert serve("--trace", failed.trace_id) == 0
    assert "#traces?run=" + failed.trace_id in capsys.readouterr().out
    assert serve("--trace", "missing") == 1
    assert "No matching traces" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        serve("--trace", failed.trace_id, "--last")


def test_focus_missing_project_does_not_create_it(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    args = build_parser().parse_args(["serve", "--project", "missing-project", "--last-error"])
    assert args.func(args) == 1
    assert not (tmp_path / ".tracemeter").exists()


def test_serve_stops_cleanly_on_ctrl_c(tmp_path, monkeypatch):
    def stop(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr("uvicorn.run", stop)
    args = build_parser().parse_args(["serve", "--db", str(tmp_path / "stop.db")])
    assert args.func(args) == 0
