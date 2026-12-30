# Compare the cost of multiple products

**Available in this checkout.** Install from the repository root in an isolated Python environment and start the local launcher.

```sh
python -m pip install .
tracemeter
```

Choose **Manage products**. Existing named projects appear automatically under Development. The unnamed Local DB, sample runs and arbitrary database paths stay separate. The local launcher has no sign-in. Keep it on loopback.

![Example workspace comparing three simulated products by traced spend, prior month, bills, calls, errors and potential savings](products.png)

## Get a first result without instrumenting an app

1. Choose **Add product**. Enter a name, select **Production**, and choose **Import billing or usage data**. Give every environment its own key, such as `support` and `support-staging`.
2. Save the following example as `costs.csv`. Use a disposable product for this exercise. Leave real invoices out until you're ready to work with them.

```csv
date,cost_usd
2026-06-01,40
2026-06-02,60
```

3. Set the account to `example`. Preview the two days. Leave **Use bills for this product’s budgets and unit costs** checked and confirm the `$100` import. The workspace opens June 2026 automatically.
4. Choose **Calculate unit costs**. Enter 250 conversations and `2000` for revenue. You'll see **$0.40 per conversation** and **5% of revenue**.
5. Open **Products → Details → Product settings** and set a `$120` monthly budget. You should see an 83.3% warning. Add another product to compare the same period.

### Working with real bills

Use **Billing → Import file**. Export one product and provider account at a time. Use complete daily totals, UTC dates, nonnegative USD amounts, and the same account label for future updates. Review the date range, total and replaced days before confirming.

| File | Required data |
| --- | --- |
| Daily costs CSV | `date,cost_usd` or `start_time,amount_value,amount_currency` |
| OpenAI daily costs JSON | A complete `data` array with each bucket's `start_time` in Unix seconds and `results[].amount.value` and `currency`. Combine paginated results into a single export first. |
| Token usage CSV | `date,model,input_tokens,output_tokens` and optionally `provider`. Estimates use current standard rates. Use actual bills for discounts, caching, batch rates or historical prices. |

Upload UTF-8 files of up to 1.5 MB and 10,000 records. The server accepts up to 2 MB including JSON encoding. An optional `product` column must match the selected key. Split files containing multiple `project_id` values. If you use several accounts, give each a unique label to avoid overwriting charges.

Rows for the same day are summed. Confirmation replaces only the supplied days for that product, account and file type. Import a corrected daily total, including zero, to fix an error. Changing the account label creates a separate source, which **adds** to that type's total. TraceMeter stores daily amounts and account labels. It doesn't save the original file, connect to provider billing APIs or require provider keys.

Owners can choose whether to use bills for budgets and unit costs when confirming an import. The choice applies to every month for that product. It starts checked only when creating a new product through the billing flow. Change it later in **Product settings**. Token estimates stay separate.

**Reconcile** compares the month's bill with the month's known trace costs. Check the covered dates and accounts first. Partial files, missing calls and discounts can all affect the difference. Bill, trace and usage totals can overlap and are always shown separately.

## Connect an application

Choose **Details → Connect app**. Leave the window open while you run one request. Follow the generated instructions for Python, server-side Node.js or an OTLP HTTP exporter. The status shows model calls, pricing coverage and a link to the captured run. For Python, install TraceMeter in your app environment and run this from your app directory.

```sh
python -m tracemeter run --project support --name reply app.py
```

Replace `app.py` with your script. Your app makes its normal provider calls and can incur charges. For a simulated run, use [the offline example](../examples/offline.py) with the OpenAI extra installed. If you only see timing, check the selected client and [integration guide](integrations.md). Use the matching project key for every process.

## Decide what to change

- **Products** orders the selected environment by known traced spend. Change compares the selected UTC month with the full preceding month. A partial month can distort this comparison. The dashboard hides the percentage change when either month has incomplete pricing. Bookmark the page to keep the selected month, environment and tab. The activity time is the latest trace across all dates.
- **Unit costs** divides the selected spend by each monthly business total. Enter counts for the same product and period. Revenue share is 100 times spend divided by revenue. Cost per success includes failed attempts in spend and counts completed runs without errors as successes. Unknown or incomplete trace costs leave rates blank when traces are the selected source.
- **Savings → Review estimate** applies lower standard text rates to observed token counts. Review the affected runs and use **Compare quality → Open results** with [your own evaluation](evaluation.md). The built-in sample uses fictional models. Nothing changes automatically.
- **Start tracking** saves the selected month's average fully priced run cost for this product. Make the change in your app and rerun comparable work. The comparison uses all product runs since tracking began, across months. Estimated change equals the old average minus the new average, multiplied by the new run count. A change in workload can move this number even if you keep the same model. Stop tracking to clear the comparison.
- In **Workspace → Save in Reports**, pick daily at midnight UTC or weekly on Mondays. Open **Reports** to download an HTML summary or see the latest 52 snapshots. The process must run to generate reports. On restart it processes one missed deadline. Scheduled snapshots cover all products for the month containing the instant just before the deadline, using the data available when generated. Review names and amounts before sharing.

Workspace settings, imports and reports live in `~/.tracemeter/workspace.db`. Product traces live in `~/.tracemeter/projects/`. Use the same keys consistently. Deleting a trace file does not erase workspace metadata. Budgets here are shared within the workspace. The individual local dashboard's browser budget remains independent. At 80% and 100% of the selected monthly budget the workspace shows in-app alerts. It refreshes about once a minute while visible and idle. Alerts never block traffic or send email.

## Run a private team workspace

This optional server is for a **single trusted organization on a single host**. It runs one process with local SQLite storage. Pilot it on a private network. Use a dedicated unprivileged OS account and protect the storage directory and secrets. Do not publish the unauthenticated local launcher.

For a loopback trial, generate a key with `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Store it in a password manager, then provide it as `TRACEMETER_ADMIN_KEY`. For example, in Bash use a hidden prompt.

```sh
read -rs -p "Owner key " TRACEMETER_ADMIN_KEY
export TRACEMETER_ADMIN_KEY
tracemeter team --directory "$HOME/tracemeter-data"
```

Open [the team workspace](http://127.0.0.1:8787/portfolio) and sign in with the owner key. Keep the same key for restarts. Changing it invalidates previous owner sessions. This instance uses a dedicated `tracemeter-team/` subdirectory and starts empty. Local projects are never uploaded automatically.

For team access, put the loopback service behind a private HTTPS reverse proxy on a dedicated hostname. Pass `--origin https://traces.example.com` with your actual origin, without a path or trailing slash. Preserve the original Host, Origin and Authorization headers. Terminate TLS at the proxy, restrict network access, rate-limit sign-in and ingestion, and keep credentials and request bodies out of logs. Use a secret manager in deployment. The proxy must support the 2 MB request limit. Keep one process per data directory.

| Role | Permissions across all products |
| --- | --- |
| Viewer | Read summaries, including revenue and account labels, and download reports |
| Editor | Viewer access plus inspect and export individual traces, import data, edit business totals and manage savings comparisons |
| Owner | Editor access plus manage products, budgets, schedules, retention, members and ingestion keys |

Choose **Workspace → Invite member** and privately share the URL and single-use key. Invitations expire after 24 hours. New members must save the personal key shown once after sign-in. Browser sessions last 12 hours. Revoke a member to invalidate their key and sessions, then reinvite if needed. There is no per-product read isolation. Use separate servers for groups that must not see one another's data.

### Send measurements

Create a product on the team server, then choose **Connect app → Create ingestion key**. Save it as `TRACEMETER_INGEST_KEY` in the application environment. It only writes to that product. Rotate or disable it from the same dialog. Never put this key in browser JavaScript or a repository.

To send one locally recorded Python run, verify the project and destination. For concurrent applications prefer `--trace TRACE_ID` over `--last`.

```sh
python -m tracemeter send --project support --last --endpoint https://traces.example.com/collect/support/v1/traces
```

The command sends step names, IDs, relationships, timing, status, model, usage and pricing metadata. It omits arbitrary attributes and exception messages. Use static names and identifiers without customer data. For continuous delivery use the [Node.js SDK](../sdk/js/README.md) or an OTLP HTTP exporter with `Authorization: Bearer YOUR_INGESTION_KEY` at the same endpoint. Configure exporters to remove sensitive fields **before transmission**. The team receiver discards unrecognized attributes before storage. It accepts OTLP JSON and, with the server's `otlp` extra installed, protobuf. Send uncompressed batches of up to 1,000 spans and 2 MB. Keep clocks synchronized.

### Backups and retention

Stop the service and back up the complete private data directory before upgrading or enabling cleanup. To restore, stop the service, restore the entire directory with its original permissions and restart with the intended owner key. Protect backups like the live database. They include member, session and ingestion credential hashes.

Retention defaults to **Never**. An owner can select 30, 90, 180 or 365 days and must type `DELETE` to enable or change automatic deletion. Maintenance runs on startup and daily. It removes whole traces whose latest step predates the cutoff, old daily charges, completed old months of business inputs, expired comparisons and old report snapshots. Newer snapshots can still contain earlier aggregate amounts. Cleanup does not scrub backups or downloaded reports. Disable retention to stop future cleanup.
