import time

from tracemeter.storage.sqlite_store import SqliteStore
from tracemeter.tracer import Tracer


def make_tracer(tmp_path):
    store = SqliteStore(tmp_path / "test.db")
    return Tracer(store=store), store


def test_span_records_basic_fields(tmp_path):
    tracer, store = make_tracer(tmp_path)
    with tracer.span("root") as s:
        time.sleep(0.01)
        s.set_attribute("gen_ai.request.model", "gpt-4o")

    row = store.get_span(s.span_id)
    assert row is not None
    assert row["name"] == "root"
    assert row["parent_span_id"] is None
    assert row["attributes"]["gen_ai.request.model"] == "gpt-4o"
    assert row["attributes"]["tracemeter.latency_ms"] >= 10


def test_nested_spans_share_trace_id(tmp_path):
    tracer, store = make_tracer(tmp_path)
    with tracer.span("parent") as parent:
        with tracer.span("child") as child:
            pass

    assert child.trace_id == parent.trace_id
    assert child.parent_span_id == parent.span_id

    spans = store.get_trace_spans(parent.trace_id)
    assert {s["name"] for s in spans} == {"parent", "child"}


def test_span_records_exception(tmp_path):
    tracer, store = make_tracer(tmp_path)
    try:
        with tracer.span("failing") as s:
            raise ValueError("boom")
    except ValueError:
        pass

    row = store.get_span(s.span_id)
    assert row["status"] == "error"
    assert "boom" in row["error_message"]


def test_trace_decorator(tmp_path):
    tracer, store = make_tracer(tmp_path)

    @tracer.trace("my_step")
    def step(x):
        return x + 1

    assert step(1) == 2

    traces = store.list_traces()
    assert len(traces) == 1
    assert traces[0]["name"] == "my_step"


async def test_span_supports_async_with(tmp_path):
    tracer, store = make_tracer(tmp_path)

    async with tracer.span("root") as s:
        s.set_attribute("gen_ai.request.model", "gpt-4o")

    row = store.get_span(s.span_id)
    assert row is not None
    assert row["status"] == "ok"


async def test_span_async_with_records_exception(tmp_path):
    tracer, store = make_tracer(tmp_path)

    try:
        async with tracer.span("failing") as s:
            raise ValueError("boom")
    except ValueError:
        pass

    row = store.get_span(s.span_id)
    assert row["status"] == "error"
    assert "boom" in row["error_message"]


async def test_async_decorators_cover_await_and_exceptions(tmp_path, monkeypatch):
    import asyncio
    import pytest
    import tracemeter

    tracer, store = make_tracer(tmp_path)
    monkeypatch.setattr(tracemeter.tracer, "_default_tracer", tracer)

    @tracemeter.trace()
    async def run():
        await asyncio.sleep(0)
        await step()

    @tracer.trace("child")
    async def step():
        raise ValueError("async failure")

    with pytest.raises(ValueError, match="async failure"):
        await run()
    (trace,) = store.list_traces()
    assert trace["name"] == "run"
    assert trace["error_count"] == 2
    assert tracer.current_span() is None


def test_failed_write_does_not_leak_context(tmp_path, monkeypatch):
    import pytest

    tracer, store = make_tracer(tmp_path)

    def fail(span):
        raise OSError("disk full")

    monkeypatch.setattr(store, "write_span", fail)
    with pytest.raises(OSError):
        with tracer.span("first") as first:
            pass
    assert tracer.current_span() is None
    monkeypatch.undo()
    with tracer.span("second") as second:
        assert second.trace_id != first.trace_id
