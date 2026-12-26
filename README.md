# TraceMeter

[![CI](https://github.com/Kazu-Labs/tracemeter/actions/workflows/ci.yml/badge.svg)](https://github.com/Kazu-Labs/tracemeter/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/tracemeter.svg)](https://pypi.org/project/tracemeter/)

**Track LLM costs, latency, and failures locally.** Compare runs, estimate the cost of switching models, and set a spending alert. TraceMeter records traces in local SQLite and serves a dashboard on your machine. You can start without a collector, account, or API key.

[Try the demo](#try-the-dashboard) · [Trace a script](#trace-an-existing-python-script) · [Python SDK](#record-your-first-run) · [CI and reports](#check-costs-in-ci-and-share-results) · [Update prices](#automatic-pricing-updates) · [Troubleshooting](#troubleshooting)

![TraceMeter compares 45 sample runs, estimates a 94% cost reduction for the same tokens on GPT-4o mini, and shows a monthly budget warning.](https://raw.githubusercontent.com/Kazu-Labs/tracemeter/main/docs/insights.gif)

[Download the demo (MP4, 26 seconds)](https://github.com/Kazu-Labs/tracemeter/raw/refs/heads/main/docs/insights.mp4) · [Light mode](https://raw.githubusercontent.com/Kazu-Labs/tracemeter/main/docs/dashboard-light.png) · [Dark mode](https://raw.githubusercontent.com/Kazu-Labs/tracemeter/main/docs/dashboard-dark.png)

## Try the dashboard

Use Python 3.9+ in a virtual environment. The same install command upgrades an existing dashboard.

```sh
python -m pip install --upgrade "tracemeter[server]>=0.6.0"
tracemeter demo
```

Open the URL printed in your terminal, usually [http://127.0.0.1:8765](http://127.0.0.1:8765). The demo generates two weeks of synthetic runs in memory and makes no model calls.

**Follow the demo**

1. Open **Insights**. Select a finding to inspect the traces behind high spending, a change in median latency, or a failed run.
2. In **Compare groups**, choose `rag_pipeline`. Compare 20 GPT-4o runs with 25 GPT-4o mini runs. The table includes every step, from retrieval to generation.
3. In **Cost simulator**, choose `gpt-4o` and try `gpt-4o-mini`. Repricing the same tokens at bundled rates gives a **94% lower estimate** for these generation calls. This leaves your traces unchanged. Actual token counts, quality, and latency can vary.
4. Select **Budget** and enter a daily or monthly limit in USD. The dashboard warns at **80%** and **100%**. It checks all known spend in this database every minute while visible, even when a filter is active. Limits are saved in this browser, reset on UTC boundaries, and never block calls. The demo’s current-month spend depends on today’s date.

| Question | Where to look |
| --- | --- |
| What changed over time? | **Overview** shows daily cost, traces, and latency. In **Insights**, a pipeline with just one model group compares earlier and recent runs. |
| What failed? | In **Traces**, choose Error. Open an agent run and expand the failed step to inspect the error. |
| Which step costs the most? | In **Costs**, choose By step. To compare two specific runs, check both in **Traces** and select **Compare**. |

## Trace an existing Python script

Already using OpenAI or Anthropic? Install TraceMeter in the same environment as your app. Stop the demo with Ctrl+C, then run your existing script through TraceMeter. Your script makes its usual provider calls, which may incur charges.

```sh
tracemeter run app.py
tracemeter serve
```

Use `tracemeter run --name orders python -m my_app` to group calls under one run. Arguments after the script or module go to your program. For LiteLLM, use `tracemeter run --provider litellm app.py`. [Launcher details](https://github.com/Kazu-Labs/tracemeter/blob/main/docs/integrations.md#run-without-code-changes) cover supported clients and process boundaries.

**Try it without an API key.** Save [offline.py](https://raw.githubusercontent.com/Kazu-Labs/tracemeter/main/examples/offline.py) in an empty directory. It uses the OpenAI SDK with a simulated local reply and synthetic usage. Run these commands there, then open `tracemeter.html` in your browser.

```sh
python -m pip install --upgrade "tracemeter[openai]>=0.6.0"
tracemeter run --db run.db --name orders offline.py
tracemeter check --db run.db --max-cost 0.01
tracemeter report --db run.db
```

![A Python script runs unchanged. TraceMeter checks its sample cost against a one-cent limit and writes an offline report.](https://raw.githubusercontent.com/Kazu-Labs/tracemeter/main/docs/run.gif)

## Record your first run

To time your own Python functions, save this as `first_run.py` in your project. A **trace** is one run. Each timed step is a **span**.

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

For OpenAI, install `python -m pip install --upgrade "tracemeter[server,openai]>=0.6.0"` and set `OPENAI_API_KEY` in your environment. This example makes a paid request. If you already have a client, wrap it once before calling it.

```python
from openai import OpenAI
import tracemeter as tm

client = tm.instrument_openai(OpenAI())
with tm.span("summarize_doc"):
    result = client.responses.create(
        model="gpt-4o-mini",
        input="Summarize in five words: The train arrived early.",
    )
print(result.output_text)
```

Refresh the dashboard and open **summarize_doc** for token counts, latency, and estimated cost. The wrapper traces Responses, Chat Completions, and embeddings with sync and async clients. For streaming Responses, use `stream=True` and consume the stream to capture final usage.

| Integration | How to start |
| --- | --- |
| Anthropic | Install `tracemeter[server,anthropic]` and wrap your client with `tm.instrument_anthropic(client)`. |
| LiteLLM | Install `litellm` and `tracemeter[server]`, then call `tm.instrument_litellm(litellm)`. |
| LangChain or LlamaIndex | Add a callback handler to the framework you already use. |
| OpenTelemetry | Send OTLP/HTTP traces to `http://127.0.0.1:8765/v1/traces`. |
| MCP | Run `tracemeter mcp` from an MCP client to query your local traces. |

[Integration examples and setup instructions](https://github.com/Kazu-Labs/tracemeter/blob/main/docs/integrations.md) include async streaming, OpenTelemetry, and MCP configuration. For the Python library alone, install `tracemeter` without extras. The core has no required dependencies.

## Check costs in CI and share results

Use **Export → HTML report** for a [standalone summary](https://raw.githubusercontent.com/Kazu-Labs/tracemeter/main/docs/report.png) of the filtered runs. It opens offline, hides pipeline names, and omits raw traces.

Try the same workflow in a terminal with new filenames. No API key required.

```sh
tracemeter demo --no-serve --db sample.db
tracemeter report --db sample.db -o summary.html
tracemeter check --db sample.db --name rag_pipeline --max-cost 0.20 --max-p95-ms 3000
```

Open `summary.html` in your browser. Lower the cost limit to `0.01` to see a failed check. Cost checks also fail on unpriced calls by default. The [CI guide](https://github.com/Kazu-Labs/tracemeter/blob/main/docs/ci.md) covers GitHub Actions, comparisons with a baseline, token and error limits, and JSON output.

## Automatic pricing updates

TraceMeter uses [bundled rates](https://github.com/Kazu-Labs/tracemeter/blob/main/src/tracemeter/pricing/prices.json) offline by default. To keep OpenAI and Anthropic rates up to date, run this once under the user account that records your traces.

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
- **Reading Insights.** The dashboard groups traces by the name of their root step. Groups use the set of generation models in a run. Cost averages use fully priced runs. The simulator uses priced generation calls with recorded token counts across the selected dates. The latency finding compares equal halves of at least three successful runs each and highlights changes of 10% or more. An odd middle run is skipped.
- **Saved demos.** Run `tracemeter demo --no-serve --db sample.db` with a new filename. Reopen it with `tracemeter serve --db sample.db`.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Command missing or subcommand unrecognized | Activate the environment where you installed TraceMeter. Repeat the upgrade command above and check `tracemeter --version` for 0.6.0 or later. |
| Dashboard is empty or shows only demo data | Stop the demo, run `tracemeter serve`, and refresh. Check `tracemeter where` in both environments and clear filters. |
| Port 8765 is busy | Start `tracemeter serve --port 8766` and open the new address. |
| Missing streaming cost | Request usage from your provider and consume the entire stream. Check the span for model and token counts. |
| Price download failed | Check HTTPS access to `raw.githubusercontent.com`. Retry `prices enable` if the initial setup failed, or `prices refresh` if already enabled. |

## Resources

[Changelog](https://github.com/Kazu-Labs/tracemeter/blob/main/CHANGELOG.md) · [Contributing and local setup](https://github.com/Kazu-Labs/tracemeter/blob/main/CONTRIBUTING.md) · [Report an issue](https://github.com/Kazu-Labs/tracemeter/issues/new/choose) · [Guide for coding assistants](https://github.com/Kazu-Labs/tracemeter/blob/main/llms.txt)

[Apache 2.0](https://github.com/Kazu-Labs/tracemeter/blob/main/LICENSE). The dashboard bundles [Inter](https://github.com/Kazu-Labs/tracemeter/blob/main/src/tracemeter/server/static/inter-LICENSE.txt) under the SIL Open Font License.
