# TraceMeter

[![CI](https://github.com/Kazu-Labs/tracemeter/actions/workflows/ci.yml/badge.svg)](https://github.com/Kazu-Labs/tracemeter/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/tracemeter.svg)](https://pypi.org/project/tracemeter/)

**See which model calls cost the most, where your pipeline slows down, and why a run failed.** TraceMeter records traces in local SQLite and serves a dashboard on your machine. You can start without a collector, account, or API key.

[Try the demo](#try-the-dashboard) · [Record a run](#record-your-first-run) · [Connect your client](#connect-your-model-client) · [Update prices](#automatic-pricing-updates) · [Troubleshooting](#troubleshooting)

![TraceMeter compares two sample runs of the same pipeline. The GPT-4o mini run cost 93% less and finished 982 ms sooner than the GPT-4o run.](https://raw.githubusercontent.com/Kazu-Labs/tracemeter/main/docs/tracemeter-demo.gif)

[Download the demo (MP4, 22 seconds)](https://github.com/Kazu-Labs/tracemeter/raw/refs/heads/main/docs/tracemeter-demo.mp4) · [Light mode](https://raw.githubusercontent.com/Kazu-Labs/tracemeter/v0.3.1/docs/dashboard-light.png) · [Dark mode](https://raw.githubusercontent.com/Kazu-Labs/tracemeter/v0.3.1/docs/dashboard-dark.png)

## Try the dashboard

Use Python 3.9+ in a virtual environment. The same install command upgrades an existing dashboard.

```sh
python -m pip install --upgrade "tracemeter[server]>=0.3.1"
tracemeter demo
```

Open the URL printed in your terminal, usually [http://127.0.0.1:8765](http://127.0.0.1:8765). The demo generates two weeks of synthetic runs in memory and makes no model calls.

**Recreate the comparison in the video**

1. Under **Cost by model**, select **gpt-4o**. Check the box beside the first `rag_pipeline` run.
2. Switch the model filter to **gpt-4o-mini**. Check the first `rag_pipeline` run in the new results.
3. Click **Compare**. The last column shows how much each step's cost and latency changed.

| Question | Try this in the demo |
| --- | --- |
| Why did spending drop? | On **Overview**, switch between Cost and Traces. Select a model in the legend to see its runs. |
| What failed? | In **Traces**, choose Error. Open an agent run and expand the failed step to inspect the error. |
| Which step costs the most? | In **Costs**, choose By step. Switch to model or day for a different breakdown. |

## Record your first run

Stop the demo with Ctrl+C. Save this as `first_run.py` in your project. A **trace** is one run. Each timed step is a **span**.

```python
import tracemeter as tm

@tm.trace()
def prepare():
    return "Hello, TraceMeter!"

with tm.span("first_run"):
    print(prepare())
```

Run both commands in the same environment.

```sh
python first_run.py
tracemeter serve
```

Open **first_run** and expand **prepare** to see the timing and span attributes. This example has no model calls, so zero cost is expected. Both the decorator and context manager support async Python.

## Connect your model client

For OpenAI, install `python -m pip install "tracemeter[server,openai]"` and set `OPENAI_API_KEY` in your environment. This example makes a paid request. If you already have a client, wrap it once before calling it.

```python
from openai import OpenAI
import tracemeter as tm

client = tm.instrument_openai(OpenAI())
with tm.span("summarize_doc"):
    result = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": "Summarize in five words: The train arrived early."}],
    )
print(result.choices[0].message.content)
```

Refresh the dashboard and open **summarize_doc** for token counts, latency, and estimated cost. The OpenAI wrapper covers Chat Completions and embeddings. The Responses API is currently outside its scope.

| Integration | How to start |
| --- | --- |
| Anthropic | Install `tracemeter[server,anthropic]` and wrap your client with `tm.instrument_anthropic(client)`. |
| LiteLLM | Install `litellm` and `tracemeter[server]`, then call `tm.instrument_litellm(litellm)`. |
| LangChain or LlamaIndex | Add a callback handler to the framework you already use. |
| OpenTelemetry | Send OTLP/HTTP traces to `http://127.0.0.1:8765/v1/traces`. |
| MCP | Run `tracemeter mcp` from an MCP client to query your local traces. |

[Integration examples and setup instructions](https://github.com/Kazu-Labs/tracemeter/blob/main/docs/integrations.md) include async streaming, OpenTelemetry, and MCP configuration. For the Python library alone, install `tracemeter` without extras. The core has no required dependencies.

## Automatic pricing updates

**New in 0.3.1.** TraceMeter uses [bundled rates](https://github.com/Kazu-Labs/tracemeter/blob/main/src/tracemeter/pricing/prices.json) offline by default. To keep OpenAI and Anthropic rates up to date, run this once under the user account that records your traces.

```sh
tracemeter prices enable
tracemeter prices status
```

The first command downloads [LiteLLM’s community price feed](https://github.com/BerriAI/litellm/blob/main/model_prices_and_context_window.json). The second shows whether updates are enabled, the last download date, and the number of cached models. No API key is needed. TraceMeter sends no prompts, traces, or model names with this request.

- **When updates happen.** Once the cache is 24 hours old, the next cost lookup starts a background refresh. That lookup uses local rates. Later lookups use the refreshed rates. Recorded costs stay unchanged.
- **If you work offline.** Failed downloads leave the last valid cache intact. Missing models fall back to bundled prices. Calls without a known price are shown as unpriced and excluded from cost totals.
- **To refresh now**, run `tracemeter prices refresh`. For scripts that exit before a background download can finish, schedule this command daily after enabling updates.
- **To turn it off**, run `tracemeter prices disable`. The cache stays under `~/.tracemeter/pricing/`. Set `TRACEMETER_PRICING_PATH` to your own JSON file in the bundled format to override both sources.

Prices are estimates in USD based on reported token usage. Check provider rates before making billing decisions. Prompt caching, batch discounts, and long-context tiers can change the amount billed.

## Working with local data

- **Storage.** Run `tracemeter where` to find the default database, usually `~/.tracemeter/traces.db`. Set `TRACEMETER_DB_PATH` in both the application and dashboard environments to change it.
- **Privacy.** The dashboard and ingestion API have no authentication. Keep the default loopback binding. Review span attributes and exception messages before sharing a database or export.
- **Filters and exports.** Name and model filters match whole traces. Time ranges use the trace start. Charts group days in UTC. The trace list and custom date inputs use local time. Export includes matching spans across all pages.
- **Saved demos.** Run `tracemeter demo --no-serve --db sample.db` with a new filename. Reopen it with `tracemeter serve --db sample.db`.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Command missing or `prices` unrecognized | Activate the environment where you installed TraceMeter. Repeat the upgrade command above and check `tracemeter --version` for 0.3.1 or later. |
| Dashboard is empty or shows only demo data | Stop the demo, run `tracemeter serve`, and refresh. Check `tracemeter where` in both environments and clear filters. |
| Port 8765 is busy | Start `tracemeter serve --port 8766` and open the new address. |
| Missing streaming cost | Request usage from your provider and consume the entire stream. Check the span for model and token counts. |
| Price download failed | Check HTTPS access to `raw.githubusercontent.com`. Retry `prices enable` if the initial setup failed, or `prices refresh` if already enabled. |

## Resources

[Changelog](https://github.com/Kazu-Labs/tracemeter/blob/main/CHANGELOG.md) · [Contributing and local setup](https://github.com/Kazu-Labs/tracemeter/blob/main/CONTRIBUTING.md) · [Report an issue](https://github.com/Kazu-Labs/tracemeter/issues/new/choose) · [Guide for coding assistants](https://github.com/Kazu-Labs/tracemeter/blob/main/llms.txt)

[Apache 2.0](https://github.com/Kazu-Labs/tracemeter/blob/main/LICENSE). The dashboard bundles [Inter](https://github.com/Kazu-Labs/tracemeter/blob/main/src/tracemeter/server/static/inter-LICENSE.txt) under the SIL Open Font License.
