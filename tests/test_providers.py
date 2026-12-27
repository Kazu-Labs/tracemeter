from types import SimpleNamespace as Obj

import pytest

import tracemeter as tm
from tracemeter.storage.sqlite_store import SqliteStore


@pytest.fixture
def capture(tmp_path):
    store = SqliteStore(tmp_path / "db")

    def attrs():
        traces = store.list_traces()
        assert len(traces) == 1
        return store.get_trace_spans(traces[0]["trace_id"])[0]["attributes"]

    yield tm.Tracer(store), attrs
    store.close()


@pytest.mark.asyncio
async def test_gemini_async_stream_cumulative_usage(capture):
    tracer, attrs = capture

    async def stream(**kwargs):
        async def chunks():
            for n in (5, 10):
                yield Obj(
                    usage_metadata=Obj(
                        prompt_token_count=100,
                        candidates_token_count=n,
                        thoughts_token_count=5,
                        cached_content_token_count=20,
                    )
                )

        return chunks()

    client = Obj(aio=Obj(models=Obj(generate_content_stream=stream)))
    tm.instrument_gemini(client, tracer)
    tm.instrument_gemini(client, tracer)
    chunks = await client.aio.models.generate_content_stream(model="models/gemini-2.5-pro")
    assert len([item async for item in chunks]) == 2
    data = attrs()
    assert data["gen_ai.usage.output_tokens"] == 15
    assert data["tracemeter.cost.usd"] == 0.0002525


def test_openrouter_reported_cost(capture):
    tracer, attrs = capture
    usage = Obj(prompt_tokens=70, completion_tokens=20, cost=0.002)
    client = Obj(chat=Obj(completions=Obj(create=lambda **kw: Obj(usage=usage))))
    tm.instrument_openrouter(client, tracer).chat.completions.create(
        model="custom/model", messages=["private"]
    )
    assert attrs()["tracemeter.cost.usd"] == 0.002
    assert attrs()["tracemeter.price.source"] == "provider"
    assert "private" not in str(attrs())


def test_ollama_stream_preserves_unknown_price(capture):
    tracer, attrs = capture
    client = Obj(chat=lambda *args, **kw: iter([{}, dict(prompt_eval_count=11, eval_count=3)]))
    list(tm.instrument_ollama(client, tracer).chat("gpt-4o", stream=True))
    data = attrs()
    assert data["gen_ai.usage.input_tokens"] == 11
    assert data["tracemeter.cost.unknown"]


def test_bedrock_cache_reads(capture):
    tracer, attrs = capture
    client = Obj(
        converse=lambda **kw: dict(
            usage=dict(inputTokens=50, outputTokens=20, cacheReadInputTokens=100)
        )
    )
    tm.instrument_bedrock(client, tracer).converse(
        modelId="us.anthropic.claude-sonnet-4-5-20250929-v1:0"
    )
    data = attrs()
    assert data["gen_ai.usage.input_tokens"] == 150
    assert data["tracemeter.cost.usd"] == 0.000528


def test_anthropic_cache_writes(capture):
    tracer, attrs = capture
    usage = Obj(
        input_tokens=50,
        output_tokens=10,
        cache_creation_input_tokens=100,
        cache_creation=Obj(ephemeral_1h_input_tokens=20),
    )
    client = Obj(messages=Obj(create=lambda **kw: Obj(usage=usage)))
    tm.instrument_anthropic(client, tracer).messages.create(model="claude-haiku-4-5")
    assert attrs()["gen_ai.usage.input_tokens"] == 150
    assert attrs()["tracemeter.cost.usd"] == 0.00024
