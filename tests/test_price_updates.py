import io
import json
import os
import threading
import time

import pytest

from tracemeter.cli import build_parser
from tracemeter.pricing import updates
from tracemeter.pricing.engine import PricingEngine


def feed(price=0.000003):
    models = {}
    for provider in ("openai", "anthropic"):
        for index in range(8):
            models[f"{provider}-{index}"] = {
                "litellm_provider": provider,
                "mode": "chat",
                "input_cost_per_token": price,
                "output_cost_per_token": 0.00001,
            }
    models["gpt-4o-mini"] = models["openai-0"]
    return models


def command(action):
    args = build_parser().parse_args(["prices", action])
    return args.func(args)


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.delenv("TRACEMETER_PRICING_PATH", raising=False)
    monkeypatch.setattr(updates, "directory", lambda: tmp_path)
    monkeypatch.setattr(updates, "_retry_after", 0)
    monkeypatch.setattr(
        updates, "urlopen", lambda *a, **kw: io.BytesIO(json.dumps(feed()).encode())
    )
    return tmp_path / "prices.json"


def test_enabled_cache_and_offline_fallback(cache, monkeypatch, capsys):
    engine = PricingEngine()
    assert engine.compute_cost("openai-1", 1000) is None
    assert not cache.exists()
    assert command("enable") == 0
    assert command("status") == 0
    assert "17 models" in capsys.readouterr().out
    assert engine.compute_cost("openai-1", 1000, 1000) == 0.013
    assert engine.compute_cost("gpt-4o-mini", 1_000_000) == 3
    assert engine.compute_cost("gpt-4o", 1_000_000) == 2.5
    assert engine.compute_cost("not-listed", 1000) is None

    def offline(*args, **kwargs):
        raise OSError("unreachable")

    monkeypatch.setattr(updates, "urlopen", offline)
    assert command("refresh") == 1
    assert engine.compute_cost("openai-1", 1000) == 0.003
    assert command("disable") == 0
    assert engine.compute_cost("gpt-4o-mini", 1_000_000) == 0.15


def test_missing_or_corrupt_data(cache, monkeypatch):
    monkeypatch.setattr(updates, "urlopen", lambda *a, **kw: io.BytesIO(b"{}"))
    assert command("enable") == 1
    assert not cache.exists()
    assert not (cache.parent / "enabled").exists()
    cache.write_text("truncated")
    assert updates.cached(cache) == {}


@pytest.mark.parametrize("amount", [None, True, -1, float("nan"), float("inf"), "0.12", 500])
def test_bad_rates_are_rejected(amount):
    with pytest.raises(ValueError):
        updates.parse_feed(json.dumps(feed(amount)).encode())


def test_unrelated_models_are_ignored():
    data = feed()
    data["unrelated"] = dict(data["openai-1"], litellm_provider="azure")
    data["image"] = dict(data["openai-1"], mode="image_generation")
    data["text-embedding-3-small"] = dict(
        data["openai-1"], mode="embedding", output_cost_per_token=0.0
    )
    parsed = updates.parse_feed(json.dumps(data).encode())
    assert "unrelated" not in parsed["openai"]
    assert "image" not in parsed["openai"]
    assert parsed["openai"]["text-embedding-3-small"]["output"] == 0


def test_partial_update_preserves_cache(cache, monkeypatch):
    assert command("enable") == 0
    before = cache.read_bytes()
    data = feed()
    for i in range(3):
        del data[f"openai-{i}"]
    monkeypatch.setattr(updates, "urlopen", lambda *a, **kw: io.BytesIO(json.dumps(data).encode()))
    assert command("refresh") == 1
    assert cache.read_bytes() == before


def test_custom_table_takes_priority(cache, monkeypatch):
    assert command("enable") == 0
    custom = cache.parent / "custom.json"
    custom.write_text('{"models":{"openai":{"custom":{"input":1,"output":2}}}}')
    monkeypatch.setenv("TRACEMETER_PRICING_PATH", str(custom))
    engine = PricingEngine()
    assert engine.compute_cost("custom", 1_000_000) == 1
    assert engine.compute_cost("openai-1", 1000) is None


def test_refresh_is_nonblocking_and_loaded_by_running_engine(cache, monkeypatch):
    assert command("enable") == 0
    engine = PricingEngine()
    started = threading.Event()
    finish = threading.Event()
    calls = []

    def download(url, timeout):
        calls.append(url)
        started.set()
        assert finish.wait(5)
        return io.BytesIO(json.dumps(feed(0.000005)).encode())

    monkeypatch.setattr(updates, "urlopen", download)
    assert engine.compute_cost("openai-1", 1000) == 0.003
    assert not calls
    yesterday = time.time() - 86401
    os.utime(cache, (yesterday, yesterday))
    try:
        assert engine.compute_cost("openai-1", 1000) == 0.003
        assert started.wait(2)
        assert engine.compute_cost("openai-1", 1000) == 0.003
    finally:
        finish.set()
    assert updates._lock.acquire(timeout=2)
    updates._lock.release()
    assert calls == [updates.FEED]
    assert engine.compute_cost("openai-1", 1000) == 0.005


def test_archived_feed_is_available_offline(cache, monkeypatch, capsys):
    assert command("enable") == 0
    table = json.loads(cache.read_text())
    table["as_of"] = "2022-01-01"
    cache.write_text(json.dumps(table))
    monkeypatch.setattr(
        updates, "urlopen", lambda *a, **kw: io.BytesIO(json.dumps(feed(0.000005)).encode())
    )
    assert command("refresh") == 0
    assert command("history") == 0
    assert "archived 2022-01-01" in capsys.readouterr().out
    monkeypatch.setattr(updates, "active_prices", lambda: pytest.fail("unexpected refresh"))
    assert PricingEngine().quote("openai-1", 1000, as_of="2022-04-01") == dict(
        usd=0.003, source="feed", as_of="2022-01-01"
    )
