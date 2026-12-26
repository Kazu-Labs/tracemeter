"""Exercise the installed CLI in an isolated interpreter without API keys."""

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

import tracemeter


def launch(folder, *args):
    env = dict(os.environ, PYTHONPATH=str(Path(tracemeter.__file__).resolve().parents[1]))
    return subprocess.run(
        [sys.executable, "-m", "tracemeter.cli", "run", "--db", "test.db", *args],
        cwd=folder,
        text=True,
        capture_output=True,
        env=env,
        timeout=20,
    )


def spans(folder):
    connection = sqlite3.connect(folder / "test.db")
    try:
        connection.row_factory = sqlite3.Row
        return connection.execute("SELECT * FROM spans ORDER BY rowid").fetchall()
    finally:
        connection.close()


SDK = """
from types import SimpleNamespace as NS

class OpenAI:
    def __init__(self, **kw):
        self.responses = NS(create=lambda **kw: NS(
            status="completed", usage=NS(input_tokens=10, output_tokens=2)
        ))

class Anthropic:
    def __init__(self):
        self.messages = NS(create=lambda **kw: NS(usage=NS(input_tokens=5, output_tokens=3)))
"""


@pytest.mark.parametrize("prefix", [[], ["python"], ["--", "python3"]])
def test_run_script(tmp_path, prefix):
    path = tmp_path / "project"
    path.mkdir()
    (path / "openai.py").write_text(SDK)
    (path / "anthropic.py").write_text(SDK)
    (path / "job.py").write_text("""
import sys
assert 'openai' not in sys.modules and 'anthropic' not in sys.modules
from openai import OpenAI
from anthropic import Anthropic
if __name__ == '__main__':
    print(sys.argv[1:])
    OpenAI().responses.create(model='gpt-4o-mini', input='private prompt')
    Anthropic().messages.create(model='claude-haiku-4-5', messages=[])
    sys.exit(0)
""")
    result = launch(tmp_path, "--name", "eval", *prefix, "project/job.py", "--db", "other", "a b")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "['--db', 'other', 'a b']"
    first, second, root = spans(tmp_path)
    assert first["name"] == "openai.responses" and second["name"] == "anthropic.chat"
    assert first["parent_span_id"] == second["parent_span_id"] == root["span_id"]
    assert root["name"] == "eval" and root["status"] == "ok"
    assert "private prompt" not in first["attributes"]
    assert json.loads(first["attributes"])["tracemeter.cost.usd"] > 0


@pytest.mark.parametrize("prefix", [["-m"], ["python", "-m"]])
def test_run_module(tmp_path, prefix):
    (tmp_path / "openai.py").write_text(SDK)
    package = tmp_path / "project"
    package.mkdir()
    (package / "__init__.py").write_text("")
    (package / "__main__.py").write_text("""
from openai import OpenAI
import tracemeter
client = tracemeter.instrument_openai(OpenAI())
client.responses.create(model='gpt-4o-mini')
""")
    result = launch(tmp_path, *prefix, "project")
    assert result.returncode == 0, result.stderr
    (call,) = spans(tmp_path)
    assert call["parent_span_id"] is None


def test_litellm_selection(tmp_path):
    (tmp_path / "openai.py").write_text(SDK)
    (tmp_path / "litellm.py").write_text("""
from openai import OpenAI
def completion(**kw):
    OpenAI().responses.create(**kw)
    return {'usage': {'prompt_tokens': 10, 'completion_tokens': 20}}
""")
    (tmp_path / "job.py").write_text("""
from litellm import completion
completion(model='gpt-4o-mini')
""")
    result = launch(tmp_path, "--provider", "litellm", "job.py")
    assert result.returncode == 0, result.stderr
    (call,) = spans(tmp_path)
    assert call["name"] == "litellm.chat"


def test_exit_code_and_error(tmp_path):
    (tmp_path / "job.py").write_text("raise SystemExit(7)")
    assert launch(tmp_path, "--name", "task", "job.py").returncode == 7
    (root,) = spans(tmp_path)
    assert root["status"] == "error"


def test_no_provider_required(tmp_path):
    (tmp_path / "job.py").write_text("print('hello')")
    result = launch(tmp_path, "job.py")
    assert result.returncode == 0 and result.stdout == "hello\n"
    assert not (tmp_path / "test.db").exists()
    assert launch(tmp_path, "missing.py").returncode == 2
    assert launch(tmp_path).returncode == 2


def test_open_checks_port_before_running(tmp_path):
    import socket

    pytest.importorskip("uvicorn")
    pytest.importorskip("fastapi")
    (tmp_path / "job.py").write_text("raise Exception('executed')")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        result = launch(tmp_path, "--open", "--port", str(sock.getsockname()[1]), "job.py")
    assert result.returncode == 1
    assert "--port 0" in result.stderr and "executed" not in result.stderr


def test_open_focus_and_propagate_failure(tmp_path, monkeypatch):
    pytest.importorskip("uvicorn")
    pytest.importorskip("fastapi")
    monkeypatch.setenv("BROWSER", f"{sys.executable} -c pass %s")
    (tmp_path / "job.py").write_text("""
import tracemeter as tm
with tm.span("step"):
    pass
raise SystemExit(17)
""")
    result = launch(tmp_path, "--open", "--port", "0", "job.py")
    assert result.returncode == 17
    child, root = spans(tmp_path)
    assert root["status"] == "error" and root["name"] == "job"
    assert child["parent_span_id"] == root["span_id"]
    assert "#traces?run=" + root["trace_id"] in result.stderr
    assert "tracemeter serve --open --trace " + root["trace_id"] in result.stderr
    assert "--db " in result.stderr and "test.db" in result.stderr
