# Check a workload in CI

Use a fresh SQLite file for each batch. Pass `--name` to `tracemeter run` to record each script invocation even when no SDK calls are captured. Without a root trace, an uninstrumented script may leave no record to check. Record the same inputs each time so the comparison is meaningful. A trace is a whole run, even when a matching model is just one step.

## Try it without an API key

Run these commands from this checkout.

```sh
python -m pip install .
tracemeter demo --db sample.db --no-serve
tracemeter check --db sample.db --name rag_pipeline --max-cost 0.20 --max-p95-ms 3000
tracemeter report --db sample.db -o sample.html
```

Open `sample.html` in a browser. The report works offline. Run the check again with `--max-cost 0.01` to see a failure. Use new filenames if you repeat the demo.

## GitHub Actions example

The example uses the GitHub preview. For reproducible checks, replace `refs/heads/main` in the archive URL with a tested commit SHA or install a pinned release with the same options. Add these steps after checkout, Python setup and installation of your project dependencies. Replace `evaluate.py` with your OpenAI or Anthropic evaluation script. If your workload already records traces, you can run its usual command. The example keeps the report available when a limit fails.

```yaml
- run: python -m pip install "tracemeter @ https://github.com/Kazu-Labs/tracemeter/archive/refs/heads/main.zip"
- name: Run evaluation
  run: tracemeter run --name evaluation evaluate.py
  env:
    TRACEMETER_DB_PATH: ${{ runner.temp }}/evaluation.db
- name: Save summary
  run: tracemeter report --db "${{ runner.temp }}/evaluation.db" -o summary.html
- name: Enforce limits
  run: tracemeter check --db "${{ runner.temp }}/evaluation.db" --require-model-calls --max-cost 1 --max-p95-ms 3000 --max-errors 0
- uses: actions/upload-artifact@v4
  if: always()
  with:
    name: run-summary
    path: summary.html
```

## Pull request comparisons

Generate two separate SQLite files from equivalent inputs on a Linux runner with Python 3.9+. For a local checkout of TraceMeter, add this step after collecting the files.

```yaml
- name: Compare model runs
  uses: ./
  with:
    baseline: previous.db
    current: current.db
    monthly-runs: '100000'
    max-cost-increase-pct: '10'
    max-p95-increase-pct: '15'
    max-error-increase-pp: '1'
```

In another repository, replace `./` with `Kazu-Labs/tracemeter@COMMIT_SHA` using a reviewed revision that contains `action.yml`. Each limit is optional. Missing cost data prevents a cost comparison and fails an enabled cost limit. For a local preview, run `tracemeter compare --baseline previous.db --db current.db --markdown --monthly-runs 100000`.

By default only the job summary receives the aggregate table. It omits names, models, error text, attributes and IDs. For a trusted same-repository pull request, set `comment: 'true'` and `token: ${{ github.token }}` under `with`, grant `pull-requests: write` alongside `contents: read` and provide the GitHub CLI. The Action creates or updates its marked GitHub Actions bot comment. Fork PRs skip comments. Do not grant write tokens to untrusted code. Keep databases private and review spend figures before posting them.

## Compare two batches

Use separate databases or projects for the same evaluation inputs before and after a change.

```sh
tracemeter compare --db current.db --baseline previous.db
tracemeter compare --project candidate --baseline-project reference --json
tracemeter check --db current.db --baseline previous.db --max-cost-increase-pct 10 --max-p95-increase-pct 15 --max-error-increase-pp 1
```

`compare` describes the differences and exits successfully if the comparison ran. `check` enforces the selected limits. The error rate change uses percentage points. A rise from 2% to 3% is one point. Cost and latency changes are relative percentages. When a zero baseline becomes positive, the table says “from zero” and the JSON change is null. A zero baseline permits no increase in percentage-based checks.

An unpriced step or a run without recorded costs makes the cost comparison unavailable. Incomplete timings suppress latency comparisons. Other metrics remain visible. The table always marks partial costs unavailable, even when an explicit `--allow-unpriced` permits a CI check against known spend.

## Choose limits

| Option | Measurement |
| --- | --- |
| `--require-model-calls` | Require at least one model call in every matching run, including baseline runs. Works alone or with limits. |
| `--max-cost` | Total recorded USD |
| `--max-avg-cost` | Recorded USD per run |
| `--max-p95-ms` | Nearest-rank P95 of end-to-end run latency in milliseconds. Incomplete runs fail this check. |
| `--max-errors` | Number of runs containing at least one error |
| `--baseline previous.db --max-p95-increase-pct 15` | Allow P95 latency to rise by up to 15%. Both batches need complete timings. |
| `--baseline previous.db --max-error-increase-pp 1` | Allow the failed-run rate to rise by up to one percentage point. |
| `--max-tokens` | Total reported input and output tokens |
| `--baseline previous.db --max-cost-increase-pct 10` | Allow average cost per run to increase by up to 10% over a previous database. A zero baseline allows zero spend. |

Limits are inclusive. Exit code **0** means all checks passed, **1** means a check failed, and **2** means invalid input or no matching runs. Add `--json` for machine-readable measurements and results. Costs come from the recorded spans. A cost check fails if any matching run has no recorded price or contains an unpriced step. This applies to both batches for a relative cost check. Explicit zero prices are valid. Latency and error checks still work for timing-only scripts.

Use `--allow-unpriced` only if partial spend is useful. It sums known prices and divides by the number of runs with at least one recorded price for average checks. With no prices, the cost check still fails. `--require-model-calls` remains independent of this option and can detect a missing integration even when a manual price was recorded. It cannot detect individual missed requests within a run that recorded another call.

The JSON result includes `priced_runs` (fully priced), `unmeasured_runs` (no cost evidence), `unpriced_spans` and `runs_without_model_calls`. A model filter matches only traces that recorded the selected model. Omit `--model` when checking for missing instrumentation across a batch.

All three commands support `--name` (case-insensitive step substring) and `--model` (exact model). Filters also apply to the baseline. Use the same instrumentation and pricing assumptions for both runs.

## Share the results

Choose **Export → HTML report** in the dashboard to download the current selection, or use `tracemeter report -o summary.html`. Reports use numbered pipelines in descending order of known spend. The numbers can change between reports. Add `--include-names` on the CLI to show actual pipeline names. Review the totals and any names before sharing. Reports omit raw attributes, model names, trace IDs and exception messages. CSV and JSON exports include raw data.
