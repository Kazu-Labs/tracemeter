# Choose a model with evidence

Start in **Insights → Compare quality**. The sample compares two fictional models on the same four questions. At a 90% minimum pass rate, only `sample-large` qualifies. At 75%, `sample-small` qualifies too and costs $0.25 per 1,000 answers instead of $2.50. These are synthetic measurements. Use your own workload for a decision.

## Add a speed requirement

Set **Max. median latency (ms)** to 300. At a 90% minimum pass rate, the cheaper sample model misses the quality requirement and the other one is too slow. Drop the pass rate to 75% and the 230 ms model qualifies. A median limit constrains the typical response time. Use a separate P95 latency check for tail performance.

```sh
tracemeter evaluate --example --min-pass 75 --max-median-ms 300
```

The same flags apply to recorded answers and approved live evaluations. A model must meet both limits and have a cost for every case. Leave the latency field blank to remove that limit. An evaluation with no qualifying model exits with code 1, so you can use it in CI.

## Score recorded answers offline

Run this in any directory with TraceMeter 0.11 or later. No keys, provider calls or database are needed.

```sh
tracemeter evaluate --example
tracemeter evaluate --init evaluation
tracemeter evaluate evaluation/cases.json --recorded evaluation/answers.json --min-pass 90 -o results.json
```

Choose **Open results** in the dialog and select `results.json`. The browser reads the file locally and retains only the aggregate comparison in memory when you close the dialog. Choose **Clear results** or reload the page to return to the sample. Moving the slider updates the recommendation. The downloaded package includes both [cases](../src/tracemeter/examples/cases.json) and [answers](../src/tracemeter/examples/answers.json). `--init` creates a new directory and refuses to overwrite it.

1. Choose representative, held-out inputs. Start with tasks that have a single correct short answer, such as routing tickets to a fixed set of queues.
2. In `cases.json`, use a JSON array of objects like `{"id":"ticket1","prompt":"Classify 'I need a refund' as billing or technical. Return the label only.","expected":"billing"}`. Each ID must be unique.
3. In `answers.json`, record one row per model per case, such as `{"id":"ticket1","model":"small","answer":"billing","latency_ms":320,"cost_usd":0.0005}`. Use the total cost of that answer. Set unknown cost to `null`. Keep workload, region and generation settings comparable.
4. Run the last command again with a new output filename. Keep raw cases and answers private. The aggregate file contains model identifiers and metrics. It omits prompts, IDs, answers and keys.

Scoring trims surrounding whitespace and compares text exactly, including case. Missing, duplicated or mismatched cases fail validation. Each case has equal weight. The winner is the least expensive fully priced model meeting the minimum. Ties favor higher pass rate, then lower median latency, then model name. The cost projection scales the mean over all cases, including incorrect answers. For long-form writing or tool use, use a separate task-specific evaluation. A few examples cannot establish production quality.

## Preview a paid OpenAI evaluation

```sh
tracemeter evaluate evaluation/cases.json --live gpt-4o gpt-4o-mini --max-output 128
```

This prints a request count, an estimate and an approval code. It sends no prompts. The estimate assumes one token per UTF-8 byte plus 32 input tokens per case and the full output allowance. It is **not a spending cap**. Price refreshes, provider overhead and billing rules can change actual costs.

Only when ready to pay, install `openai>=1.66.0`, set `OPENAI_API_KEY` in the environment and repeat the same command with `--approve CODE -o live-results.json` using the printed code. Changing cases, models, output limits or the estimated prices requires a matching preview. The code can be reused for the same workload. Keep it out of unattended jobs.

The runner sends each prompt to the OpenAI Responses API with `store=False` and no automatic retries. Only use models supporting Responses and your chosen output limit. It stops on errors or incomplete answers. Earlier requests can still incur charges. Review the provider’s data handling policy before using real inputs. Other providers work via the offline answers format.

Use `--json` for automation. Exit codes are 0 for a successful preview, initialization or eligible result, 1 for no eligible model and 2 for invalid input, mismatched approval or a provider error.
