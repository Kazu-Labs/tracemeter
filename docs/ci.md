# Check a workload in CI

Use a fresh SQLite file for each run. Record the same inputs each time so the comparison is meaningful. A trace is a whole run, even when a matching model is just one step.

## Try it without an API key

```sh
python -m pip install --upgrade "tracemeter>=0.7.0"
tracemeter demo --db sample.db --no-serve
tracemeter check --db sample.db --name rag_pipeline --max-cost 0.20 --max-p95-ms 3000
tracemeter report --db sample.db -o sample.html
```

Open `sample.html` in a browser. The report works offline. Run the check again with `--max-cost 0.01` to see a failure. Use new filenames if you repeat the demo.

## GitHub Actions example

Add these steps after checkout, Python setup and installation of your project dependencies. Replace `evaluate.py` with your OpenAI or Anthropic evaluation script. If your workload already records traces, you can run its usual command. The example keeps the report available when a limit fails.

```yaml
- run: python -m pip install "tracemeter>=0.7.0"
- name: Run evaluation
  run: tracemeter run evaluate.py
  env:
    TRACEMETER_DB_PATH: ${{ runner.temp }}/evaluation.db
- name: Save summary
  run: tracemeter report --db "${{ runner.temp }}/evaluation.db" -o summary.html
- name: Enforce limits
  run: tracemeter check --db "${{ runner.temp }}/evaluation.db" --max-cost 1 --max-p95-ms 3000 --max-errors 0
- uses: actions/upload-artifact@v4
  if: always()
  with:
    name: run-summary
    path: summary.html
```

## Choose limits

| Option | Measurement |
| --- | --- |
| `--max-cost` | Total recorded USD |
| `--max-avg-cost` | Recorded USD per run |
| `--max-p95-ms` | Nearest-rank P95 of end-to-end run latency in milliseconds. Incomplete runs fail this check. |
| `--max-errors` | Number of runs containing at least one error |
| `--max-tokens` | Total reported input and output tokens |
| `--baseline previous.db --max-cost-increase-pct 10` | Allow average cost per run to increase by up to 10% over a previous database. A zero baseline allows zero spend. |

Limits are inclusive. Exit code **0** means all checks passed, **1** means a check failed, and **2** means invalid input or no matching runs. Add `--json` for machine-readable measurements and results. Costs come from the recorded spans. A cost check fails on unpriced calls in either database unless you explicitly choose `--allow-unpriced`, which uses known spend only.

Both commands support `--name` (case-insensitive step substring) and `--model` (exact model). Filters also apply to the baseline. Use the same instrumentation and pricing assumptions for both runs.

## Share the results

Choose **Export → HTML report** in the dashboard to download the current selection, or use `tracemeter report -o summary.html`. Reports use numbered pipelines in descending order of known spend. The numbers can change between reports. Add `--include-names` on the CLI to show actual pipeline names. Review the totals and any names before sharing. Reports omit raw attributes, model names, trace IDs and exception messages. CSV and JSON exports include raw data.
