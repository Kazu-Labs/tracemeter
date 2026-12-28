# Understand a cost estimate

Open **Insights** to see the number of priced calls alongside known spend. Select the unpriced step count in **Insights** or the unpriced count in **Overview** to see the affected traces. The **Pricing** filter keeps every sibling step in the trace, including in exports. A run with any unpriced step appears under **Has unpriced steps**. **No cost data** finds timing-only runs. **Fully priced** includes an explicitly recorded zero. Clear numeric cost filters when investigating missing prices. A missing price is different from a recorded $0. Compare the call count with what your app actually sent. TraceMeter cannot count requests outside its instrumentation.

Run `tracemeter prices status` to check for automatic updates. `tracemeter prices history` lists local and cached snapshots, dated overrides and archived files. New SDK and OTLP estimates include `tracemeter.price.source` and `tracemeter.price.as_of`. OpenRouter can supply a provider cost directly. Previously stored traces keep their original amounts.

## Calculate a price

```python
from tracemeter.pricing import PricingEngine

engine = PricingEngine()
print(engine.quote("gpt-4o", 1000, 200, system="openai", cached_tokens=500))
```

Expand a newly estimated step in the timeline to inspect the original token counts, unit prices and subtotals. Older runs and direct provider charges may have only a total. The dashboard never uses today’s prices to reconstruct a missing calculation. **Show raw data** reveals attributes on demand. Raw exports include the rates used, which can be contract-sensitive.

Use `include_breakdown=True` in `engine.quote` for the machine-readable calculation. Each item contains `tokens` and `per_million`. Multiply those numbers and divide by one million to get its charge. Round only the total.

At $2.50 per million regular input tokens, $1.25 per million cached and $10 per million output, this costs $0.003875. `compute_cost` returns just the USD amount. Unknown rates or unsupported combinations return `None`.

- Input counts **include** reads and writes. `cached_tokens` and `cache_write_tokens` are disjoint subsets. `cache_write_1h_tokens` is part of total writes. TraceMeter adds separately reported Anthropic and Bedrock cache counts to the input total. Pass `reasoning_tokens` only for additional tokens excluded from output.
- Use `batch=True` for a batch rate. No batch discount is inferred from concurrency. Long-context pricing uses the highest threshold strictly below the input count and applies to the entire request. Batch and cache rates must be explicitly available for that tier.
- For OTLP, send `gen_ai.usage.input_tokens` and `gen_ai.usage.output_tokens`. Optional fields are `gen_ai.usage.cache_read.input_tokens`, `gen_ai.usage.cache_creation.input_tokens`, `tracemeter.usage.cache_write_1h` and boolean `tracemeter.batch`. Supply `tracemeter.cost.usd` to preserve your own calculation.
- The simulator and suggested model switches apply standard text prices at the same token volume. They do not predict new token counts or apply cache, batch or long-context rules to alternatives. Only one switch per recorded model contributes to potential savings. Other findings may overlap.
- Confirm regional, storage, multimodal, tool, retry and priority fees on your invoice. Missing cache metadata can cause a standard-rate estimate.

## Use a negotiated rate

Save this example as `prices.json`. All values are USD per million text tokens. Set `TRACEMETER_PRICING_PATH` to its absolute path in both the recording process and dashboard, then restart and run `tracemeter doctor --test`. This replaces the entire rate table. To keep other models, start with a copy of [the bundled table](../src/tracemeter/pricing/prices.json).

```json
{
  "schema_version": 1,
  "models": {
    "openai": {
      "gpt-4o": {
        "effective_from": "2025-06-01",
        "input": 2, "output": 8, "cached": 1,
        "batch": {"input": 1, "output": 4},
        "above": {"200000": {"input": 3, "output": 12}},
        "history": [{"effective_from": "2025-01-01", "input": 3, "output": 10}]
      }
    }
  }
}
```

Each date starts a complete schedule. Use `engine.quote("gpt-4o", 1000, 200, system="openai", as_of="2025-03-01")` for a historical lookup. An undated base is the fallback before any dated entry. Optional `write` and `write_1h` set cache creation prices. For local inference you can add an `ollama` model with your measured rates.

`tracemeter prices enable` opts into daily checks of LiteLLM's OpenAI and Anthropic feed. A changed refresh archives the previous validated snapshot in `~/.tracemeter/pricing/history/`. Historical lookups use locally observed dates while updates are enabled. Those dates describe downloads, not provider announcements. Use a dated custom schedule for exact contract dates. A cache from an older release may lack special rates. Run `tracemeter prices refresh` to update it.
