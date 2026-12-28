import { $, esc, count, icon, money, ms } from "./ui.js";

import { detail } from "./details.js";
import { quality } from "./quality.js";

const pct = (n) => Number((100 * n).toFixed(1)) + "%";
const summaryMoney = (n) => (n >= 0.01 ? "$" + n.toFixed(2) : money(n));
const plural = (n, noun) => count(n) + " " + noun + (n === 1 ? "" : "s");

// Use option indices so model and trace names are never used as HTML attributes.
function options(select, labels, selected = 0) {
  select.replaceChildren(...labels.map((label, i) => new Option(label, i)));
  select.selectedIndex = selected;
}
function field(id, label) {
  return `<label class="analysis-field">${label}<span class="control"><select id="${id}"></select>${icon("down")}</span></label>`;
}

function findings({ driver, trend, failure, pipelines }, showTraces) {
  const items = [];
  if (driver) {
    items.push([
      "dollar",
      "Top spender",
      pct(driver.cost / driver.total),
      `${esc(driver.name)} accounts for ${summaryMoney(driver.cost)} of known spend.`,
      driver.name,
    ]);
  }
  if (trend) {
    items.push([
      "clock",
      "Median latency",
      pct(Math.abs(trend.after_ms / trend.before_ms - 1)) +
        (trend.after_ms < trend.before_ms ? " faster" : " slower"),
      `${esc(trend.name)} went from ${ms(trend.before_ms)} to ${ms(trend.after_ms)} across two groups of ${trend.size} successful runs.`,
      trend.name,
    ]);
  }
  if (failure) {
    items.push([
      "error",
      "Most failures",
      plural(failure.count, "run"),
      `${esc(failure.name)} had the most failed runs. Inspect the failing steps.`,
      failure.name,
      true,
    ]);
  }
  if (!items.length) {
    const first = pipelines.reduce((a, b) => (a.runs >= b.runs ? a : b));
    items.push([
      "layers",
      "Most active",
      plural(first.runs, "run"),
      `Explore the latest traces for ${esc(first.name)}.`,
      first.name,
    ]);
  }
  const box = $("#findings");
  box.innerHTML = items
    .map(
      ([key, title, metric, detail]) => `
    <button class="card finding"><span>${icon(key)}${title}${icon("right")}</span>
    <strong>${metric}</strong><small>${detail}</small></button>`,
    )
    .join("");
  items.forEach(
    (item, i) => (box.children[i].onclick = () => showTraces(item[4], item[5])),
  );
}

function simulator({ sources, rates, skipped }) {
  const box = $("#simulator");
  box.innerHTML = "<h2>Cost simulator</h2>";
  if (!sources.length || !rates.length) {
    box.insertAdjacentHTML(
      "beforeend",
      "<p>Record a priced generation call with input and output tokens to estimate a model switch.</p>",
    );
    return;
  }
  box.insertAdjacentHTML(
    "beforeend",
    `
    <div class="fields">${field("fromModel", "Recorded model")}${field("toModel", "Try instead")}</div>
    <label class="volume">Monthly calls
      <input id="monthlyCalls" type="text" inputmode="numeric" autocomplete="off" placeholder="Use recorded calls" />
    </label>
    <div id="estimate" aria-live="polite"></div>
    <small>Uses average recorded cost and token counts per call. Alternatives use standard text rates without cache, batch or context discounts. Quality and speed may differ. No model calls are made.</small>
    ${skipped ? `<small>${plural(skipped, "call")} excluded across models because cost or token data is missing.</small>` : ""}`,
  );
  const from = $("#fromModel"),
    to = $("#toModel"),
    volume = $("#monthlyCalls");
  options(
    from,
    sources.map((s) => s.model),
  );
  function choose() {
    const src = sources[from.selectedIndex];
    const alternatives = rates.filter((r) => r.model !== src.model);
    const preferred = alternatives.findIndex((r) => r.model === "gpt-4o-mini");
    options(
      to,
      alternatives.map((r) => r.model + " · " + r.provider),
      Math.max(0, preferred),
    );
    to.disabled = !alternatives.length;
    function estimate() {
      const rate = alternatives[to.selectedIndex];
      const result = $("#estimate");
      if (!rate) {
        result.textContent =
          "Add another generation model to your price table to compare.";
        return;
      }
      const raw = volume.value.trim();
      const monthly = raw !== "";
      const calls = monthly ? Number(raw.replaceAll(",", "")) : src.calls;
      const invalid = monthly && !validVolume(raw);
      volume.setAttribute("aria-invalid", String(invalid));
      if (invalid) {
        result.textContent =
          "Enter 1 to 1,000,000,000 calls or clear the field to use recorded calls.";
        return;
      }
      const scale = calls / src.calls;
      const baseline = src.cost * scale;
      const cost =
        ((src.inputs * rate.input + src.outputs * rate.output) / 1e6) * scale;
      const delta = cost - baseline;
      const max = Math.max(cost, baseline) || 1;
      const bar = (
        label,
        amount,
        kind,
      ) => `<div class="bar-label">${label}<b>${money(amount)}</b></div>
        <div class="bar ${kind}"><span style="width:${(100 * amount) / max}%"></span></div>`;
      const change =
        Math.abs(delta) < 1e-8
          ? "No change"
          : (baseline
              ? pct(Math.abs(delta) / baseline)
              : money(Math.abs(delta))) + (delta < 0 ? " less" : " more");
      result.innerHTML = `<small>${plural(src.calls, "call")} · ${count(src.inputs)} input and ${count(src.outputs)} output tokens</small>
        ${bar(monthly ? "Current / month" : "Recorded", baseline, "original")}${bar(monthly ? "Alternative / month" : "Estimated", cost, "alternate")}
        <div class="savings"><strong class="${delta < 0 ? "positive" : ""}">${change}</strong>
        ${src.cost && Math.abs(delta) >= 1e-8 ? `<span>${money(Math.abs(delta))} ${delta < 0 ? "saved" : "extra"}${monthly ? " / month" : ""}</span>` : ""}</div>`;
    }
    volume.oninput = estimate;
    to.onchange = estimate;
    estimate();
  }
  from.onchange = choose;
  choose();
  return (item) => {
    from.selectedIndex = sources.findIndex((s) => s.model === item.model);
    volume.value = "";
    choose();
    to.selectedIndex = rates
      .filter((r) => r.model !== item.model)
      .findIndex(
        (r) => r.model === item.target && r.provider === item.provider,
      );
    to.onchange();
    to.focus({ preventScroll: true });
    box.scrollIntoView({ block: "center" });
  };
}

function compareGroups(pipelines, task) {
  const box = $("#groups");
  box.innerHTML = `<div class="heading"><h2>Compare groups</h2></div>
    <div id="groupInputs" class="fields">${field("groupA", "Group A")}${field("groupB", "Group B")}</div>
    <div id="groupResult" aria-live="polite"></div>`;
  const a = $("#groupA"),
    b = $("#groupB");
  const byPipeline = !task;
  const groups = task ? task.groups : pipelines;
  const labels = groups.map((g) =>
    byPipeline
      ? g.name
      : g.period || g.models.join(" + ") || "No generation model",
  );
  const result = $("#groupResult");
  $("#groupInputs").hidden = groups.length < 2;
  if (groups.length < 2) {
    result.innerHTML =
      "<p>Record at least two runs of this task to compare earlier and recent runs.</p>";
    return;
  }
  options(a, labels);
  options(b, labels, 1);
  function draw() {
    const left = groups[a.selectedIndex],
      right = groups[b.selectedIndex];
    const row = (name, metric, fmt, unit = "") => {
      const x = metric(left),
        y = metric(right);
      let change = "—";
      if (x != null && y != null) {
        const diff = unit ? y - x : x ? y / x - 1 : y ? null : 0;
        if (diff != null)
          change =
            (diff > 0 ? "+" : diff < 0 ? "−" : "") +
            pct(Math.abs(diff)).replace("%", unit || "%");
      }
      return `<tr><td>${name}</td><td>${x == null ? "—" : fmt(x)}</td><td>${y == null ? "—" : fmt(y)}</td><td>${change}</td></tr>`;
    };
    result.innerHTML = `<div class="scroll"><table><thead><tr><th>Per run</th><th>A · ${plural(left.runs, "run")}</th><th>B · ${plural(right.runs, "run")}</th><th>Change</th></tr></thead>
        <tbody>${row("Avg. cost", (g) => g.avg_cost, money)}
        ${row("Median latency", (g) => g.median_ms, ms)}
        ${row("P95 latency", (g) => g.p95_ms, ms)}
        ${row(
          "Avg. tokens",
          (g) => g.avg_tokens,
          (n) => count(Math.round(n)),
        )}
        ${row("Error rate", (g) => g.errors / g.runs, pct, " pp")}</tbody></table></div>
        <small>Whole runs · B relative to A · Error change in percentage points.</small>
        ${left.period ? "<small>Equal halves by start time. An odd middle run is left out.</small>" : ""}
        ${[left, right].some((g) => g.priced !== g.runs) ? `<small>Priced runs: A ${left.priced}/${left.runs} · B ${right.priced}/${right.runs}</small>` : ""}
        ${Math.min(left.runs, right.runs) < 5 ? "<small>Small sample. Interpret differences with care.</small>" : ""}`;
  }
  let previousA = 0,
    previousB = 1;
  a.onchange = b.onchange = (e) => {
    if (a.selectedIndex === b.selectedIndex) {
      if (e.target === a) b.selectedIndex = previousA;
      else a.selectedIndex = previousB;
    }
    previousA = a.selectedIndex;
    previousB = b.selectedIndex;
    draw();
  };
  draw();
}
export function renderInsights(data, showTraces, reviewPricing) {
  const previous = [
    ...document.querySelectorAll("#insights select, #insights input"),
  ].map((el) => [el.id, el.selectedOptions?.[0]?.text ?? el.value]);
  findings(data, showTraces);
  const coverage = $("#coverage");
  coverage.hidden = !(data.unknown || data.totals.unmeasured);
  if (!coverage.hidden) {
    coverage.textContent = "";
    for (const [type, n] of [
      ["unpriced", data.unknown],
      ["unmeasured", data.totals.unmeasured],
    ]) {
      if (!n) continue;
      const link = document.createElement("button");
      link.className = "plain pricing-link";
      link.textContent =
        type === "unpriced"
          ? "Review " + plural(n, "unpriced step")
          : "Review " + plural(n, "run") + " without cost data";
      link.onclick = () => reviewPricing(type);
      coverage.append(link);
    }
    coverage.append("Cost averages exclude affected runs.");
  }
  let preview;
  const scopes = [...data.pipelines];
  if (scopes.length > 1) scopes.push({ name: "All tasks", ...data.totals });
  taskCost(scopes, (index) => {
    const task = data.pipelines[index];
    preview = simulator({ ...(task || data), rates: data.rates });
    compareGroups(data.pipelines, task);
  });
  // Suggestions cover the full date range. Open the task containing all
  // suggested calls, or the combined view when they span several tasks.
  advice(
    data,
    (item) => {
      const task = $("#task");
      const index = data.pipelines.findIndex((p) =>
        p.sources.some((s) => s.model === item.model && s.calls === item.calls),
      );
      task.selectedIndex = index < 0 ? scopes.length - 1 : index;
      task.onchange();
      preview(item);
    },
    showTraces,
  );
  for (const [id, value] of previous) {
    const el = document.getElementById(id);
    if (!el) continue;
    if (el.options) {
      const index = [...el.options].findIndex((o) => o.text === value);
      if (index >= 0 && el.selectedIndex !== index) {
        el.selectedIndex = index;
        el.dispatchEvent(new Event("change"));
      }
    } else {
      el.value = value;
      el.dispatchEvent(new Event("input"));
    }
  }
}

function recommendation(item) {
  switch (item.kind) {
    case "switch":
      return [
        `Compare ${item.target} with ${item.model}`,
        `Reprice ${plural(item.calls, "call")} using standard text rates. Speed and quality may change.`,
        "See estimate",
      ];
    case "input":
      return [
        "Review a large input",
        `${item.model} received ${count(item.peak)} input tokens in ${item.name}. Check for unnecessary context or repeated history.`,
        "Inspect run",
      ];
    case "repeat":
      return [
        "Check repeated calls",
        `${item.step} called ${item.model} ${item.count} times in one run for ${money(item.cost)}. Check for retries or work you can reuse.`,
        "Inspect run",
      ];
    case "spike":
      return [
        "Investigate a cost spike",
        `The latest ${item.name} run cost ${money(item.latest)}. The previous five had a median cost of ${money(item.median)}. Check token counts and retries.`,
        "Inspect run",
      ];
    case "regression": {
      const labels = {
        avg_cost_usd: "cost per run",
        p95_ms: "P95 latency",
        error_rate_pct: "error rate",
      };
      const changes = Object.entries(item.metrics)
        .map(
          ([metric, row]) =>
            `${labels[metric]} +${Number(row.change.toFixed(1))}${row.unit}`,
        )
        .join(", ");
      return [
        `Check recent changes in ${item.name}`,
        `Latest ${item.size} runs versus the previous ${item.size} · ${changes}. Compare similar workloads before drawing conclusions.`,
        "View traces",
      ];
    }
  }
}

function advice(
  { recommendations: items, totals, potential_savings: savings },
  preview,
  showTraces,
) {
  const box = $("#advice");
  box.hidden = false;
  const priced = totals.calls
    ? `${pct(totals.priced_calls / totals.calls)} priced · ${count(totals.priced_calls)} of ${plural(totals.calls, "call")}`
    : "No model calls recorded";
  const spend = totals.measured
    ? `${money(totals.cost_usd)} known spend`
    : "No cost data";
  const headline =
    savings > 0
      ? `${money(savings)} in potential savings`
      : "Review your workload";
  const expand = box.querySelector("details")?.open;
  box.innerHTML = `<div class="heading"><div><small>${spend} · ${priced}</small><h2>${headline}</h2></div><button id="quality">Compare quality</button></div>
 ${savings ? "<p>One alternative per recorded model at the same token counts. Only model switches contribute to this estimate.</p>" : ""}
 <div id="primaryTip"></div>
 ${items.length > 1 ? `<details><summary>${plural(items.length - 1, "more finding")}</summary><div id="otherTips"></div></details>` : ""}`;
  $("#quality").onclick = quality;
  if (!items.length)
    $("#primaryTip").innerHTML =
      "<p>No savings identified yet. Record more comparable runs with token usage and prices.</p>";
  if (expand && box.querySelector("details"))
    box.querySelector("details").open = true;
  const verify = {
    switch: "Compare the same cases against your quality threshold.",
    input:
      "Trim unnecessary context and check the token count against a baseline.",
    repeat:
      "Check for retries before reusing results. Compare the call count after the change.",
    spike: "Compare this run with the last success and check the largest step.",
    regression: "Re-run the same batch and compare it with the baseline.",
  };
  items.forEach((item, i) => {
    const [title, description, action] = recommendation(item);
    const el = document.createElement("div");
    el.className = "opportunity";
    const impact =
      item.kind === "switch"
        ? money(item.saved) + " estimated"
        : item.cost != null
          ? money(item.cost) + " affected"
          : item.kind === "spike"
            ? money(item.latest) + " latest"
            : "";
    el.innerHTML = `<div><strong>${esc(title)}</strong><p>${esc(description)}</p><small>${esc(verify[item.kind])}</small></div>
 <div class="tip-action"><strong>${impact}</strong><button>${esc(action)}</button></div>`;
    const btn = el.querySelector("button");
    if (!i) btn.id = "explore";
    btn.onclick = () => {
      if (item.kind === "switch") preview(item);
      else if (item.trace_id) detail(item);
      else showTraces(item.name, false);
    };
    $(i ? "#otherTips" : "#primaryTip").append(el);
  });
}

function taskCost(pipelines, selectScope) {
  const box = $("#tasks");
  box.innerHTML = `<h2>Cost per task</h2>
  <div class="task-line">${field("task", "Task")}
   <label class="analysis-field">Expected runs<input id="volume" type="text" inputmode="numeric" value="10,000" autocomplete="off"></label>
   <div id="projection" role="status"></div></div>
   <small id="sample"></small>`;
  const task = $("#task"),
    volume = $("#volume");
  options(
    task,
    pipelines.map((row) => row.name),
    Math.max(
      0,
      pipelines.findIndex((row) => row.priced > 0),
    ),
  );
  function calculate() {
    const {
      avg_cost: avg,
      priced,
      runs,
      unmeasured,
      missing_price,
      missing_usage,
    } = pipelines[task.selectedIndex];
    const raw = volume.value.trim(),
      n = Number(raw.replaceAll(",", ""));
    const valid = validVolume(raw);
    volume.setAttribute("aria-invalid", String(!valid));
    $("#sample").textContent = [
      priced
        ? `Based on ${count(priced)} of ${plural(runs, "run")}.`
        : "No fully priced runs.",
      unmeasured
        ? "No model calls or costs detected in " +
          plural(unmeasured, "run") +
          ". Check your setup with tracemeter doctor."
        : "",
      missing_usage
        ? "Missing token usage. Request usage and finish reading streams."
        : "",
      missing_price
        ? "Check model IDs and rates with tracemeter prices status."
        : "",
      priced && priced < 5
        ? "Small sample. Record more runs to refine the estimate."
        : "",
      priced >= 5 && priced === runs
        ? "Includes failures. Assumes similar usage and rates."
        : "",
    ]
      .filter(Boolean)
      .join(" ");
    const out = $("#projection");
    if (!valid) {
      out.textContent = "Enter 1 to 1,000,000,000 runs.";
      return;
    }
    if (!priced) {
      out.textContent = "Estimate unavailable.";
      return;
    }
    out.innerHTML = [
      [1, "Average"],
      [1000, "Per 1,000"],
      [n, "For " + count(n)],
    ]
      .map(
        ([scale, title]) =>
          `<div><small>${title}</small><strong>${money(avg * scale)}</strong></div>`,
      )
      .join("");
  }
  volume.oninput = calculate;
  task.onchange = () => {
    calculate();
    selectScope(task.selectedIndex);
  };
  task.onchange();
}
function validVolume(raw) {
  const n = Number(raw.replaceAll(",", ""));
  return (
    /^(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)$/.test(raw) && n >= 1 && n <= 1e9
  );
}
