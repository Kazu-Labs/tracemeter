"""Tests instrumentation against fake clients shaped like the real SDKs,
so the test suite doesn't need `openai`/`anthropic` installed."""

from types import SimpleNamespace

from tracemeter.integrations.anthropic_wrap import instrument_anthropic
from tracemeter.integrations.litellm_wrap import instrument_litellm
from tracemeter.integrations.openai_wrap import instrument_openai
from tracemeter.storage.sqlite_store import SqliteStore
from tracemeter.tracer import Tracer


class FakeCompletions:
    def create(self, **kwargs):
        return SimpleNamespace(
            model="gpt-4o-mini",
            usage=SimpleNamespace(prompt_tokens=100, completion_tokens=50),
        )


class FakeOpenAIClient:
    def __init__(self):
        self.chat = SimpleNamespace(completions=FakeCompletions())


class FakeMessages:
    def create(self, **kwargs):
        return SimpleNamespace(
            model=kwargs.get("model"),
            usage=SimpleNamespace(input_tokens=200, output_tokens=80),
        )


class FakeAnthropicClient:
    def __init__(self):
        self.messages = FakeMessages()


def make_tracer(tmp_path):
    store = SqliteStore(tmp_path / "test.db")
    return Tracer(store=store), store


def test_instrument_openai_records_span_and_cost(tmp_path):
    tracer, store = make_tracer(tmp_path)
    client = FakeOpenAIClient()
    instrument_openai(client, tracer=tracer)

    response = client.chat.completions.create(model="gpt-4o-mini", messages=[])
    assert response.usage.prompt_tokens == 100

    traces = store.list_traces()
    assert len(traces) == 1
    spans = store.get_trace_spans(traces[0]["trace_id"])
    assert len(spans) == 1
    attrs = spans[0]["attributes"]
    assert attrs["gen_ai.system"] == "openai"
    assert attrs["gen_ai.request.model"] == "gpt-4o-mini"
    assert attrs["gen_ai.usage.input_tokens"] == 100
    assert attrs["gen_ai.usage.output_tokens"] == 50
    expected_cost = (100 / 1_000_000) * 0.15 + (50 / 1_000_000) * 0.60
    assert attrs["tracemeter.cost.usd"] == round(expected_cost, 8)


def test_instrument_openai_is_idempotent(tmp_path):
    tracer, store = make_tracer(tmp_path)
    client = FakeOpenAIClient()
    instrument_openai(client, tracer=tracer)
    instrument_openai(client, tracer=tracer)  # should not double-wrap

    client.chat.completions.create(model="gpt-4o-mini", messages=[])
    traces = store.list_traces()
    assert len(traces) == 1  # not double-recorded


def test_instrument_anthropic_records_span_and_cost(tmp_path):
    tracer, store = make_tracer(tmp_path)
    client = FakeAnthropicClient()
    instrument_anthropic(client, tracer=tracer)

    client.messages.create(model="claude-3-5-sonnet-20241022", messages=[])

    traces = store.list_traces()
    spans = store.get_trace_spans(traces[0]["trace_id"])
    attrs = spans[0]["attributes"]
    assert attrs["gen_ai.system"] == "anthropic"
    assert attrs["gen_ai.usage.input_tokens"] == 200
    assert attrs["gen_ai.usage.output_tokens"] == 80
    expected_cost = (200 / 1_000_000) * 3.00 + (80 / 1_000_000) * 15.00
    assert attrs["tracemeter.cost.usd"] == round(expected_cost, 8)


def test_instrument_openai_records_error(tmp_path):
    tracer, store = make_tracer(tmp_path)

    class FailingCompletions:
        def create(self, **kwargs):
            raise RuntimeError("rate limited")

    client = SimpleNamespace(chat=SimpleNamespace(completions=FailingCompletions()))
    instrument_openai(client, tracer=tracer)

    try:
        client.chat.completions.create(model="gpt-4o-mini", messages=[])
    except RuntimeError:
        pass

    traces = store.list_traces()
    spans = store.get_trace_spans(traces[0]["trace_id"])
    assert spans[0]["status"] == "error"
    assert "rate limited" in spans[0]["error_message"]


def test_instrument_litellm_records_span_and_cost(tmp_path):
    tracer, store = make_tracer(tmp_path)

    fake_litellm = SimpleNamespace(
        completion=lambda **kwargs: SimpleNamespace(
            model=kwargs.get("model"),
            usage={"prompt_tokens": 300, "completion_tokens": 120},
        )
    )
    instrument_litellm(fake_litellm, tracer=tracer)

    fake_litellm.completion(model="gpt-4o-mini", messages=[])

    traces = store.list_traces()
    spans = store.get_trace_spans(traces[0]["trace_id"])
    attrs = spans[0]["attributes"]
    assert attrs["gen_ai.system"] == "litellm"
    assert attrs["gen_ai.usage.input_tokens"] == 300
    assert attrs["gen_ai.usage.output_tokens"] == 120
    expected_cost = (300 / 1_000_000) * 0.15 + (120 / 1_000_000) * 0.60
    assert attrs["tracemeter.cost.usd"] == round(expected_cost, 8)


def test_instrument_openai_streaming(tmp_path):
    tracer, store = make_tracer(tmp_path)

    class StreamCompletions:
        def create(self, **kwargs):
            def gen():
                yield SimpleNamespace(choices=[], usage=None)
                yield SimpleNamespace(
                    choices=[],
                    usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
                )

            return gen()

    client = SimpleNamespace(chat=SimpleNamespace(completions=StreamCompletions()))
    instrument_openai(client, tracer=tracer)

    chunks = list(client.chat.completions.create(model="gpt-4o-mini", messages=[], stream=True))
    assert len(chunks) == 2

    traces = store.list_traces()
    spans = store.get_trace_spans(traces[0]["trace_id"])
    attrs = spans[0]["attributes"]
    assert attrs["gen_ai.usage.input_tokens"] == 10
    assert attrs["gen_ai.usage.output_tokens"] == 5
    assert "tracemeter.ttft_ms" in attrs


# AsyncOpenAI/AsyncAnthropic use the same wrapper against `async def` client
# methods -- covered separately since a coroutine function is instrumented
# through a different branch of instrument_create_method than a sync one.


async def test_instrument_openai_async_records_span_and_cost(tmp_path):
    tracer, store = make_tracer(tmp_path)

    class AsyncFakeCompletions:
        async def create(self, **kwargs):
            return SimpleNamespace(
                model="gpt-4o-mini",
                usage=SimpleNamespace(prompt_tokens=100, completion_tokens=50),
            )

    client = SimpleNamespace(chat=SimpleNamespace(completions=AsyncFakeCompletions()))
    instrument_openai(client, tracer=tracer)

    response = await client.chat.completions.create(model="gpt-4o-mini", messages=[])
    assert response.usage.prompt_tokens == 100

    traces = store.list_traces()
    assert len(traces) == 1
    attrs = store.get_trace_spans(traces[0]["trace_id"])[0]["attributes"]
    expected_cost = (100 / 1_000_000) * 0.15 + (50 / 1_000_000) * 0.60
    assert attrs["tracemeter.cost.usd"] == round(expected_cost, 8)


async def test_instrument_openai_async_records_error(tmp_path):
    tracer, store = make_tracer(tmp_path)

    class FailingAsyncCompletions:
        async def create(self, **kwargs):
            raise RuntimeError("rate limited")

    client = SimpleNamespace(chat=SimpleNamespace(completions=FailingAsyncCompletions()))
    instrument_openai(client, tracer=tracer)

    try:
        await client.chat.completions.create(model="gpt-4o-mini", messages=[])
    except RuntimeError:
        pass

    spans = store.get_trace_spans(store.list_traces()[0]["trace_id"])
    assert spans[0]["status"] == "error"
    assert "rate limited" in spans[0]["error_message"]


async def test_instrument_openai_async_streaming(tmp_path):
    """Regression test: AsyncOpenAI-style streaming returns an async
    iterator (`__anext__`/`StopAsyncIteration`), not a sync one -- the
    wrapper needs its own async iteration protocol rather than reusing the
    sync wrapper's `__next__`, which would raise TypeError against it."""
    tracer, store = make_tracer(tmp_path)

    class AsyncStreamCompletions:
        async def create(self, **kwargs):
            async def gen():
                yield SimpleNamespace(choices=[], usage=None)
                yield SimpleNamespace(
                    choices=[],
                    usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
                )

            return gen()

    client = SimpleNamespace(chat=SimpleNamespace(completions=AsyncStreamCompletions()))
    instrument_openai(client, tracer=tracer)

    stream = await client.chat.completions.create(model="gpt-4o-mini", messages=[], stream=True)
    chunks = [chunk async for chunk in stream]
    assert len(chunks) == 2

    traces = store.list_traces()
    attrs = store.get_trace_spans(traces[0]["trace_id"])[0]["attributes"]
    assert attrs["gen_ai.usage.input_tokens"] == 10
    assert attrs["gen_ai.usage.output_tokens"] == 5
    assert "tracemeter.ttft_ms" in attrs


async def test_instrument_anthropic_async_records_span_and_cost(tmp_path):
    tracer, store = make_tracer(tmp_path)

    class AsyncFakeMessages:
        async def create(self, **kwargs):
            return SimpleNamespace(
                model=kwargs.get("model"),
                usage=SimpleNamespace(input_tokens=200, output_tokens=80),
            )

    client = SimpleNamespace(messages=AsyncFakeMessages())
    instrument_anthropic(client, tracer=tracer)

    await client.messages.create(model="claude-3-5-sonnet-20241022", messages=[])

    attrs = store.get_trace_spans(store.list_traces()[0]["trace_id"])[0]["attributes"]
    assert attrs["gen_ai.usage.input_tokens"] == 200
    assert attrs["gen_ai.usage.output_tokens"] == 80


async def test_instrument_litellm_async_records_span_and_cost(tmp_path):
    tracer, store = make_tracer(tmp_path)

    async def acompletion(**kwargs):
        return SimpleNamespace(
            model=kwargs.get("model"),
            usage={"prompt_tokens": 300, "completion_tokens": 120},
        )

    fake_litellm = SimpleNamespace(
        completion=lambda **kwargs: None,
        acompletion=acompletion,
    )
    instrument_litellm(fake_litellm, tracer=tracer)

    await fake_litellm.acompletion(model="gpt-4o-mini", messages=[])

    attrs = store.get_trace_spans(store.list_traces()[0]["trace_id"])[0]["attributes"]
    assert attrs["gen_ai.system"] == "litellm"
    assert attrs["gen_ai.usage.input_tokens"] == 300
    assert attrs["gen_ai.usage.output_tokens"] == 120


def test_stream_combines_cumulative_anthropic_events(tmp_path):
    tracer, store = make_tracer(tmp_path)
    client = FakeAnthropicClient()
    client.messages.create = lambda **kwargs: iter(
        [
            SimpleNamespace(
                message=SimpleNamespace(usage=SimpleNamespace(input_tokens=500, output_tokens=1))
            ),
            SimpleNamespace(usage=SimpleNamespace(output_tokens=40)),
        ]
    )
    instrument_anthropic(client, tracer=tracer)
    list(client.messages.create(model="claude-haiku-4-5", stream=True))
    attrs = store.export_spans()[0]["attributes"]
    assert attrs["gen_ai.usage.input_tokens"] == 500
    assert attrs["gen_ai.usage.output_tokens"] == 40
    assert attrs["tracemeter.cost.usd"] > 0


def test_openai_reasoning_is_part_of_completion_total(tmp_path):
    tracer, store = make_tracer(tmp_path)
    client = FakeOpenAIClient()
    usage = SimpleNamespace(
        prompt_tokens=0,
        completion_tokens=100,
        completion_tokens_details=SimpleNamespace(reasoning_tokens=80),
    )
    client.chat.completions.create = lambda **kwargs: SimpleNamespace(usage=usage)
    instrument_openai(client, tracer=tracer)
    client.chat.completions.create(model="gpt-4o-mini")
    attrs = store.export_spans()[0]["attributes"]
    assert attrs["tracemeter.usage.reasoning_tokens"] == 80
    assert attrs["tracemeter.cost.usd"] == 0.00006


def test_missing_usage_is_unpriced(tmp_path):
    tracer, store = make_tracer(tmp_path)
    client = FakeOpenAIClient()
    client.chat.completions.create = lambda **kwargs: iter([SimpleNamespace(usage=None)])
    instrument_openai(client, tracer=tracer)
    list(client.chat.completions.create(model="gpt-4o-mini", stream=True))
    attrs = store.export_spans()[0]["attributes"]
    assert attrs["tracemeter.cost.unknown"] is True
    assert "tracemeter.cost.usd" not in attrs


async def test_async_sdk_method_with_sync_argument_validator(tmp_path):
    import functools

    tracer, store = make_tracer(tmp_path)

    async def create(**kwargs):
        assert tracer.current_span() is not None
        return SimpleNamespace(usage=SimpleNamespace(prompt_tokens=40, completion_tokens=5))

    @functools.wraps(create)
    def validate(**kwargs):
        assert "messages" in kwargs
        return create(**kwargs)

    client = FakeOpenAIClient()
    client.chat.completions.create = validate
    instrument_openai(client, tracer=tracer)
    await client.chat.completions.create(model="gpt-4o-mini", messages=[])
    assert store.stats()["tokens"] == 45
    assert store.stats()["total_cost_usd"] > 0
    assert tracer.current_span() is None


def _response(status="completed"):
    return SimpleNamespace(
        status=status,
        model="gpt-4o-mini-2024-07-18",
        usage=SimpleNamespace(
            input_tokens=100, output_tokens=50,
            output_tokens_details=SimpleNamespace(reasoning_tokens=12),
        ),
    )


def test_openai_responses_usage_and_privacy(tmp_path):
    tracer, store = make_tracer(tmp_path)
    result = _response()
    client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kw: result))
    for _ in range(2):
        assert instrument_openai(client, tracer) is client
    assert client.responses.create(model="gpt-4o-mini", input="secret", max_output_tokens=75) is result
    span, = store.export_spans()
    assert span["name"] == "openai.responses"
    assert "secret" not in str(span)
    attrs = span["attributes"]
    assert attrs["gen_ai.response.model"] == result.model
    assert attrs["gen_ai.request.max_tokens"] == 75
    assert attrs["tracemeter.usage.reasoning_tokens"] == 12
    assert attrs["tracemeter.cost.usd"] == 0.000045
    assert attrs["openai.response.status"] == "completed"


def test_responses_failed_without_usage(tmp_path):
    tracer, store = make_tracer(tmp_path)
    result = SimpleNamespace(status="failed", error="private")
    client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kw: result))
    instrument_openai(client, tracer).responses.create(model="gpt-4o")
    span, = store.export_spans()
    assert span["status"] == "error"
    assert "private" not in str(span)
    assert span["attributes"]["tracemeter.cost.unknown"]


def _events():
    yield SimpleNamespace(type="response.created", response=_response("in_progress"))
    yield SimpleNamespace(type="response.output_text.delta", delta="OK")
    yield SimpleNamespace(type="response.completed", response=_response())


def test_responses_stream_lifecycle(tmp_path):
    tracer, store = make_tracer(tmp_path)
    client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kw: _events()))
    instrument_openai(client, tracer)
    with client.responses.create(model="gpt-4o-mini", stream=True) as stream:
        assert next(stream).type == "response.created"
        assert "tracemeter.ttft_ms" not in tracer.current_span().attributes
        assert next(stream).delta == "OK"
        assert "tracemeter.ttft_ms" in tracer.current_span().attributes
        assert list(stream)[0].type == "response.completed"
    span, = store.export_spans()
    assert span["attributes"]["tracemeter.cost.usd"] == 0.000045
    assert tracer.current_span() is None


def test_responses_early_close(tmp_path):
    tracer, store = make_tracer(tmp_path)
    client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kw: _events()))
    with instrument_openai(client, tracer).responses.create(model="gpt-4o", stream=True) as stream:
        next(stream)
    assert tracer.current_span() is None
    span, = store.export_spans()
    assert span["attributes"]["tracemeter.cost.unknown"]
    assert "tracemeter.ttft_ms" not in span["attributes"]


async def test_async_responses(tmp_path):
    tracer, store = make_tracer(tmp_path)

    async def chunks():
        for event in _events():
            yield event

    async def create(**kwargs):
        return chunks() if kwargs.get("stream") else _response()

    client = SimpleNamespace(responses=SimpleNamespace(create=create))
    instrument_openai(client, tracer)
    assert (await client.responses.create(model="gpt-4o-mini")).status == "completed"
    async with await client.responses.create(model="gpt-4o-mini", stream=True) as stream:
        assert len([chunk async for chunk in stream]) == 3
    assert tracer.current_span() is None
    spans = store.export_spans()
    assert len(spans) == 2
    for span in spans:
        assert span["attributes"]["tracemeter.cost.usd"] == 0.000045


def test_responses_nested_dictionary_event(tmp_path):
    tracer, store = make_tracer(tmp_path)
    event = SimpleNamespace(type="response.completed", response={
        "model": "gpt-4o-mini",
        "status": "completed",
        "usage": {
            "input_tokens": 100, "output_tokens": 50,
            "output_tokens_details": {"reasoning_tokens": 2},
        },
    })
    client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kw: iter([event])))
    stream = instrument_openai(client, tracer).responses.create(model="alias", stream=True)
    assert list(stream) == [event]
    span, = store.export_spans()
    attrs = span["attributes"]
    assert attrs["openai.response.status"] == "completed"
    assert attrs["tracemeter.cost.usd"] == 0.000045
    assert attrs["tracemeter.usage.reasoning_tokens"] == 2
