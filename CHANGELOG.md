# Changelog

Notable changes to TraceMeter. Format loosely follows [Keep a Changelog](https://keepachangelog.com/); this project doesn't yet promise strict semantic versioning (pre-1.0).

## Unreleased

- Compare named projects by environment and UTC month. Connect an app from a guided setup and verify the first call.
- Preview and reconcile daily bills and usage, enter monthly volumes and measure changes after a model evaluation.
- Add an optional self-hosted team server with invitations, product ingestion keys, shared budgets, scheduled reports and opt-in retention. See the [workspace guide](docs/products.md).

## [0.11.1] - 2026-12-29

- Keep dollar amounts readable in the PyPI walkthrough.
- Add a direct link to the animated demo, label the MP4 download and refresh the demo’s install command.

## [0.11.0] - 2026-12-28

- Filter whole traces by pricing coverage and review incomplete calls directly from Overview or Insights.
- Inspect saved per-token rates and charges on new estimates. Raw step data is collapsed by default.
- Set an optional median latency limit in model evaluations and see why a model misses either requirement.
- Download the matching Node.js package directly from the Python launcher, including offline installs.
- Test capture offline, detect installed clients and confirm new calls from the launcher.
- Rank model changes by estimated savings and show priced-call coverage in Insights.
- Evaluate recorded answers against shared cases locally, compare cost and latency at a chosen pass rate and preview optional paid OpenAI evaluations.
- Estimate cache, batch and long-context pricing with dated custom rates and local pricing history.
- Add Gemini, Bedrock Converse, Ollama and OpenRouter integrations plus a local Node.js and Vercel AI SDK package.
- Compare usage in Markdown and automate checks and optional pull request comments with the GitHub Action.

## [0.10.0] - 2026-12-26

- Open TraceMeter with `tracemeter`. Explore sample data, trace a script or return to a project. The launcher and `run --open` find an available port automatically.
- Review estimated spend at 10,000 similar runs, cheaper model candidates and findings linked to individual steps or comparisons.
- Save one baseline per task and database. Compare cost, latency, tokens and calls. Download a PNG or HTML card with measurements only.
- Switch projects, resume your last view and remove local runs with confirmation.
- FastAPI and Uvicorn are now standard dependencies. The `server` extra remains compatible.

### Included changes from the 0.9 development cycle

- Move from the demo to a live trace without stopping the demo. **Trace your app** prepares install and launch commands for your Python file and client.
- Check the installed version and source with `tracemeter doctor`. The GitHub quickstart works without Git, and the PyPI description now installs the exact release it documents.

- Distinguish missing cost data, unpriced calls and explicit zero prices. Cost checks now fail on runs without prices by default. Use `--require-model-calls` to check capture independently.
- Try an isolated priced example in the dashboard. Open a recorded trace to inspect the most expensive step or diagnose missing usage and rates.
- Choose one task for projections, model simulation and group comparisons. Estimates show how many runs contributed.

- Reopen a recorded run with `serve --open --last`, `--last-error` or `--trace ID`. A failed `run --open` prints a command for the exact trace and preserves the exit code.
- Jump to the failed step and compare with the previous successful run of the same task. On small screens the comparison fits each step on its own row.
- Open a live timeline of a single Python script or module with `tracemeter run --open app.py`. The server listens on loopback and accepts `--port 0` for a free port.
- The dashboard checks for local changes every two seconds. Pause updates or resume without losing your filters.
- Estimate the cost per task, per 1,000 runs and at a chosen volume in Insights. Only fully priced runs contribute to the average.
- Check the current interpreter, SDKs, database, price table and dashboard dependencies offline with `tracemeter doctor` or `tracemeter doctor --json`.
- Filter whole traces by error message, duration and cost. Bookmark traces in your browser or copy a local link to the timeline.
- Inspect the slowest model call and failed steps at a glance. Press `/` to search and `?` to open the guide.

### Included changes from the 0.8 development cycle

- `run` prints a summary on interactive stderr. Use `--summary` or `--no-summary` before the script to override the default.
- `demo --open` and `serve --open` launch the local dashboard after the server starts.
- `--project` isolates databases and dashboard budgets. `tracemeter projects` lists known spending, failures and runs.
- Insights suggests lower-cost model candidates and highlights large inputs, repeated calls, spikes and recent regressions.
- `tracemeter compare` reports changes between databases or projects. CI checks support relative P95 latency and error-rate limits.

## [0.7.0] - 2026-12-26

### Added
- Run `python -m tracemeter` with the same interpreter you used to install the package. With no arguments the CLI shows help.
- `tracemeter demo --summary` shows sample spend and failures in memory. The base install now falls back to this summary when the dashboard dependencies are missing.
- The demo links directly to model comparisons, failed traces and setup instructions. An empty dashboard offers a script command and detects the first run automatically.
- Enter monthly calls in **Insights** to project costs using the average recorded usage per generation call. Clear the field to return to the selected sample.

### Fixed
- The example calculator timeout no longer claims a duration inconsistent with its trace.

## [0.6.0] - 2026-12-26

### Added
- `tracemeter run app.py` and `tracemeter run -m package` trace OpenAI and Anthropic calls without source edits. Use `--provider litellm` to trace the router.
- `--name` adds a timed parent run and `--db` selects the SQLite database for the command. The launcher forwards script arguments and exit codes.
- A [no-key example](examples/offline.py) and animated walkthrough demonstrate tracing, checking a budget and saving a report.

## [0.5.0] - 2026-12-26

### Added
- `tracemeter check` enforces spend, average cost, token, P95 latency and error limits. Compare average cost with a baseline database and export results as JSON.
- `tracemeter report` and **Export → HTML report** create an offline summary with light and dark themes. Reports omit raw traces and hide pipeline names by default.
- [CI examples](docs/ci.md) for GitHub Actions and local evaluation. Both new commands work with the dependency-free core.

## [0.4.0] - 2026-12-26

### Added
- Insights highlights the biggest contributor to known spend, median latency shifts and failing pipelines. Select a finding to inspect the traces.
- The cost simulator estimates switching models using recorded generation tokens and current prices, without making model calls.
- Daily and monthly budget alerts at 80% and 100% of known spend appear in the dashboard. Limits are local to the browser and database.
- Group comparisons show cost, median and P95 latency, tokens and error rates across models, pipelines or earlier and recent runs.
- OpenAI Responses support for synchronous, asynchronous and streamed `responses.create` calls, including usage, reasoning tokens and response status.

### Changed
- Updated the demo, walkthrough and integration examples. The OpenAI extra now installs SDK 1.66 or newer. Existing databases work without migration.

## [0.3.2] - 2026-12-24

### Documentation
- Added a 22-second dashboard demo, an MP4 download, and steps to compare cost and latency across two sample runs. The Python package behaves the same as 0.3.1.

## [0.3.1] - 2026-12-24

### Added
- Opt-in daily OpenAI and Anthropic rate updates from LiteLLM with a local cache and bundled offline fallback. Run `tracemeter prices enable` once.
- Expanded the quickstart and in-app guide with pricing setup, troubleshooting, and [integration examples](docs/integrations.md).

## [0.3.0] - 2026-12-24

### Added
- Responsive Overview, Traces, and Costs views with saved light and dark themes, daily trends, model drill-downs, token counts, error filters, pagination, and an in-app guide.
- `tracemeter --version` and an optional browser smoke test in `scripts/check_dashboard.py`.
- `tracemeter demo` -- seeds ~2 weeks of realistic synthetic pipeline data (multiple providers, a model-switch story for run comparison, an error trace, a streaming call, an unpriced model) and opens the dashboard on it. No API keys or real LLM calls required.
- LangChain integration (`tracemeter.integrations.langchain_wrap.TraceMeterCallbackHandler`), via LangChain's callback handler API. Works across any provider LangChain supports.
- LlamaIndex integration (`tracemeter.integrations.llamaindex_wrap.TraceMeterCallbackHandler`, Python 3.10+), via LlamaIndex's `CallbackManager`.
- MCP server (`tracemeter mcp`, Python 3.10+) exposing trace/cost data (`list_traces`, `get_trace`, `cost_summary`, `compare_two_traces`, `lookup_model_price`) as tools for MCP-aware agents.
- `async with tracemeter.span(...)` support for async pipelines.
- `CONTRIBUTING.md` and GitHub issue templates (pricing correction, bug report, feature request).
- Dashboard: a stat-tile header (total cost, traces, errors, avg latency) over the current filters, backed by a new `/api/stats` endpoint that aggregates over every matching span rather than just the current page of traces.
- Dashboard: waterfall rows are now clickable to expand the span's full attributes (token counts, TTFT, retry count, error message, etc.) -- the CSS for this existed but was never wired up to anything.
- Dashboard: traces, cost-summary rows, and waterfall spans that include a model with no listed price now show an explicit "unpriced" badge instead of silently reading as $0. `list_traces`/`cost_summary` gained `has_unknown_cost`/`unknown_cost_count` fields for this.

### Changed
- The default demo runs in memory. Use `--db` with a new path for persistent samples. Existing files are never replaced.
- Time windows now select entire traces by start time, including for exports and cost breakdowns. Daily totals use UTC. Trace latency spans the first start through the last end. Name searches treat underscores and percent signs literally.

### Fixed
- Detect decorated async methods in the OpenAI and Anthropic SDKs.
- Updated the GPT-5.6 Sol estimate to $5 input and $30 output per million tokens after the promotion. Cross-checked all 36 entries with LiteLLM 1.115.0 and genai-prices 0.4.1. Some legacy models appear in only one source.
- Async decorators now trace the awaited work and errors. Storage failures restore the previous tracing context.
- Streaming usage preserves cumulative Anthropic token counts. OpenAI reasoning tokens are counted once. Missing SDK usage is flagged as unpriced.
- `instrument_openai`/`instrument_anthropic` against `AsyncOpenAI`/`AsyncAnthropic` streaming: the async wrapper returned a sync-only iterator (`__iter__`/`__next__`), so `async for chunk in stream:` against a real async streaming response raised `TypeError` instead of working. Non-streaming async calls were unaffected. Added `_AsyncStreamSpanWrapper` alongside the existing sync one.
- `tracemeter serve --db <path>` and `tracemeter mcp --db <path>` crashed with `AttributeError: 'str' object has no attribute 'parent'` -- `args.db` was passed to `SqliteStore` as a plain string instead of a `Path`. Found by manually exercising the CLI while testing the dashboard changes above; `--db` wasn't covered by any existing test.
- The fail-open pricing design ("unknown, never silently wrong") wasn't actually visible in the dashboard: a trace or cost-summary bucket containing an unpriced model showed its cost as if fully known (often $0), the opposite of the guarantee the backend already provides. See the "unpriced" badge above.

## [0.2.0] and earlier

Predates this file. Highlights, oldest first: core SDK (`@trace`/`span()`, SQLite storage), OpenAI/Anthropic auto-instrumentation, local dashboard (`tracemeter serve`) with waterfall view and run comparison, LiteLLM integration, OTLP/HTTP ingest (protobuf + JSON), pricing table corrections against live provider data, and the initial PyPI release. See `git log` for the full commit history.
