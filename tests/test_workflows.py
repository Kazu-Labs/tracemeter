"""End-to-end CLI behavior and measured recommendations, with no external calls."""

import json
import os
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

import tracemeter
from tracemeter.browser import local_url
from tracemeter.insights import analyze
from tracemeter.storage.sqlite_store import SqliteStore
from tracemeter.tracer import Span


def cli(home, *args, code=0):
    env = dict(
        os.environ,
        HOME=str(home),
        USERPROFILE=str(home),
        TRACEMETER_DB_PATH=str(home / "default.db"),
        PYTHONPATH=str(Path(tracemeter.__file__).resolve().parents[1]),
    )
    result = subprocess.run(
        [sys.executable, "-m", "tracemeter", *args],
        text=True,
        capture_output=True,
        cwd=home,
        env=env,
        timeout=20,
    )
    assert result.returncode == code, result.stderr
    return result


SCRIPT = """
import tracemeter as tm
print('app output')
with tm.span('step') as s:
    s.set_attributes({'gen_ai.request.model':'gpt-4o','gen_ai.usage.input_tokens':1000,
                      'gen_ai.usage.output_tokens':100,'tracemeter.cost.usd':0.0035,
                      'sensitive':'do not display'})
"""


def test_project_isolation_and_summary(tmp_path):
    (tmp_path / "example.py").write_text(SCRIPT)
    run = ["run", "--project", "support", "--name", "order"]
    quiet = cli(tmp_path, *run, "--no-summary", "example.py")
    assert not quiet.stderr
    result = cli(tmp_path, *run, "--summary", "example.py")
    assert result.stdout == "app output\n"
    assert "1 model call" in result.stderr and "1,100 tokens" in result.stderr
    assert "$0.0035" in result.stderr and "gpt-4o-mini" in result.stderr
    assert "$35" in result.stderr and "10,000 similar runs" in result.stderr
    assert "tracemeter serve --open --project support" in result.stderr
    assert "do not display" not in result.stderr
    assert not cli(tmp_path, "run", "--project", "test", "example.py").stderr
    assert not (tmp_path / "default.db").exists()
    path = Path(cli(tmp_path, "where", "--project", "support").stdout.strip())
    assert path == tmp_path / ".tracemeter" / "projects" / "support.db"
    output = cli(tmp_path, "projects").stdout
    assert "support" in output and "$0.007000" in output and "$0.003500" in output
    cli(tmp_path, "check", "--project", "support", "--max-cost", ".005", code=1)
    cli(tmp_path, "check", "--project", "test", "--max-cost", ".005")
    cli(tmp_path, "report", "--project", "test")
    assert "Pipeline 01" in (tmp_path / "tracemeter.html").read_text()
    changes = json.loads(
        cli(
            tmp_path, "compare", "--project", "test", "--baseline-project", "support", "--json"
        ).stdout
    )
    assert changes["baseline_runs"] == 2 and changes["current_runs"] == 1
    assert changes["metrics"]["avg_cost_usd"]["change"] == 0


def test_summary_after_failure(tmp_path):
    (tmp_path / "fail.py").write_text(
        SCRIPT.replace("'tracemeter.cost.usd':0.0035", "'tracemeter.cost.unknown':True")
        + "\nraise SystemExit(23)"
    )
    result = cli(tmp_path, "run", "--summary", "fail.py", code=23)
    assert "1 unpriced" in result.stderr and "script failed" in result.stderr
    assert "Estimated savings" not in result.stderr
    assert "10,000 similar runs" not in result.stderr


def test_no_calls_or_database(tmp_path):
    (tmp_path / "app.py").write_text("print(42)")
    result = cli(tmp_path, "run", "--summary", "app.py")
    assert "No model calls" in result.stderr
    assert "Dashboard" not in result.stderr and not (tmp_path / "default.db").exists()


@pytest.mark.parametrize(
    "name", ["../escape", "/root", "a/b", "bad name", "a.b", "-flag", "con", "x" * 49]
)
def test_project_rejects_unsafe_names(tmp_path, name):
    cli(tmp_path, "serve", "--project", name, code=2)
    assert not (tmp_path / ".tracemeter").exists()


def test_cli_exclusive_options(tmp_path):
    cli(tmp_path, "run", "--project", "app", "--db", "a.db", "example.py", code=2)
    cli(tmp_path, "compare", "--project", "test", code=2)
    cli(tmp_path, "demo", "--open", "--summary", code=2)
    cli(tmp_path, "serve", "--open", "--host", "0.0.0.0", code=2)
    assert local_url("::1", 8765) == "http://[::1]:8765"
    assert local_url("localhost", 8765) == "http://localhost:8765"
    assert local_url("127.0.0.1.example.com", 8765) is None


def seed(path, costs, duration=1, failures=0):
    with closing(SqliteStore(path)) as db:
        for i, cost in enumerate(costs):
            db.write_span(
                Span(
                    "search",
                    str(i),
                    start_time=i * 10,
                    end_time=i * 10 + duration,
                    status="error" if i < failures else "ok",
                    attributes={
                        "gen_ai.request.model": "gpt-4o",
                        "gen_ai.usage.input_tokens": 50,
                        "gen_ai.usage.output_tokens": 15,
                        "tracemeter.cost.usd": cost,
                    },
                )
            )


def test_relative_limits_and_readable_comparison(tmp_path):
    seed(tmp_path / "a.db", [1] * 4, 2, 0)
    seed(tmp_path / "b.db", [0.5] * 4, 2.5, 1)
    pair = ["--baseline", "a.db", "--db", "b.db"]
    table = cli(tmp_path, "compare", *pair).stdout
    assert "-50.00%" in table and "+25.00%" in table and "+25.00pp" in table
    args = ["check", *pair, "--max-p95-increase-pct", "25", "--max-error-increase-pp"]
    cli(tmp_path, *args, "25")
    result = json.loads(cli(tmp_path, *args, "24", "--json", code=1).stdout)
    assert result["comparison"]["metrics"]["error_rate_pct"]["change"] == 25
    assert [c["metric"] for c in result["checks"] if not c["passed"]] == ["error_increase_pp"]
    cli(tmp_path, "check", *pair, "--max-p95-increase-pct", "24", code=1)
    cli(tmp_path, "compare", "--baseline", "a.db", "--db", "a.db", code=2)
    cli(tmp_path, "check", "--db", "a.db", "--max-p95-increase-pct", "5", code=2)


def test_comparison_incomplete_measurements(tmp_path):
    seed(tmp_path / "a.db", [None])
    with closing(SqliteStore(tmp_path / "b.db")) as db:
        db.write_span(Span("search", "x"))
    pair = ["--baseline", "a.db", "--db", "b.db"]
    rows = json.loads(cli(tmp_path, "compare", *pair, "--json").stdout)["metrics"]
    assert rows["avg_cost_usd"]["baseline"] is None
    assert rows["p95_ms"]["current"] is None
    cli(tmp_path, "check", *pair, "--max-p95-increase-pct", "5", code=1)
    cli(tmp_path, "check", *pair, "--max-error-increase-pp", "0")


def test_recommendations_are_scoped_and_redacted(tmp_path):
    path = tmp_path / "data.db"
    seed(path, [0.1] * 6)
    with closing(SqliteStore(path)) as db:
        for i in range(3):
            db.write_span(
                Span(
                    "retry",
                    "5",
                    parent_span_id="child",
                    start_time=50 + i / 10,
                    end_time=50.5,
                    attributes={
                        "gen_ai.request.model": "gpt-4o",
                        "gen_ai.usage.input_tokens": 9000,
                        "gen_ai.usage.output_tokens": 100,
                        "tracemeter.cost.usd": 0.1,
                        "prompt": "private",
                    },
                )
            )
        results = {r["kind"]: r for r in analyze(db)["recommendations"]}
        assert results["repeat"]["step"] == "retry" and results["repeat"]["count"] == 3
        assert results["input"]["peak"] == 9000
        assert results["spike"]["trace_id"] == "5"
        assert results["switch"]["target"] == "gpt-4o-mini"
        assert "avg_cost_usd" in results["regression"]["metrics"]
        assert "private" not in json.dumps(results)
        assert not analyze(db, model="absent")["recommendations"]
        assert [r["kind"] for r in analyze(db, start_before=49)["recommendations"]] == ["switch"]
        assert not analyze(db, include_rates=False)["recommendations"]


def test_open_only_after_server_ready(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from tracemeter import browser

    events = []

    class Server:
        def __init__(self, config):
            self.started = False
            self.should_exit = False

        def run(self):
            asyncio.run(self.startup())

        async def startup(self, sockets=None):
            events.append("ready")
            self.started = True
            sock = SimpleNamespace(getsockname=lambda: ("127.0.0.1", 32123))
            self.servers = [SimpleNamespace(sockets=[sock])]

    args = SimpleNamespace(open=True, host="127.0.0.1", port=0)
    uvicorn = SimpleNamespace(Server=Server, Config=lambda *a, **kw: None)
    monkeypatch.setattr(browser.webbrowser, "open", events.append)
    monkeypatch.setattr(
        browser,
        "threading",
        SimpleNamespace(
            Thread=lambda target, args, daemon: SimpleNamespace(start=lambda: target(*args))
        ),
    )
    browser.serve(None, args, uvicorn)
    assert events == ["ready", "http://127.0.0.1:32123"]


def test_summary_automatic_only_in_terminal(tmp_path):
    (tmp_path / "app.py").write_text(SCRIPT)
    for tty in [True, False]:
        launch = f"""import sys
sys.stderr.isatty = lambda: {tty}
from tracemeter.cli import main
main()"""
        result = subprocess.run(
            [sys.executable, "-c", launch, "run", "--db", "traces.db", "app.py"],
            env=dict(os.environ, PYTHONPATH=str(Path(tracemeter.__file__).resolve().parents[1])),
            text=True,
            capture_output=True,
            cwd=tmp_path,
            check=True,
        )
        assert result.stdout == "app output\n"
        assert ("1 model call" in result.stderr) == tty
