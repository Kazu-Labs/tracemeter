# TraceMeter integrations

[Start with the local demo](../README.md#try-the-dashboard) or connect an existing application below. Use the same Python environment and database for your app and `tracemeter serve`. The dashboard updates as completed steps arrive. Model requests use your provider account and may incur charges.

## Run without code changes

Follow the [pip quickstart](../README.md#tracemeter) in the same environment as your Python application. From a checkout, use `python -m pip install .`. Check your version with `python -m tracemeter --version`. The live dashboard commands below require 0.9.0 or later. Your application still needs its usual SDKs and credentials. TraceMeter uses the Python interpreter from this environment.

| Existing command | With tracing |
| --- | --- |
| `python app.py --limit 5` | `tracemeter run --open app.py --limit 5` |
| `python -m jobs.evaluate` | `tracemeter run -m jobs.evaluate` |
| `python batch.py` | `tracemeter run --db batch.db --name batch -- python batch.py` |
| `python router.py` using LiteLLM | `tracemeter run --provider litellm router.py` |

- **Live dashboard.** `--open` starts a loopback server before running the program, adds a root named after the script or module unless you specify `--name`, and prints a local link. From 0.10.0, the launcher automatically selects a free port if 8765 is busy. Use `--port 0` to request a free port explicitly. After success the server stays up until Ctrl+C. A failing command exits immediately with its original status. Copy the printed command to reopen the exact failed trace, or use `tracemeter serve --open --last-error` with the same project or database.
- **What gets traced.** The default wraps new OpenAI and Anthropic clients when the SDK is imported. It covers Chat Completions, Responses, embeddings and Anthropic Messages through their supported `create` methods. Async and streaming calls use the same wrappers as manual instrumentation. Use `--provider openai` or `--provider anthropic` to narrow collection.
- **LiteLLM.** Select `--provider litellm` to trace `completion` and `acompletion` at the router. This disables automatic wrapping of the underlying SDK clients to avoid double counting.
- **Grouping.** By default, each standalone model call appears as a separate trace. Use `--name` for a finite job to group calls under one timed root. That root includes startup and other Python work. Existing explicit spans keep their nesting.
- **Scope.** Pass launcher options before your script. The launcher forwards script arguments and exit codes. It only instruments this Python process. It does not install startup files, change the source, instrument subprocesses or intercept raw HTTP. For worker pools, start each worker through the launcher or use the Python SDK inside the worker.
- **Data.** `--db` sets `TRACEMETER_DB_PATH` for the launched command. Open the same file with `tracemeter serve --db batch.db`. Exceptions can include sensitive details. Review raw exports before sharing.

[Try the offline example](../README.md#trace-an-existing-python-script) with a simulated OpenAI response.

## Node.js and Vercel AI SDK

The Python installation includes a matching Node.js SDK with TypeScript declarations. Launch `tracemeter`, choose **Trace my application → Node.js** and download the package into your app folder. Use `npm install ./tracemeter-node.tgz` in that folder. Copy the displayed endpoint, including the path after the port. The [Node.js guide](../sdk/js/README.md) covers manual calls, async functions and Vercel streaming.

## Additional clients

Use one adapter per request. The flags below work with `tracemeter run --open --provider PROVIDER app.py`. To instrument existing clients in code, use `import tracemeter as tm` and call the corresponding wrapper once before the first request.

| Provider | Install alongside TraceMeter | Manual wrapper | Coverage |
| --- | --- | --- | --- |
| `gemini` | `google-genai` on Python 3.10+ | `tm.instrument_gemini(client)` | Sync and async `client.models` generation including streams. Thought tokens count toward output. |
| `openrouter` | `openai>=1.66.0` | `tm.instrument_openrouter(client)` | Configure the OpenRouter endpoint yourself. The OpenAI wrapper detects `openrouter.ai`. Reported `usage.cost` takes precedence. |
| `ollama` | `ollama>=0.4` | `tm.instrument_ollama(client)` | Sync and async chat and generate with streaming. Set `stream=True` by keyword. Local compute stays unpriced until configured. |
| `bedrock` | `boto3>=1.34.116` | `tm.instrument_bedrock(runtime)` | Bedrock Runtime `converse`. Streaming and raw `invoke_model` are outside this adapter. |

Consume streams to completion to record final usage. The adapters leave client credentials, destinations and provider settings to your application. See [pricing coverage](pricing.md) and the [Node.js and Vercel guide](../sdk/js/README.md).

## Anthropic

Install `python -m pip install "tracemeter[anthropic]"` and set `ANTHROPIC_API_KEY` in your environment.

```python
from anthropic import Anthropic
import tracemeter as tm

client = tm.instrument_anthropic(Anthropic())
with tm.span("greeting"):
    result = client.messages.create(
        model="claude-haiku-4-5",
        max_tokens=32,
        messages=[{"role": "user", "content": "Say hello in Italian."}],
    )
print(result.content[0].text)
```

The wrapper supports `messages.create` on both `Anthropic` and `AsyncAnthropic`.

## OpenAI streaming

After the [quickstart](../README.md#tracemeter), install `python -m pip install "openai>=1.66.0"` and set `OPENAI_API_KEY`. Wrap an `OpenAI` or `AsyncOpenAI` client once to trace Responses, Chat Completions, and embeddings.

### Responses

The [quickstart](../README.md#connect-your-model-client) shows a single response. To stream text, use `responses.create(stream=True)`. Time to first token runs from the start of the request to the first generated delta. The final response supplies the usage. Reasoning tokens are included in the output total and counted once.

```python
from openai import OpenAI
import tracemeter as tm

client = tm.instrument_openai(OpenAI())
with client.responses.create(model="gpt-4o-mini", input="Name three trees.", stream=True) as stream:
    for event in stream:
        if event.type == "response.output_text.delta":
            print(event.delta, end="")
```

If you stop early, close the stream or use its context manager as shown. Missing usage is marked unpriced. For a background request, TraceMeter records the initial response only.

### Chat Completions

Request usage explicitly for streaming. Consume the entire stream so TraceMeter can record the final usage event.

```python
import asyncio
from openai import AsyncOpenAI
import tracemeter as tm

async def main():
    async with AsyncOpenAI() as client:
        tm.instrument_openai(client)
        async with tm.span("streaming_reply"):
            stream = await client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": "Name three trees."}],
                stream=True,
                stream_options={"include_usage": True},
            )
            async for chunk in stream:
                if chunk.choices:
                    print(chunk.choices[0].delta.content or "", end="")

asyncio.run(main())
```

## LiteLLM

Install `python -m pip install "tracemeter" litellm`. Call the helper once before using `litellm.completion` or `litellm.acompletion`. This example uses `OPENAI_API_KEY`.

```python
import litellm
import tracemeter as tm

tm.instrument_litellm(litellm)
litellm.completion(model="gpt-4o-mini", messages=[{"role": "user", "content": "Hello"}])
```

## LangChain

Install `python -m pip install "tracemeter[langchain]" langchain-openai`. This example uses `OPENAI_API_KEY`. For another provider, attach the handler to its chat model.

```python
from langchain_openai import ChatOpenAI
from tracemeter.integrations.langchain_wrap import TraceMeterCallbackHandler

llm = ChatOpenAI(model="gpt-4o-mini", callbacks=[TraceMeterCallbackHandler()])
llm.invoke("Hello")
```

## LlamaIndex

Install `python -m pip install "tracemeter[llamaindex]"` on Python 3.10+. Register the handler before constructing your existing LLM or embedding pipeline, then run that pipeline.

```python
from llama_index.core import Settings
from tracemeter.integrations.llamaindex_wrap import TraceMeterCallbackHandler

Settings.callback_manager.add_handler(TraceMeterCallbackHandler())
```

## OpenTelemetry

Install `python -m pip install "tracemeter[otlp]"` and run `tracemeter serve`. For an app with a configured OTLP/HTTP exporter, set the following environment variables before launching the app.

```sh
export OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf
export OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:8765
```

The traces endpoint accepts protobuf and JSON at `POST /v1/traces`. If you use the trace-specific variable `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`, include the full `/v1/traces` path. Provide `gen_ai.request.model` or `gen_ai.response.model` and token usage attributes such as `gen_ai.usage.input_tokens` and `gen_ai.usage.output_tokens` to estimate costs.

## MCP

Install `python -m pip install "tracemeter[mcp]"` on Python 3.10+. Add the following to your MCP client's server configuration. Use an absolute path to the TraceMeter executable if the client runs outside your virtual environment.

```json
{
  "mcpServers": {
    "tracemeter": {
      "command": "tracemeter",
      "args": ["mcp"]
    }
  }
}
```

The client starts the server over stdio. It can call `list_traces`, `get_trace`, `cost_summary`, `compare_two_traces`, and `lookup_model_price`. To choose a database, use `["mcp", "--db", "/path/to/traces.db"]`. Only connect trusted clients because trace attributes can contain sensitive information.

## How to interpret recommendations

Insights uses the active filters. Each suggestion is a reason to investigate. It does not prove that calls are redundant or that a code change caused a regression.

- **Model alternatives** reprice measured generation tokens with a lower-cost candidate from the same provider. Only calls with recorded cost and both token counts qualify. Check feature support, latency and output quality.
- **Repeated steps** show the costliest group of at least three priced calls in a single run with the same step and model. Prompts are never compared.
- **Large inputs** flag 8,000 or more input tokens, or at least 1,000 and twice the median over five or more calls for the same pipeline and model.
- **Cost spikes** compare the latest fully priced run to the previous five for the same pipeline. All six must be fully priced. The threshold is twice the previous median.
- **Recent regressions** compare the two most recent equal batches of 3 to 50 runs per pipeline. Insights flags increases of at least 20% in average cost or P95 latency, or 10 percentage points in error rate. It highlights the pipeline with the most triggered metrics. For a repeatable comparison use `tracemeter compare` with a reference database.
