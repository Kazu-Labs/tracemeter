import { $, esc, money, ms, date, latency, get, count } from "./ui.js";
import { traceActions } from "./bookmarks.js";
import { findings, forecast } from "./review.js";
import { compareOverview, share } from "./results.js";
import { changeRun, confirmDelete } from "./spaces.js";
const dialog = $("dialog");
const body = $("#body");
let request;
export function open(title, html, wide = false) {
  request?.abort();
  $("#dialogTitle").textContent = title;
  body.innerHTML = html;
  dialog.classList.toggle("wide", wide);
  dialog.showModal();
  dialog.scrollTop = 0;
}
$("#close").onclick = () => dialog.close();
dialog.onclose = () => request?.abort();
dialog.onclick = (e) => {
  const rect = dialog.getBoundingClientRect();
  if (
    e.target === dialog &&
    (e.clientX < rect.left ||
      e.clientX > rect.right ||
      e.clientY < rect.top ||
      e.clientY > rect.bottom)
  )
    dialog.close();
};
async function load(title, path, params, render, ready) {
  open(title, "Loading…", true);
  request = new AbortController();
  const { signal } = request;
  try {
    const data = await get(path, params, signal);
    if (signal.aborted) return;
    body.innerHTML = render(data);
    if (path === "example") wireSteps(body, data.spans);
    else if (data.trace_id) wireTrace(body, data, signal);
    ready?.(data);
  } catch (e) {
    if (e.name !== "AbortError") body.textContent = e.message;
  }
}
// Exceptions propagate up the tree. Prefer the first failed leaf to finish.
function failure(spans) {
  const errors = spans.filter((s) => s.status === "error");
  if (!errors.length) return "";
  const parents = new Set(errors.map((s) => s.parent_span_id));
  const step =
    errors
      .filter((s) => !parents.has(s.span_id))
      .sort((a, b) => (a.end_time ?? Infinity) - (b.end_time ?? Infinity))[0] ||
    errors[0];
  return `<section class="failure" aria-label="Failed step">
  <div><strong>Failed step · ${esc(step.name)}</strong>
  <p>${esc(step.error_message || "No error message was recorded.")}</p></div>
  <div class="failure-actions"><button class="inspect" data-step="${spans.indexOf(step)}">Inspect step</button><button class="baseline" hidden>Compare with last success</button></div>
  </section>`;
}

function wireSteps(box, spans) {
  // Raw attributes can contain sensitive details. Render them only on request.
  box.querySelectorAll(".raw-step").forEach((button, index) => {
    const raw = button.nextElementSibling;
    button.onclick = () => {
      const show = raw.hidden;
      raw.textContent = show ? JSON.stringify(spans[index], null, 2) : "";
      raw.hidden = !show;
      button.setAttribute("aria-expanded", String(show));
      button.textContent = show ? "Hide raw data" : "Show raw data";
    };
  });
  for (const inspect of box.querySelectorAll("[data-step]")) {
    const step = box.querySelectorAll("details")[Number(inspect.dataset.step)];
    inspect.onclick = () => {
      step.open = true;
      step.querySelector("summary").focus();
      step.scrollIntoView({ block: "nearest" });
    };
  }
}

export function wireTrace(box, { trace_id, spans, review, management }) {
  traceActions(box, trace_id);
  wireSteps(box, spans);
  if (!review) return;
  const root = spans.find((s) => !s.parent_span_id) || spans[0];
  const run = { trace_id, name: root.name, start_time: root.start_time };
  const actions = box.querySelector(".trace-actions");
  function add(label, fn, cls = "") {
    const btn = document.createElement("button");
    btn.className = cls;
    btn.textContent = label;
    btn.onclick = fn;
    actions.insertBefore(btn, actions.querySelector("small"));
    return btn;
  }
  const previous = review.previous;
  const recovery = box.querySelector(".baseline");
  if (recovery && previous) {
    recovery.hidden = false;
    recovery.title =
      "Last successful " + root.name + " · " + date(previous.start_time);
    recovery.onclick = () => compare([previous, run], true);
  }
  findings(box, review, () => compare([previous, run]));
  if (management) {
    const base = review.baseline;
    const pinned = base?.trace_id === trace_id;
    if (base && !pinned)
      add(
        "Compare with baseline",
        () => compare([base, run]),
        "primary compareBase",
      );
    const pin = add(
      pinned
        ? "Remove baseline"
        : base
          ? "Replace baseline"
          : "Set as baseline",
      async () => {
        pin.disabled = true;
        try {
          await changeRun(pinned ? "unpin" : "pin", trace_id, management);
          if (box.closest("dialog")) detail(run);
          else $("#refresh").click();
        } catch (e) {
          actions.querySelector("small").textContent = e.message;
          pin.disabled = false;
        }
      },
      "pin",
    );
    pin.title = "Baseline for " + root.name + " in this database";
  }
  add("Share results", () => share(open, review), "share");
  if (management && document.body.dataset.budgetScope !== "demo")
    add("Delete…", () => confirmDelete(run), "plain remove-run");
}

function priceLines(attrs, total) {
  if (!Number.isFinite(total)) return "";
  const lines = [];
  let sum = 0;
  for (const [kind, label] of [
    ["input", "Input"],
    ["cached", "Cached input"],
    ["write", "Cache write"],
    ["write_1h", "1h cache write"],
    ["output", "Output"],
  ]) {
    const prefix = "tracemeter.price." + kind;
    const tokens = attrs[prefix + ".tokens"];
    const rate = attrs[prefix + ".per_million"];
    if (tokens == null && rate == null) continue;
    if (
      !Number.isSafeInteger(tokens) ||
      tokens <= 0 ||
      !Number.isFinite(rate) ||
      rate < 0
    )
      return "";
    const cost = (tokens * rate) / 1e6;
    sum += cost;
    lines.push(
      `<div><span>${label}<small>${count(tokens)} × $${rate} / 1M</small></span><strong>${money(cost)}</strong></div>`,
    );
  }
  // Old traces and direct provider charges may have no recorded rate schedule.
  if (
    !lines.length ||
    !Number.isFinite(sum) ||
    Math.abs(total - sum) > 0.0000000051
  )
    return "";
  return `<div class="price-lines" role="group" aria-label="Cost calculation">${lines.join("")}<div><strong>Estimated cost</strong><strong>${money(total)}</strong></div></div>`;
}

function stepSummary(attrs, measurement) {
  const info = [];
  const timing = attrs["tracemeter.ttft_ms"];
  if (attrs["gen_ai.system"]) info.push(esc(attrs["gen_ai.system"]));
  if (attrs["gen_ai.operation.name"])
    info.push(esc(attrs["gen_ai.operation.name"]));
  if (Number.isFinite(timing)) info.push(`First token in ${ms(timing)}`);
  const reasoning = attrs["tracemeter.usage.reasoning_tokens"];
  if (Number.isSafeInteger(reasoning) && reasoning > 0)
    info.push(`${count(reasoning)} reasoning tokens`);
  if (
    !measurement.model_call &&
    measurement.known_cost == null &&
    !measurement.unpriced
  )
    info.push("Timing only");
  const summary = info.length
    ? `<small class="step-info">${info.join(" · ")}</small>`
    : "";
  return summary + priceNote(attrs, measurement.known_cost);
}
function priceNote(attrs, total) {
  const src = attrs["tracemeter.price.source"];

  const source = new Map([
    ["provider", "Cost reported by provider"],
    ["example", "Example rates"],
    ["bundled", "Bundled rates"],
    ["feed", "Downloaded rates"],
    ["custom", "Custom rates"],
  ]).get(src);
  const date = attrs["tracemeter.price.as_of"];
  const labels = [
    source,
    date && date !== "unspecified" ? esc(date) : "",
    attrs["tracemeter.batch"] ? "Batch" : "",
  ];
  const lines = source && src !== "provider" ? priceLines(attrs, total) : "";
  if (lines)
    return `<small>${labels.filter(Boolean).join(" · ")} · USD per million tokens</small>${lines}`;
  for (const [key, label] of [
    ["input_tokens", "input"],
    ["cache_read.input_tokens", "cached"],
    ["cache_creation.input_tokens", "cache writes"],
    ["output_tokens", "output"],
  ]) {
    const value = attrs["gen_ai.usage." + key];
    if (Number.isSafeInteger(value) && value > 0)
      labels.push(count(value) + " " + label);
  }
  return labels.some(Boolean)
    ? "<small>" + labels.filter(Boolean).join(" · ") + "</small>"
    : "";
}

function takeaway(spans, measurements, total) {
  const missing = measurements.findIndex((m) => m.unpriced);
  let title, hint, index;
  if (missing >= 0) {
    const m = measurements[missing];
    const a = spans[missing].attributes;
    const usage =
      m.model_call &&
      (a["gen_ai.usage.input_tokens"] == null ||
        (a["gen_ai.usage.output_tokens"] == null &&
          !["embedding", "embeddings"].includes(a["gen_ai.operation.name"]) &&
          !String(a["gen_ai.request.model"] || "")
            .toLowerCase()
            .includes("embed")));
    const model = a["gen_ai.request.model"] || a["gen_ai.response.model"];
    title = usage
      ? "Missing token usage"
      : model
        ? "Missing price · " + esc(model)
        : "Missing model ID";
    hint = usage
      ? "Request token usage from your provider and read streams to the end."
      : !model
        ? "Include the provider model ID or set a verified cost on this step."
        : a["gen_ai.system"] === "ollama"
          ? "Local inference has no default price. Add your compute rates to a custom pricing file or record an explicit cost."
          : "Check rates with <code>tracemeter prices status</code>. For an unlisted model or tier, add a custom rate and record a new run.";
    index = missing;
  } else if (!measurements.some((m) => m.model_call)) {
    title = "No model calls detected";
    hint =
      (measurements.some((m) => m.known_cost != null)
        ? "Only manually recorded costs are shown."
        : "Only timing and status were recorded.") +
      " If you expected calls, run <code>tracemeter doctor</code>. Raw HTTP and child processes need their own instrumentation.";
  } else if (total > 0) {
    index = measurements.reduce(
      (largest, m, i) =>
        m.known_cost > (measurements[largest]?.known_cost ?? 0) ? i : largest,
      -1,
    );
    const amount = measurements[index].known_cost;
    const a = spans[index].attributes;
    title =
      "Highest cost · " +
      esc(
        a["gen_ai.request.model"] ||
          a["gen_ai.response.model"] ||
          spans[index].name,
      );
    hint = `${money(amount)} · ${Math.round((100 * amount) / total)}% of known spend`;
  } else {
    title = "Zero cost recorded";
    hint = "All recorded calls have a price of $0.00.";
  }
  return `<section class="takeaway"><div><strong>${title}</strong><p>${hint}</p></div>${index == null ? "" : `<button data-step="${index}">Review step</button>`}</section>`;
}

export function waterfall(
  { trace_id, spans, measurements, review },
  active = false,
) {
  const start = Math.min(...spans.map((s) => s.start_time));
  const end = Math.max(...spans.map((s) => s.end_time ?? s.start_time));
  const duration = end - start;
  const priced = measurements.filter((m) => m.known_cost != null);
  const total = priced.reduce((sum, m) => sum + m.known_cost, 0);
  const unknown = measurements.some((m) => m.unpriced);
  const parents = new Map(spans.map((s) => [s.span_id, s.parent_span_id]));
  const calls = spans.filter((s, i) => measurements[i].model_call);
  const slowest = calls.reduce(
    (slow, s) => (!slow || latency(s) > latency(slow) ? s : slow),
    null,
  );
  // The standalone priced example has no stored run review.
  const exampleTokens =
    !review && !active && calls.length
      ? calls.reduce(
          (n, s) =>
            n +
            (s.attributes["gen_ai.usage.input_tokens"] || 0) +
            (s.attributes["gen_ai.usage.output_tokens"] || 0),
          0,
        )
      : null;
  const usage = review?.tokens ?? exampleTokens;
  const tokens =
    usage == null ? "—" : count(usage) + (review?.missing_usage ? "+" : "");
  const failures = spans.filter((s) => s.status === "error").length;
  let guidance = "";
  if (!active && (!failures || unknown)) {
    guidance =
      !unknown && review?.findings.length
        ? '<section class="takeaway run-finding" aria-live="polite"></section>'
        : takeaway(spans, measurements, total);
  }
  const cost = !priced.length
    ? unknown
      ? "Unpriced"
      : "—"
    : money(total) + (unknown ? " + unpriced" : "");
  return `<div class="run-numbers">
  <div><small>Known cost</small><strong>${cost}</strong></div>
  <div><small>Model calls</small><strong>${calls.length}</strong></div>
  <div><small>Tokens</small><strong>${tokens}</strong></div>
  <div><small>Elapsed</small><strong>${ms(duration * 1000)}</strong></div>
  </div>
  <small>${date(start)} · ${spans.length} ${spans.length === 1 ? "step" : "steps"}${slowest ? " · Slowest call " + ms(latency(slowest)) : ""}${failures ? " · " + failures + " failed" : ""}</small>
 ${forecast(review)}
 ${failure(spans)}${guidance}
 <h3>Timeline</h3><p>Expand a step to see timing, usage and cost details.</p>${spans
   .map((s, i) => {
     const attrs = s.attributes;
     const model =
       attrs["gen_ai.request.model"] || attrs["gen_ai.response.model"] || "";
     const cost = measurements[i].unpriced
       ? "Unpriced"
       : money(measurements[i].known_cost);
     const left = duration ? ((s.start_time - start) / duration) * 100 : 0;
     const width = duration ? (latency(s) / 1000 / duration) * 100 : 0;
     let depth = 0;
     for (let id = s.parent_span_id; id && depth < 5; id = parents.get(id))
       depth++;
     return `<details class="${s.status === "error" ? "bad" : ""}"><summary>
  <span style="padding-left:${depth * 10}px">▸ ${esc(s.name)}<small>${esc(model)}</small></span>
  <span class="track"><b style="left:${left}%;width:${width}%"></b></span>
  <span>${ms(latency(s))}</span><span>${cost}</span></summary>
  ${s.error_message ? `<div class="bad">${esc(s.error_message)}</div>` : ""}
  ${stepSummary(attrs, measurements[i])}
  <button class="plain raw-step" aria-expanded="false">Show raw data</button>
  <pre hidden></pre></details>`;
   })
   .join("")}`;
}
export function pricedExample() {
  load(
    "Sample · Reply to a customer",
    "example",
    {},
    (data) => `
    <p>This simulated reply used 1,000 input and 200 output tokens. At the sample rates, 1,000 similar replies would cost <strong>$4.50</strong>.</p>
    <small>No API calls. This example stays out of your traces and budget.</small>
    ${waterfall(data)}`,
  );
}

export function detail(run) {
  load(run.name, "traces/" + encodeURIComponent(run.trace_id), {}, waterfall);
}

function delta(value, fmt) {
  return (value > 0 ? "+" : value < 0 ? "−" : "") + fmt(Math.abs(value));
}
export function compare([a, b], recovery = false) {
  load(
    recovery ? "Compare with last success" : "Compare traces",
    "compare",
    { trace_a: a.trace_id, trace_b: b.trace_id },
    (data) => {
      const header =
        "<tr><th>Step</th><th>Before</th><th>After</th><th>Change</th></tr>";
      function table(field, format) {
        const row = (name, x, y, d) =>
          `<tr><td>${esc(name)}</td><td>${format(x)}</td><td>${format(y)}</td><td>${delta(d, format)}</td></tr>`;
        return `<div class="scroll"><table class="comparison"><thead>${header}</thead><tbody>
   ${row("Total", data.a[field], data.b[field], data.delta[field])}
   ${data.steps.map((s) => row(s.name + (s.only_in ? " (only " + (s.only_in === "a" ? "before" : "after") + ")" : ""), s["a_" + field], s["b_" + field], s["b_" + field] - s["a_" + field])).join("")}
   </tbody></table></div>`;
      }
      const cost =
        "<h3>Known cost</h3>" +
        (data.delta.cost_usd == null
          ? "<p>Cost comparison unavailable. Both runs need recorded prices for all detected calls.</p>"
          : table("cost_usd", money));
      const timing = `<h3>Latency</h3>${table("latency_ms", ms)}`;
      if (recovery) {
        const missing = data.steps
          .filter((s) => s.only_in === "a")
          .map((s) => s.name);
        return `<p>Before · Last success · ${date(a.start_time)}<br>After · Failed run · ${date(b.start_time)}</p>
          ${missing.length ? `<p>Steps recorded only in the successful run · <strong>${missing.map(esc).join(", ")}</strong></p>` : ""}
          <p>A failed run may stop early. Compare the steps that ran before interpreting totals.</p>
          ${compareOverview(data.a, data.b)}${timing}${cost}
          <div class="trace-actions"><button id="returnTrace">Back to failed trace</button></div>`;
      }
      return `<p>Before · ${esc(a.name)} · ${date(a.start_time)}<br>After · ${esc(b.name)} · ${date(b.start_time)}</p>${compareOverview(data.a, data.b)}${cost}${timing}`;
    },
    (data) => {
      body.querySelector(".share").onclick = () => share(open, data.a, data.b);
      if (recovery)
        $("#returnTrace").onclick = () => {
          if (!$("#watch").hidden) dialog.close();
          else detail(b);
        };
    },
  );
}
