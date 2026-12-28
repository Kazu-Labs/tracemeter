# TraceMeter

[![CI](https://github.com/Kazu-Labs/tracemeter/actions/workflows/ci.yml/badge.svg)](https://github.com/Kazu-Labs/tracemeter/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/tracemeter.svg)](https://pypi.org/project/tracemeter/)

**Find expensive AI calls and check whether a cheaper model still works.** TraceMeter records Python and Node.js workloads in local SQLite. See what each task costs, inspect failures and catch regressions before merging.

**Try 71 sample runs without an account or API key.** Launch TraceMeter from any directory with [uv](https://docs.astral.sh/uv/), then choose **Explore sample data**.

```sh
uvx --from "tracemeter @ https://github.com/Kazu-Labs/tracemeter/archive/refs/heads/main.zip" tracemeter
```

**Using pip?** In your app’s Python 3.9+ virtual environment, run

```sh
python -m pip install "tracemeter @ https://github.com/Kazu-Labs/tracemeter/archive/refs/heads/main.zip"
python -m tracemeter
```

<!-- preview-only -->
These commands install the **GitHub preview** directly from the source archive. No Git installation required. From a checkout, use `uvx --from . tracemeter` or `python -m pip install .`.

**Prefer the published release?** Run `python -m pip install --upgrade "tracemeter[server]"` and `python -m tracemeter demo`, then open the printed link. The evaluation tools, expanded pricing and additional providers require 0.11.0 or later. Check your version with `python -m tracemeter --version`.
<!-- /preview-only -->

Choose **Trace my application** and select **Python** for a command tailored to your script or **Node.js** for a local SDK download and a ready-to-copy connection snippet. Leave the dialog open to confirm new calls in Local DB. **Test capture offline** checks the dashboard without writing sample data to your project. Use `tracemeter start --no-open` to print the URL without opening a browser.

[Try the demo](#try-the-dashboard) · [Compare quality](#compare-quality-and-cost) · [Compare runs](#learn-from-one-run) · [Trace a script](#trace-an-existing-python-script) · [Projects](#track-separate-projects) · [Python SDK](#record-your-first-run) · [Node.js](https://github.com/Kazu-Labs/tracemeter/tree/main/sdk/js) · [CI and reports](#check-costs-in-ci-and-share-results) · [Update prices](#automatic-pricing-updates) · [Troubleshooting](#troubleshooting)

![TraceMeter compares 45 sample runs and projects $695 in monthly savings at 100,000 generation calls before showing a budget alert.](https://raw.githubusercontent.com/Kazu-Labs/tracemeter/main/docs/insights.gif)

[Download the demo (MP4, 28 seconds)](https://github.com/Kazu-Labs/tracemeter/raw/refs/heads/main/docs/insights.mp4) · [Light mode](https://raw.githubusercontent.com/Kazu-Labs/tracemeter/main/docs/dashboard-light.png) · [Dark mode](https://raw.githubusercontent.com/Kazu-Labs/tracemeter/main/docs/dashboard-dark.png)

## Try the dashboard

The dashboard normally runs at [http://127.0.0.1:8765](http://127.0.0.1:8765). The home screen and `run --open` automatically choose a free port if 8765 is busy. Use `--port` to pick a specific port. The demo generates two weeks of synthetic runs in memory and makes no model calls. Press Ctrl+C to stop it.

**Want to see just one run?** From the sample dashboard, choose **Getting started → Try a priced example**. The sample shows why a reply costs $0.0045 and what 1,000 similar replies would cost. It uses fixed example rates, makes no requests to a model and leaves your database and budget unchanged.

**Prefer the terminal?** Run `python -m tracemeter demo --summary` for a breakdown of spend and failures.

**Follow the demo**

1. Choose **Compare models**. Under **Compare groups**, the 45 `rag_pipeline` runs include retrieval, embeddings and generation. Compare cost alongside median latency and errors.
2. In **Cost simulator**, use `gpt-4o` and `gpt-4o-mini`. Enter `100000` in **Monthly calls**. With the bundled rates and this sample’s average tokens per generation call, the estimate drops from **$739.36 to $44.36 per month**. Actual usage, quality and latency may change. Clear the field to return to recorded volume.
3. Return to **Overview** and select **Inspect failures**. Open the latest failure. Choose **Inspect step** to jump to the calculator timeout or **Compare with last success** to see which steps changed.
4. Choose **Budget** to set a daily or monthly alert. Warnings at 80% and 100% track known spend across this database, even when filters are active. Budgets stay in this browser, reset on UTC boundaries, and never block calls.

| Question | Where to look |
| --- | --- |
| What will my next 10,000 runs cost? | **Insights → Cost per task** shows the average and cost per 1,000 runs. Pick a trace name and change **Expected runs**. The estimate uses fully priced runs, including failures, and assumes similar usage and rates. |
| Why is my total incomplete? | Click the **unpriced** count under **Known cost**. Open a matching trace and choose **Review step** to check its model and usage. **Traces → Filters → Pricing** also finds timing-only runs. |
| How is the price calculated? | Expand a new model call in the timeline. See the token count, rate per million and charge for each part of the estimate. |
| What changed over time? | **Overview** shows daily cost, traces, and latency. In **Insights**, a pipeline with just one model group compares earlier and recent runs. |
| What failed? | In **Traces**, choose Error. Open an agent run and expand the failed step to inspect the error. |
| Which step costs the most? | Open a successful priced run and choose **Review step** to inspect its highest cost. For totals, choose **Costs → By step**. To compare two specific runs, check both in **Traces** and select **Compare**. |

### Compare quality and cost

Open **Insights** to see how many calls have prices and which model change could save the most. **See estimate** opens the simulator. Repeated steps, unusually large inputs and cost spikes link to runs you can inspect. These findings may overlap, so only model switches count toward estimated savings.

In **Compare quality**, set the maximum median latency to 300 ms. At a 90% minimum pass rate, neither sample model qualifies. Lower it to 75% and the faster model qualifies at $0.25 per 1,000 runs. Try the same comparison in your terminal.

```sh
tracemeter evaluate --example --min-pass 75 --max-median-ms 300
```

To compare your own answers, run `tracemeter evaluate --init evaluation`, edit the two JSON files and follow the [evaluation guide](https://github.com/Kazu-Labs/tracemeter/blob/main/docs/evaluation.md). The offline scorer uses exact matches. The optional live OpenAI runner previews estimated costs and requires explicit approval before sending prompts.

### Learn from one run

1. Open a successful run in **Traces**. See its cost, model calls, tokens and elapsed time. For a fully priced run, the monthly estimate scales that run to 10,000 similar runs. A cheaper model suggestion keeps other costs unchanged and assumes the same token counts. Test quality, features and latency before switching.
2. Choose **Review step** or **Compare runs** to investigate a finding. TraceMeter flags cost increases of at least 20% and model changes since the last successful run of the same task. It also highlights three or more calls to the same step and model, inputs of 8,000 tokens or more and calls lasting at least three seconds.
3. Choose **Set as baseline**. Open another run with the same root name and select **Compare with baseline**. Each comparison uses one run per side. Use similar workloads and check for missing prices or usage. The baseline is stored in this database and can be replaced or removed.
4. Choose **Share results** to download a PNG or standalone HTML card. Both include measurements and coverage notes. They omit names, IDs, model names, attributes and error text. **Show raw data** reveals step attributes. Raw exports can include sensitive details and negotiated rates.

Use **Projects and data** in the header to switch between your local database, named projects and the sample. **Open previous runs** remembers the last project and view in the same browser at the same address and port. Live updates reconnect when you restart the same dashboard there. Sample data and its baselines disappear on shutdown.

In a local dashboard, **Delete…** removes one run. **Projects and data → Delete all runs…** clears the current database. Both require typing `DELETE` and remove associated baselines. Export a backup first. Deleting runs does not delete the database file or previously downloaded exports.

## Trace an existing Python script

Using OpenAI or Anthropic? The default launcher detects both. For Gemini, Bedrock, OpenRouter, Ollama or LiteLLM, select a client under **Trace my application**. Install TraceMeter in the same environment as your app. Run your existing script in a second terminal. The launcher can stay open. Your script makes its usual provider calls, which may incur charges.

```sh
tracemeter run --open app.py
```

The browser opens on this run. **Live** checks for changes every two seconds and shows steps as they finish. Click **Live** to pause and **Paused** to resume. After a successful run, press Ctrl+C to close the server. If the script fails, the command exits with the script’s error. Copy the command printed in the terminal to reopen that exact trace without calling the provider again.

To revisit a run later, use one of these commands. Add the same `--project` or `--db` option you used to record it.

```sh
tracemeter serve --open --last-error
tracemeter serve --open --last
tracemeter serve --open --trace TRACE_ID
```

**Inspect step** opens the failed step in the timeline. **Compare with last success** appears when the same task has an earlier successful run in this database. TraceMeter matches the exact root name and skips incomplete and overlapping runs. A failure may stop early, so check which steps ran before comparing total cost or time.

- **Group related work.** With `--open`, the script or module name identifies the task. Use `tracemeter run --open --name reply app.py` for a more specific name.
- **Find a run.** Press `/` to search by trace or step name. Select a model or status, then use **Filters** for error text, duration in milliseconds or cost in USD. Cost ranges exclude traces with missing cost data or unpriced calls. Exports keep every step of each matching trace.
- **Come back later.** Open a trace and choose **Save** or **Copy local link**. Use **Saved** in Traces to revisit up to 100 bookmarks per database in this browser. Local links require a running dashboard with the same database, host and port. They contain a trace ID and grant no access on their own.

For scripts and CI, omit `--open` to finish immediately. In a terminal, **run** prints elapsed time, model calls, tokens, failures and known spend to stderr. Unknown prices stay separate. Use `--summary` before the script to force output in a log or `--no-summary` for silence. By default, redirected stderr stays quiet. Your script keeps its stdout and exit code.

Use `tracemeter run --name orders python -m my_app` to group calls under one run. In CI, specify `--name` so even a script with no detected model calls leaves a trace for `check`. Arguments after the script or module go to your program. For LiteLLM, use `tracemeter run --provider litellm app.py`. [Launcher details](https://github.com/Kazu-Labs/tracemeter/blob/main/docs/integrations.md#run-without-code-changes) cover supported clients and process boundaries.

**Try it without an API key.** Save [offline.py](https://raw.githubusercontent.com/Kazu-Labs/tracemeter/main/examples/offline.py) in an empty directory. It uses the OpenAI SDK with a simulated local reply and synthetic usage. Run these commands there, then open `tracemeter.html` in your browser.

```sh
python -m pip install "openai>=1.66.0"
tracemeter run --db run.db --name orders offline.py
tracemeter check --db run.db --require-model-calls --max-cost 0.01
tracemeter report --db run.db
```

![A Python script runs unchanged. TraceMeter checks its sample cost against a one-cent limit and writes an offline report.](https://raw.githubusercontent.com/Kazu-Labs/tracemeter/main/docs/run.gif)

## Track separate projects

Give each app a short name. Run the following in your app environment, replacing `app.py` with your script.

```sh
tracemeter run --project support --name reply app.py
tracemeter projects
tracemeter serve --project support --open
```

**Budget** sets a separate spending alert for this project in your browser. **Insights** highlights potential savings, repeated steps, large inputs and cost spikes. Select a suggestion to inspect the run or try a different model. Recommendations use local measurements and pricing. They never send a prompt or change your model.

Projects live in `~/.tracemeter/projects/`. Use lowercase letters, digits, hyphens and underscores. Start with a letter or digit. Choose either `--project` or `--db`. An explicit project takes precedence over `TRACEMETER_DB_PATH`. Run `tracemeter where --project support` for the full path.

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

Run both commands in your app’s Python environment. If the launcher is already open, run only the first command in a second terminal, then choose **Projects and data → Local DB** in the dashboard.

```sh
python first_run.py
tracemeter serve
```

Open **first_run** and expand **prepare** to see the timing and span attributes. This example records timing only. A dash under **Known cost** means no price was recorded. Both the decorator and context manager support async Python.

## Connect your model client

After installing TraceMeter, run `python -m pip install "openai>=1.66.0"` and set `OPENAI_API_KEY` in your environment. This example makes a paid request. If you already have a client, wrap it once before calling it.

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
| Gemini | Use `--provider gemini` with `google-genai` on Python 3.10+. |
| OpenRouter | Use `--provider openrouter` with your OpenAI-compatible client. |
| Ollama | Use `--provider ollama` for local chat and generation. Add your own pricing for local compute. |
| Amazon Bedrock | Use `--provider bedrock` with boto3 Bedrock Runtime Converse. |
| Node.js and Vercel AI SDK | Choose **Trace my application → Node.js** for the [local JavaScript package with TypeScript declarations](https://github.com/Kazu-Labs/tracemeter/tree/main/sdk/js). |
| Anthropic | Install `tracemeter[anthropic]` and wrap your client with `tm.instrument_anthropic(client)`. |
| LiteLLM | Install `litellm` and `tracemeter`, then call `tm.instrument_litellm(litellm)`. |
| LangChain or LlamaIndex | Add a callback handler to the framework you already use. |
| OpenTelemetry | Start `tracemeter serve` and send OTLP/HTTP traces to `http://127.0.0.1:8765/v1/traces`. |
| MCP | Run `tracemeter mcp` from an MCP client to query your local traces. |

[Integration examples and setup instructions](https://github.com/Kazu-Labs/tracemeter/blob/main/docs/integrations.md) include async streaming, OpenTelemetry, and MCP configuration. The standard install includes FastAPI and Uvicorn for the dashboard. Existing `tracemeter[server]` installs still work. Provider SDKs are optional.

### Understand missing costs

| What you see | What it means |
| --- | --- |
| **$0.00** | A zero price was recorded. It counts toward the average. |
| **No cost data** | Only timing and status were captured. Check `tracemeter doctor`, the Python environment and client integration. Raw HTTP and subprocesses need separate instrumentation. |
| **Unpriced** | A step is missing a usable price. Open the run to check usage and rates. For streams, request token usage and read to the end. |

Known spend sums recorded prices. Projections exclude runs with missing costs and show how many runs contributed. TraceMeter cannot detect an uninstrumented request inside an otherwise priced run. Check the recorded call count against what your script should make.

## Check costs in CI and share results

Compare two recorded batches before merging a change. Use the same workload in each. The comparison shows average cost and tokens per run, median latency, P95 latency and error rate. The [GitHub Action](https://github.com/Kazu-Labs/tracemeter/blob/main/docs/ci.md#pull-request-comparisons) writes an aggregate job summary and optionally updates a PR comment. Add limits to fail CI on a regression.

```sh
tracemeter compare --db current.db --baseline previous.db
tracemeter check --db current.db --baseline previous.db --max-cost-increase-pct 10 --max-p95-increase-pct 15 --max-error-increase-pp 1
```

Use `--project candidate --baseline-project reference` to compare named projects. Add `--json` to either command for automated use.

Use **Export → HTML report** for a [standalone summary](https://raw.githubusercontent.com/Kazu-Labs/tracemeter/main/docs/report.png) of the filtered runs. It opens offline, hides pipeline names, and omits raw traces.

Try the same workflow in a terminal with new filenames. No API key required.

```sh
tracemeter demo --no-serve --db sample.db
tracemeter report --db sample.db -o summary.html
tracemeter check --db sample.db --name rag_pipeline --max-cost 0.20 --max-p95-ms 3000
```

Open `summary.html` in your browser. Lower the cost limit to `0.01` to see a failed check. Cost checks fail by default if a run has no cost data or contains an unpriced call. If every run should make a model call, add `--require-model-calls`. The [CI guide](https://github.com/Kazu-Labs/tracemeter/blob/main/docs/ci.md) covers GitHub Actions, comparisons with a baseline, token and error limits, and JSON output.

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

Estimates use reported token counts, including cache reads and writes, explicit batch rates and long-context tiers when available. Check the source and dates with `tracemeter prices history`. The [pricing guide](https://github.com/Kazu-Labs/tracemeter/blob/main/docs/pricing.md) covers custom contracts, historical quotes and limits. Confirm billing decisions with your provider.

## Working with local data

- **Storage.** Run `tracemeter where` to find the default database, usually `~/.tracemeter/traces.db`. Set `TRACEMETER_DB_PATH` in both the application and dashboard environments to change it.
- **Privacy.** The dashboard and ingestion API have no authentication. Keep the default loopback binding. Review span attributes and exception messages before sharing a database or export.
- **Filters and exports.** Name and model filters match whole traces. Time ranges use the trace start. Charts group days in UTC. The trace list and custom date inputs use local time. Export includes matching spans across all pages.
- **Reading Insights.** The dashboard groups traces by the name of their root step. Groups use the set of generation models in a run. Cost averages use fully priced runs. The **Task** selector controls the projection, simulator and comparison together. Choose **All tasks** to compare pipelines. The simulator uses priced generation calls with recorded token counts. Findings and suggestions cover the selected dates. The latency finding compares equal halves of at least three successful runs each and highlights changes of 10% or more. An odd middle run is skipped.
- **Saved demos.** Run `tracemeter demo --no-serve --db sample.db` with a new filename. Reopen it with `tracemeter serve --db sample.db`.

## Troubleshooting

[Upgrading an existing installation?](https://github.com/Kazu-Labs/tracemeter/blob/main/docs/upgrading.md) Run `tracemeter doctor --test` in your app environment to check your TraceMeter version, Python, installed SDKs, database access, pricing and dashboard dependencies. Add `--project support` or `--db run.db` to check a specific database. The checks work offline and make no model calls. Use `--json` for automation. An unavailable database or invalid price table returns exit code 1. Missing optional packages include install instructions.

| Symptom | What to check |
| --- | --- |
| Command missing or subcommand unrecognized | Try `python -m tracemeter --version` in the environment where you installed TraceMeter. Run the pip command at the top of this guide with the same Python interpreter. |
| Dashboard is empty or shows only demo data | Choose **Projects and data** and open the correct database, or run `tracemeter serve`. Check `tracemeter where` in both environments and clear filters. |
| Port 8765 is busy | The launcher and `run --open` automatically try another port. For `serve` or `demo`, use `--port 0` and open the printed URL. |
| Missing streaming cost | Request usage from your provider and consume the entire stream. Check the span for model and token counts. |
| Price download failed | Check HTTPS access to `raw.githubusercontent.com`. Retry `prices enable` if the initial setup failed, or `prices refresh` if already enabled. |

## Resources

[Changelog](https://github.com/Kazu-Labs/tracemeter/blob/main/CHANGELOG.md) · [Contributing and local setup](https://github.com/Kazu-Labs/tracemeter/blob/main/CONTRIBUTING.md) · [Report an issue](https://github.com/Kazu-Labs/tracemeter/issues/new/choose) · [Guide for coding assistants](https://github.com/Kazu-Labs/tracemeter/blob/main/llms.txt)

[Apache 2.0](https://github.com/Kazu-Labs/tracemeter/blob/main/LICENSE). The dashboard bundles [Inter](https://github.com/Kazu-Labs/tracemeter/blob/main/src/tracemeter/server/static/inter-LICENSE.txt) under the SIL Open Font License.
