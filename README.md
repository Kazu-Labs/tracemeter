# TraceMeter

[![CI](https://github.com/Kazu-Labs/tracemeter/actions/workflows/ci.yml/badge.svg)](https://github.com/Kazu-Labs/tracemeter/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/tracemeter.svg)](https://pypi.org/project/tracemeter/)

**Find expensive model calls, slow steps, and failed runs on your own machine.** TraceMeter records LLM pipelines in SQLite and serves a local dashboard. The core Python library has no required dependencies. You can also send traces from an existing OpenTelemetry SDK.

## Try the dashboard

Use Python 3.9+ in a virtual environment. No API key is required for the demo.

```sh
python -m pip install "tracemeter[server]>=0.3.0"
tracemeter demo
```

Open the address printed in your terminal (normally http://127.0.0.1:8765). The demo generates two weeks of sample runs in memory. It needs no API keys and makes no model calls. From a source checkout, install with `python -m pip install -e ".[server]"` instead.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/Kazu-Labs/tracemeter/v0.3.0/docs/dashboard-dark.png">
  <img alt="TraceMeter demo showing daily spending, costs by model, and recent traces" src="https://raw.githubusercontent.com/Kazu-Labs/tracemeter/v0.3.0/docs/dashboard-light.png">
</picture>

| Question | Where to look |
| --- | --- |
| Why did spending drop? | In **Overview**, switch between Cost and Traces. Select a model in the legend to see its runs. |
| What failed? | In **Traces**, choose Error. Open an agent run and expand the failed step to see its error and timing. |
| Did the model switch help? | Search for `rag_pipeline`. Select an older GPT-4o run, then a newer GPT-4o mini run. Choose **Compare** to see the change from the first selection to the second. Selections persist across pages and filters. |
| Which step costs the most? | In **Costs**, group by step. Switch to model or day for a different breakdown. |

The dashboard follows your device theme. Use the sun or moon button to save a preference in this browser. The book button opens the setup guide.

## Record your first run

Stop the demo with Ctrl+C. Run this Python example in the same environment.

```python
import tracemeter as tm

@tm.trace()
def prepare():
    return "Hello, TraceMeter!"

with tm.span("first_run"):
    print(prepare())
```

```sh
tracemeter serve
```

Open **first_run** to see both timed steps. A **trace** is one run, and a **span** is one step. Both `@tm.trace()` and `tm.span()` support async code. This example records timing only. To record costs, wrap your model client as shown below.

### Working with local data

- **Find the database.** Run `tracemeter where`. By default the SDK and server use `~/.tracemeter/traces.db`. Set `TRACEMETER_DB_PATH` in both processes to change it. Use **Refresh** after recording more runs.
- **Save sample data.** Run `tracemeter demo --no-serve --db sample.db` and reopen with `tracemeter serve --db sample.db`. Choose a new filename each time. The default in-memory demo discards data when stopped.
- **Read the totals.** A filter matches a whole trace if any step matches the name or model. Time ranges use the start of the trace. Charts group days in UTC, while the trace list and custom date inputs use your local time. **Export** includes every matching span across all pages.
- **Understand costs.** Estimates use reported token counts and the [bundled prices](src/tracemeter/pricing/prices.json). Unpriced calls are excluded. Check current provider rates before making billing decisions. Cached, batch, and tiered pricing may differ.
- **Keep traces private.** The dashboard and ingestion API have no authentication. Keep the default loopback binding. Review attributes and exception messages before sharing a database or export.

## Connect a model client

Install the extras you use. For example, run `python -m pip install "tracemeter[server,openai]"`. The example below makes a paid call and requires `OPENAI_API_KEY` in your environment.

```python
from openai import OpenAI
import tracemeter

client = tracemeter.instrument_openai(OpenAI())

with tracemeter.span("summarize_doc"):
    client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": "Summarize this in one sentence: ..."}],
    )
```

```
tracemeter serve
```

For Anthropic, install the `anthropic` extra and use `tm.instrument_anthropic(client)`. For LiteLLM, install `litellm` and call `tm.instrument_litellm(litellm)` once before using the module. These helpers instrument existing clients in place.

For streaming, consume the entire iterator so TraceMeter can finish the span. Request usage explicitly for OpenAI. Run this example inside an async function.

```python
from openai import AsyncOpenAI
import tracemeter

client = tracemeter.instrument_openai(AsyncOpenAI())

async with tracemeter.span("summarize_doc"):
    stream = await client.chat.completions.create(
        model="gpt-4o-mini", messages=[...], stream=True, stream_options={"include_usage": True}
    )
    async for chunk in stream:
        ...
```

## LangChain

Install `python -m pip install "tracemeter[langchain,server]" langchain-openai` for this example. Pass the callback handler to your chat model.

```python
from langchain_openai import ChatOpenAI
from tracemeter.integrations.langchain_wrap import TraceMeterCallbackHandler

llm = ChatOpenAI(model="gpt-4o-mini", callbacks=[TraceMeterCallbackHandler()])
llm.invoke("hello")
```

```
tracemeter serve
```

Requires `pip install "tracemeter[langchain]"`. Works with any provider LangChain supports (OpenAI, Anthropic, Bedrock, Vertex AI, etc.) — the underlying provider is inferred from the model integration and reported as `gen_ai.system`, falling back to `"langchain"` for integrations not yet recognized.

## LlamaIndex

Same idea, through LlamaIndex's own `CallbackManager`:

```python
from llama_index.core import Settings
from tracemeter.integrations.llamaindex_wrap import TraceMeterCallbackHandler

Settings.callback_manager.add_handler(TraceMeterCallbackHandler())
```

```
tracemeter serve
```

Requires `pip install "tracemeter[llamaindex]"` (Python 3.10+, matching `llama-index-core`'s own floor). Covers LLM and embedding calls across LlamaIndex's provider integrations; the underlying provider is inferred from the LLM class and reported as `gen_ai.system`, falling back to `"llamaindex"` for integrations not yet recognized.

## Using TraceMeter without its own SDK

Install `tracemeter[server,otlp]` for protobuf support. Run `tracemeter serve`, then configure your application’s OTLP/HTTP exporter.

```
OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf
OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:8765
```

Spans with `gen_ai.*` attributes get cost computed automatically on ingest, same as spans from TraceMeter's own SDK. Verified against a real `opentelemetry-sdk` + `opentelemetry-exporter-otlp-proto-http` export during development.

## Using TraceMeter with an AI coding assistant

If you're using Claude Code, Cursor, or another AI coding assistant and want it to add cost/latency tracing to your LLM calls, point it at this repo or paste something like:

> Add tracing with tracemeter (`pip install "tracemeter[all]"`, https://github.com/Kazu-Labs/tracemeter). Wrap the OpenAI/Anthropic client with `tracemeter.instrument_openai()` / `instrument_anthropic()`, wrap the pipeline in `with tracemeter.span("..."):`, and run `tracemeter serve` to see cost and latency locally.

The repo also includes [llms.txt](llms.txt), a machine-readable summary of the API surface for agents that check for it.

### MCP server

`pip install "tracemeter[mcp]"` (Python 3.10+) also gets you an MCP server, so an MCP-aware agent can query your trace/cost data directly as tools instead of only reading about the package. It exposes `list_traces`, `get_trace`, `cost_summary`, `compare_two_traces`, and `lookup_model_price`, all reading the same local SQLite store as `tracemeter serve`.

Add it to any MCP client's config (Claude Desktop's `claude_desktop_config.json`, Claude Code's `.mcp.json`, Cursor, etc.):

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

Or run it directly for testing: `tracemeter mcp` (talks stdio JSON-RPC; not meant to be run interactively). Add `--db /path/to/traces.db` to point it at a specific trace database.

## Contributing

Pricing table updates are the easiest and most valuable contribution — see `src/tracemeter/pricing/prices.json`. It's a plain JSON file: add a model, open a PR. See [CONTRIBUTING.md](CONTRIBUTING.md) for details and the dev setup.

```
pip install -e ".[dev,server,otlp]"
pytest
```

## License

[Apache 2.0](LICENSE). The dashboard bundles [Inter](src/tracemeter/server/static/inter-LICENSE.txt) under the SIL Open Font License.
