import { $, count, esc, date } from "./ui.js";

const attr = (v) => esc(v ?? "").replaceAll('"', "&quot;");
const field = (key, label, value = "", props = "") =>
  `<label>${label}<input class="control" name="${key}" value="${attr(value)}" ${props}></label>`;
const numeric = (key, label, value, step = "1") =>
  field(
    key,
    label,
    value,
    `type="number" step="${step}" min="${step === "1" ? 1 : 0.000001}" max="1000000000000" placeholder="Optional"`,
  );
const select = (name, label, values, current) =>
  `<label>${label}<select name="${name}" class="control">${Object.entries(
    values,
  )
    .map(
      ([k, v]) =>
        `<option value="${attr(k)}" ${String(current) === k ? "selected" : ""}>${esc(v)}</option>`,
    )
    .join("")}</select></label>`;
const snippet = (code, label = "") =>
  `<div class="copy-row"><div class="line"><strong>${label}</strong><button type="button" data-do="copy">Copy</button></div><pre>${esc(code)}</pre></div>`;
const submit = (label) =>
  `<button type="submit" class="primary">${label}</button>`;
const environments = {
  production: "Production",
  staging: "Staging",
  development: "Development",
};
const clients = {
  auto: "OpenAI or Anthropic",
  gemini: "Google Gemini",
  litellm: "LiteLLM",
  bedrock: "Bedrock",
  ollama: "Ollama",
  openrouter: "OpenRouter",
};
const basis = (p) => (p.basis === "bill" ? "billed" : "traced");
export function forms(ctx) {
  const {
    getData,
    product,
    admin,
    editor,
    post,
    open,
    close,
    error,
    load,
    action,
    go,
    fmt,
    percent,
    diff,
  } = ctx;
  function form(title, body, button, handler) {
    open(title, `<form id="editForm">${body}${submit(button)}</form>`);
    const el = $("#editForm");
    el.onsubmit = async (event) => {
      event.preventDefault();
      $("#problem").hidden = true;
      const btn = el.querySelector('[type="submit"]');
      btn.disabled = true;
      try {
        const values = Object.fromEntries(new FormData(el));
        for (const n of el.querySelectorAll("input[type=number]"))
          values[n.name] = n.value === "" ? null : n.valueAsNumber;
        await handler(values, el);
      } catch (e) {
        error(e.message);
      } finally {
        btn.disabled = false;
      }
    };
    return el;
  }
  async function save(name, values) {
    await post(name, values);
    close();
    await load();
  }
  function edit(key) {
    const p = product(key);
    const env = $("#env").value;
    const setup = !p;
    const title = setup ? "Add a product" : "Product settings";
    const el = form(
      title,
      `${field("name", "Product name", p?.name, 'required maxlength="64" placeholder="Customer support"')}
   ${select("environment", "Environment", environments, p?.environment || (env !== "all" ? env : getData().team ? "production" : "development"))}
   ${setup ? field("key", "Project key", "", "required pattern='[a-z0-9][a-z0-9_\\-]{0,47}' maxlength='48'") : ""}
   <small>${setup ? "Use a different key for each environment. This identifies the product in commands and cannot be changed." : "Project · " + esc(key)}</small>
   ${
     setup
       ? select("next", "Start with", {
           connect: "Connect an application",
           import: "Import billing or usage data",
         })
       : `<div class="dual">${numeric("budget", "Monthly budget (USD)", p.budget, "any")}${select("basis", "Budget and unit costs", { traces: "Traced spend", bill: "Imported bills" }, p.basis)}</div>
   <small>Everyone in this workspace sees warnings at 80% and 100%. Alerts never block calls. Clear the budget to turn them off.</small>`
   }`,
      setup ? "Create product" : "Save changes",
      async (values) => {
        const { next, ...config } = values;
        config.key = key || values.key;
        const result = await post(setup ? "create" : "edit", config);
        if (env !== "all" && config.environment !== env)
          $("#env").value = "all";
        if (setup) $("#month").value = "";
        close();
        await load();
        if (setup && product(config.key)) {
          if (next === "connect") connect(config.key, result.now);
          else importFile(config.key, true);
        }
      },
    );
    if (setup) {
      const f = el.elements;
      let custom = false;
      const slug = () => {
        if (!custom) {
          const base = f
            .namedItem("name")
            .value.toLowerCase()
            .replace(/[^a-z0-9]+/g, "-")
            .replace(/^-|-$/g, "")
            .slice(0, 34);
          f.key.value =
            base +
            (base && f.environment.value !== "production"
              ? "-" + f.environment.value
              : "");
        }
      };
      f.key.oninput = () => {
        custom = !!f.key.value;
      };
      f.namedItem("name").oninput = f.environment.onchange = slug;
    }
  }
  function detail(key) {
    const p = product(key);
    open(
      p.name,
      `<p>${p.environment} · ${esc(key)} · ${getData().month} UTC</p>
   <div class="inset">${p.last ? "Last trace " + date(p.last) : "No trace received yet"}<br>
   ${count(p.priced_calls)} of ${count(p.calls)} calls priced · ${fmt(p.cost)} traced · ${fmt(p.bill)} billed</div>
   ${p.unknown || p.unmeasured ? `<p>${p.unknown} unpriced steps and ${p.unmeasured} runs without cost data. Check usage and model rates before comparing costs.</p>` : ""}
   <p>${p.budget ? `${fmt(p.budget)} monthly budget from ${basis(p)} spend · ${percent(p.budget_pct)} used` : "No workspace budget set."}</p>
   <div class="p-actions">${go(p)}${editor() ? action("connect", "Connect app", key) : ""}
   ${action("charges", "Reconcile charges", key)}${action("units", "Unit costs", key)}
   ${admin() ? action("edit", "Product settings", key) : ""}</div>`,
    );
  }
  function connect(
    key,
    since = getData().now + (performance.now() - getData().receivedAt) / 1000,
  ) {
    const p = product(key),
      team = getData().team;
    const endpoint =
      location.origin + (team ? "/collect/" : "/space/p-") + key + "/v1/traces";
    open(
      "Connect " + p.name,
      `<p>${p.environment} · <code>${key}</code></p>
   ${
     team
       ? `<div class="inset">Use a product ingestion key as <code>TRACEMETER_INGEST_KEY</code> on the server. Never put it in browser code.
   ${
     admin()
       ? `<div class="p-actions">${action("collector", getData().collectors.includes(key) ? "Rotate ingestion key" : "Create ingestion key", key)}
   ${getData().collectors.includes(key) ? action("disable", "Disable", key) : ""}</div>`
       : "Ask your owner for the key."
   }</div>`
       : ""
   }
   <div class="dual">${select("runtime", "Runtime", { python: "Python", node: "Node.js", otel: "OpenTelemetry" })}
   ${select("client", "Client", clients)}</div><div id="code"></div>
   <div class="inset" id="capture" role="status">Waiting for a new model call…</div>
   <div class="p-actions">${action("import", "Import historical data", key, "p-link")}${go(p, "overview", "View product")}</div>`,
    );
    const runtime = $("[name=runtime]"),
      client = $("[name=client]");
    function draw() {
      const provider =
        client.value === "auto" ? "" : " --provider " + client.value;
      const run = `python -m tracemeter run --project ${key} --name task${provider} app.py`;
      client.parentNode.hidden = runtime.value !== "python";
      if (runtime.value === "python") {
        $("#code").innerHTML =
          `<p>Install in the same environment as your app. ${getData().install.endsWith('"."') ? "Run the install from the TraceMeter checkout." : getData().install.includes(".whl") ? "Run the install from the folder with your TraceMeter wheel." : ""} In your app folder, replace <code>app.py</code> with your script. Your normal provider charges apply.</p>
     ${snippet(getData().install, "1. Install TraceMeter")}${snippet(run, "2. Record a run")}
     ${team ? snippet("python -m tracemeter send --project " + key + " --last --endpoint " + endpoint, "3. Send the latest run") + "<small>Shares IDs, step names, timing, status and usage. Keep sensitive data out of names. For ongoing delivery, use OpenTelemetry.</small>" : ""}`;
      } else if (runtime.value === "node") {
        $("#code").innerHTML =
          `<p>Use server-side Node.js 18+. Save the package in your app folder.</p>
     <a class="p-link" href="/portfolio/api/node.tgz" download="tracemeter-node.tgz">Download Node.js SDK</a>
     ${snippet("npm install ./tracemeter-node.tgz", "1. Install SDK")}
     ${snippet(
       `import { createTraceMeter } from "@kazu-labs/tracemeter";
const meter = createTraceMeter({
  endpoint: ${JSON.stringify(endpoint)},${team ? "\n  ingestKey: process.env.TRACEMETER_INGEST_KEY," : ""}
  onError: console.warn
});
await meter.trace("reply", () => generateReply(), {
  provider: "openai", model: "gpt-4o"
});`,
       "2. Wrap a function returning usage",
     )}<small>Replace the function, provider and model with yours.</small>`;
      } else {
        $("#code").innerHTML =
          `<p>Use an OTLP HTTP trace exporter. Choose JSON, or install the server’s otlp extra for protobuf.</p>
    ${snippet(endpoint, "Trace endpoint")}${team ? snippet("Authorization: Bearer YOUR_INGESTION_KEY", "HTTP header") : ""}
    <small>Include gen_ai.request.model and gen_ai.usage.input_tokens / output_tokens on model steps.</small>`;
      }
    }
    runtime.onchange = client.onchange = draw;
    draw();
    const box = $("#capture");
    async function poll() {
      if (!box.isConnected || !$("dialog").open) return;
      try {
        const res = await fetch(
          "/portfolio/api/status/" + key + "?since=" + since,
          { cache: "no-store" },
        );
        if (res.status === 401) return load();
        if (!res.ok) throw Error();
        const result = await res.json();
        if (!box.isConnected) return;
        if (result.id && result.calls) {
          box.innerHTML = `<strong>${count(result.calls)} model call${result.calls === 1 ? "" : "s"} received</strong> · ${result.priced} priced · ${result.priced ? fmt(result.cost) : "No estimate yet"}<div class="p-actions">${go(p, "traces", "Inspect run", { run: result.id })}</div>`;
          await load();
          return;
        }
        box.textContent = result.id
          ? "Timing recorded. Waiting for a supported model call…"
          : "Waiting for a new model call…";
      } catch {
        box.textContent =
          "Cannot check capture. Verify the connection or sign in again.";
      }
      setTimeout(poll, 2000);
    }
    poll();
  }
  function charges(key) {
    const p = product(key);
    open(
      "Reconcile charges",
      `<p>${esc(p.name)} · ${getData().month} UTC</p>
    <div class="inset">Billed ${fmt(p.bill)} · Traced ${fmt(p.cost)} · Difference ${diff(p.gap)}</div>
    ${p.charges.map((c) => `<div class="line"><div><strong>${esc(c.source)} · ${c.kind === "bill" ? "Billed" : "Usage estimate"}</strong><small>${c.days} days · ${c.first} – ${c.last}</small></div>${fmt(c.amount)}</div>`).join("")}
    ${p.bill != null && p.basis === "traces" && admin() ? `<p>Want budgets and unit costs based on your bill? Choose <strong>Imported bills</strong> in ${action("edit", "Product settings", key, "p-link")}.</p>` : ""}
    <p>Check that the dates and accounts match. Discounts, missing calls, non-token fees or partial exports can explain differences. Usage estimates use current rates and are kept separate.</p>
    <div class="p-actions">
    ${p.bill != null && p.basis === "bill" ? action("units", editor() ? "Calculate unit costs" : "View inputs", key, "primary") : ""}
    ${editor() ? action("import", "Import billing or usage", key) : ""}
    ${admin() && p.basis === "bill" ? action("edit", "Product settings", key) : ""}</div>`,
    );
  }
  function importFile(key, firstImport = false) {
    const month = getData().month;
    const choices = Object.fromEntries(
      getData()
        .products.filter((p) => !p.unavailable)
        .map((p) => [p.key, p.name + " · " + p.environment + " · " + p.key]),
    );
    if (!Object.keys(choices).length)
      return error("Create an available product first.");
    const el = form(
      "Import billing or usage",
      `${select("key", "Product", choices, key)}
   ${field("source", "Provider account", "openai", 'required maxlength="64"')}
   <small>Reuse the same account name for updates. Upload one product and account per file, with complete daily totals.</small>
   <label>CSV or OpenAI daily costs JSON<input type="file" name="file" required accept=".csv,.json"></label>
   <details><summary>File formats and templates</summary>
   <p>UTC dates, USD only. Use either daily charges or standard input and output token counts. A usage file estimates cost at current rates.</p>
   <pre>date,cost_usd\n${month}-01,12.50</pre><pre>date,model,input_tokens,output_tokens\n${month}-01,gpt-4o,1000,200</pre>
   <a class="p-link" download="daily-costs.csv" href="data:text/csv,date%2Ccost_usd%0A">Download CSV header</a></details>
   <div id="preview" class="inset" hidden></div>`,
      "Preview import",
      async (values, el) => {
        if (values.file.size > 1500000)
          throw Error("Choose a file under 1.5 MB.");
        const text = await values.file.text();
        const body = { key: values.key, source: values.source, text };
        if (review) {
          if (
            review.body.text !== text ||
            review.body.source !== body.source ||
            review.body.key !== body.key
          )
            throw Error("Preview the new file first.");
          const result = await post("import", {
            ...body,
            confirm: review.confirm,
            use_bill: values.use_bill === "on",
          });
          $("#month").value = result.last.slice(0, 7);
          location.hash = "billing";
          close();
          await load();
          charges(body.key);
        } else {
          const result = await post("import", body);
          if (!el.isConnected) return;
          const box = $("#preview");
          box.hidden = false;
          box.innerHTML = `<strong>${fmt(result.amount)} ${result.kind === "bill" ? "billed" : "estimated"}</strong> · ${result.records} records · ${result.days} days<br>${result.first} – ${result.last}<br>${result.replaced} existing daily totals (${fmt(result.previous)}) will be replaced. Traces stay unchanged.`;
          const current = product(body.key);
          if (admin() && result.kind === "bill" && current.basis !== "bill") {
            const suggested =
              firstImport === true &&
              current.key === key &&
              !current.last &&
              !current.budget;
            box.insertAdjacentHTML(
              "beforeend",
              `<label class="bill-choice"><input type="checkbox" name="use_bill" ${suggested ? "checked" : ""}>Use bills for this product’s budgets and unit costs across all months</label>`,
            );
          }
          review = { body, confirm: result.confirm };
          el.querySelector("[type=submit]").textContent = "Confirm import";
        }
      },
    );
    let review;
    el.oninput = (event) => {
      if (event.target.name === "use_bill") return;
      review = null;
      $("#preview").replaceChildren();
      $("#preview").hidden = true;
      el.querySelector("[type=submit]").textContent = "Preview import";
    };
  }
  function units(key) {
    const p = product(key),
      v = p.volumes,
      month = getData().month;
    const amounts = `<p>${esc(p.name)} · ${month} UTC · ${basis(p)} spend</p>
    ${(p.basis === "bill" ? p.bill : p.cost) == null ? `<p>No ${basis(p)} spend available. ${admin() ? action("edit", "Choose a cost source", key, "p-link") : "Ask the owner to check the cost source."}</p>` : ""}`;
    if (!editor())
      return open(
        "Business inputs",
        amounts +
          `<p>Customers ${v.customers ?? "—"} · Chats ${v.conversations ?? "—"} · Documents ${v.documents ?? "—"} · Revenue ${fmt(v.revenue)}</p>`,
      );
    form(
      "Monthly business inputs",
      amounts +
        `<small>Enter totals covering the same month and product. Leave unknown values blank. Each rate divides the full spend by one count.</small><div class="dual">
  ${numeric("customers", "Active customers", v.customers)}${numeric("conversations", "Conversations", v.conversations)}</div>
  <div class="dual">${numeric("documents", "Documents", v.documents)}${numeric("revenue", "Revenue (USD)", v.revenue, "any")}</div>`,
      "Calculate unit costs",
      async (values) => {
        await save("volumes", { key, month, ...values });
        location.hash = "business";
      },
    );
  }
  function suggestion(id) {
    const [key, i] = id.split(":"),
      p = product(key),
      s = p.opportunities[i];
    open(
      "Review estimate",
      `<p>${esc(p.name)} · ${getData().month} · ${count(s.calls)} measured calls</p>
  <div class="inset"><strong>${fmt(s.saved)} potential savings</strong><br>${esc(s.model)} → ${esc(s.target)}</div>
  <p>We applied the alternative’s standard text rates to the same input and output counts. Speed, features, cache pricing and quality may change. No model is switched automatically.</p>
  ${editor() ? "<p>Compare quality opens a sample evaluation. Load results from your own test cases before deciding.</p>" : ""}
  <div class="p-actions">${go(p, "traces", "Review affected runs", { model: s.model })}${go(p, "insights", "Compare quality", { quality: 1 })}</div>
  ${editor() ? `<h3>Measure the result</h3><p>Before switching, save this month’s average cost per run as the baseline for this product. Replay equivalent tasks after your change.</p>${p.tracking ? "Tracking already active. See Savings." : action("track", "Start tracking", id)}` : ""}`,
    );
  }
  function reports() {
    const v = getData();
    open(
      "Workspace reports",
      `<p>Export the selected month and environment. Reports include product names and aggregate spending. Review before sharing.</p>
  <a class="primary" download href="/portfolio/api/report?month=${v.month}&environment=${v.environment}">Download HTML report</a>
  <h3>Scheduled snapshots · ${v.settings.schedule}</h3>
  <p>All products, month to date. The latest 52 snapshots are kept here while the server runs.</p>
  ${v.reports.map((r) => `<div class="line">${date(r.created)}<a class="p-link" href="/portfolio/api/report?saved=${r.id}" download>Download HTML</a></div>`).join("")}
  ${admin() ? action("settings", "Manage schedule") : ""}`,
    );
  }
  function settings() {
    const v = getData(),
      cfg = v.settings;
    const el = form(
      "Workspace settings",
      `${field("name", "Workspace name", cfg.name, 'required maxlength="64"')}
  ${select("schedule", "Save in Reports", { off: "No schedule", daily: "Daily · midnight UTC", weekly: "Mondays · midnight UTC" }, cfg.schedule)}
  ${
    v.team
      ? `${select("retention", "Automatically delete old data", { 0: "Never", 30: "After 30 days", 90: "After 90 days", 180: "After 180 days", 365: "After 365 days" }, cfg.retention)}
  <div id="confirm" hidden><p class="warn">Permanently deletes old runs, bills, business inputs, snapshots and savings baselines. Back up the workspace first.</p>${field("confirm", "Type DELETE to confirm")}</div>`
      : ""
  }`,
      "Save settings",
      (values) =>
        save("settings", {
          ...values,
          retention: Number(values.retention || 0),
        }),
    );
    if (v.team) {
      const period = el.elements.retention;
      period.onchange = () =>
        ($("#confirm").hidden =
          Number(period.value) === cfg.retention || !Number(period.value));
      el.insertAdjacentHTML(
        "afterend",
        `<h3>Team access</h3>${v.members.map((m) => `<div class="line"><div>${esc(m.name)}<small>${m.role}${m.expires ? (m.expires > v.now ? " · Invited" : " · Expired") : ""}</small></div>${m.id === 1 ? "" : action("revoke", "Revoke", m.id)}</div>`).join("")}${action("invite", "Invite member")}`,
      );
    }
  }
  function secret(title, key, hint, project) {
    open(
      title,
      `<p>${esc(hint)}</p>${snippet(key, "Private key")}${project ? action("connect", "Continue setup", project, "primary") : action("done", "Done", "", "primary")}`,
    );
  }
  function invite() {
    form(
      "Invite member",
      field("name", "Member name", "", "required maxlength=64") +
        select("role", "Role", {
          viewer: "Viewer · summaries and reports",
          editor: "Editor · traces, imports and inputs",
        }) +
        "<small>Access applies to every product in this workspace.</small>",
      "Create invitation",
      async (values) => {
        const r = await post("invite", values);
        await load();
        secret(
          "One-time invitation",
          r.key,
          "Share this key privately with " +
            values.name +
            " and send them " +
            location.origin +
            "/portfolio. It expires in 24 hours.",
        );
      },
    );
  }
  async function collector(key) {
    if (
      getData().collectors.includes(key) &&
      !confirm(
        "Replace the current key? Existing collectors will stop until updated.",
      )
    )
      return;
    const r = await post("collector", { key });
    await load();
    secret(
      "Ingestion key",
      r.key,
      "Save this key as TRACEMETER_INGEST_KEY in your server environment. It only accepts writes for " +
        key +
        ". It will appear once.",
      key,
    );
  }
  return {
    add: () => edit(),
    edit,
    detail,
    connect: (key) => connect(key),
    charges,
    import: (key) => importFile(key),
    units,
    reports,
    settings,
    invite,
    secret,
    suggestion,
    collector,
    done: close,
    async copy(_, button) {
      const code = button.closest(".copy-row").querySelector("pre");
      try {
        await navigator.clipboard.writeText(code.textContent);
        button.textContent = "Copied";
      } catch {
        getSelection().selectAllChildren(code);
        button.textContent = "Selected";
      }
      setTimeout(() => (button.textContent = "Copy"), 1700);
    },
    async track(id) {
      const [key, i] = id.split(":");
      await save("track", {
        key,
        month: getData().month,
        model: product(key).opportunities[i].model,
      });
      location.hash = "savings";
    },
    stop(key) {
      if (confirm("Remove this saved comparison? Existing runs are kept."))
        return save("track", { key, month: getData().month, model: null });
    },
    async disable(key) {
      if (confirm("Disable this ingestion key?")) {
        await save("collector", { key, disable: true });
        connect(key);
      }
    },
    async revoke(id) {
      if (confirm("Revoke this member’s key, invitation and all sessions?")) {
        await save("revoke", { member: Number(id) });
        settings();
      }
    },
  };
}
