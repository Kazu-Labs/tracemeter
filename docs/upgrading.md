# Upgrading to 0.11

1. Stop writers and the dashboard. Locate each database with `tracemeter where`, adding `--project NAME` or `--db PATH` as needed. Keep a SQLite backup before upgrading. Raw exports can contain sensitive details.
2. In the Python environment used by the application, install the new wheel or run `python -m pip install --upgrade .` from a checkout. Check `python -m tracemeter --version` and `python -m tracemeter doctor --test`.
3. Open the same database and confirm a previous trace and saved baseline. No conversion is needed from 0.10. Existing prices stay unchanged. If using automatic prices, refresh once to fetch supported cache and batch fields.
4. Record one known workload. Confirm the expected number of model calls, usage and estimates. Partial usage can now leave a call unpriced. Recreate both sides of a comparison with equivalent instrumentation. Use `tracemeter check --require-model-calls` to detect missing capture.

## Compatibility

The supported Python entry points are exported by `tracemeter`, including `trace`, `span`, `Tracer`, `compute_cost` and the client wrappers. Use `tracemeter.pricing.PricingEngine.quote` for source and date information. CLI automation should consume `--json` and tolerate added keys. The dashboard’s private routes, SQLite tables, JavaScript middleware and evaluation format can still evolve before 1.0. Pin a tested version for automation.

## Release checks

- Run Python and Node tests. Build the wheel and source archive, check the wheel with `python scripts/check_package.py dist/*.whl` and open a copy of a previous database. Verify span contents, totals, baselines and exports.
- With Playwright and Chromium, run `python scripts/check_workspace.py` and `python scripts/check_live.py`. Start `tracemeter demo` in a second terminal and run `python scripts/check_dashboard.py http://127.0.0.1:8765`.
- Give first-time users a clean installation. Observe whether they can record a call, explain its price, identify one saving and validate a model change without coaching. Track time and points of confusion with consent. Confirm usability with people before declaring a stable release.
