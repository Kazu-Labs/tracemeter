"""Preflight should never initialize a trace file or contact a provider."""

import json

import pytest

from tracemeter import __version__
from tracemeter.cli import build_parser
from tracemeter.storage.sqlite_store import SqliteStore


def check(path, capsys, status=0):
    args = build_parser().parse_args(["doctor", "--db", str(path), "--json"])
    assert args.func(args) == status
    return {row["name"]: row for row in json.loads(capsys.readouterr().out)}


def test_offline_diagnostics(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("tracemeter.doctor.find_spec", lambda name: None)
    monkeypatch.setattr("tracemeter.pricing.updates.active_prices", lambda: pytest.fail("network"))
    path = tmp_path / "new" / "data.db"
    data = check(path, capsys)
    assert not path.parent.exists()
    assert __version__ in data["TraceMeter"]["message"]
    assert data["Python"]["status"] == "ok"
    assert "pip install openai" in data["SDKs"]["fix"]
    assert f"tracemeter[server]=={__version__}" in data["Dashboard"]["fix"]
    assert data["Pricing"]["status"] == "ok"
    assert data["Database"]["status"] == "ok"


def test_check_existing_db_and_bad_prices(tmp_path, monkeypatch, capsys):
    path = tmp_path / "data.db"
    SqliteStore(path).close()
    before = path.read_bytes()
    prices = tmp_path / "custom.json"
    prices.write_text('{"models":{"local":{"bad":{"input":-1,"output":1}}}}')
    monkeypatch.setenv("TRACEMETER_PRICING_PATH", str(prices))
    data = check(path, capsys, 1)
    assert "TRACEMETER_PRICING_PATH" in data["Pricing"]["fix"]
    assert data["Database"]["status"] == "ok"
    assert path.read_bytes() == before


def test_diagnose_bad_database(tmp_path, capsys):
    path = tmp_path / "invalid.db"
    path.write_text("not sqlite")
    data = check(path, capsys, 1)
    assert data["Database"]["status"] == "error"
    assert path.read_text() == "not sqlite"
