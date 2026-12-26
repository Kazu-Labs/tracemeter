import { $, esc, money, ms, date, latency, get } from "./ui.js";
import { traceActions } from "./bookmarks.js";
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
    if (path === "example") wireSteps(body);
    else if (data.trace_id) wireTrace(body, data, signal);
    ready?.();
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

function wireSteps(box) {
  for (const inspect of box.querySelectorAll("[data-step]")) {
    const step = box.querySelectorAll("details")[Number(inspect.dataset.step)];
    inspect.onclick = () => {
      step.open = true;
      step.querySelector("summary").focus();
      step.scrollIntoView({ block: "nearest" });
    };
  }
}

export async function wireTrace(box, { trace_id, spans }, signal) {
  traceActions(box, trace_id);
  wireSteps(box);
  const baseline = box.querySelector(".baseline");
  if (!baseline) return;
  const root = spans.find((s) => !s.parent_span_id);
  if (!root) return;
  try {
    const previous = await get("previous-success", { trace_id }, signal);
    if (signal.aborted || !previous) return;
    const failed = {
      trace_id,
      name: root.name,
      start_time: root.start_time,
    };
    baseline.hidden = false;
    baseline.title =
      "Last successful " + root.name + " · " + date(previous.start_time);
    baseline.onclick = () => compare([previous, failed], true);
  } catch {
    // The timeline is still usable if the optional baseline lookup fails.
  }
}

function takeaway(spans, measurements, total) {
  const missing = measurements.findIndex((m) => m.unpriced);
  let title, hint, index;
  if (missing >= 0) {
    const m = measurements[missing];
    const a = spans[missing].attributes;
    const usage =
      m.model_call &&
      a["gen_ai.usage.input_tokens"] == null &&
      a["gen_ai.usage.output_tokens"] == null;
    title = usage ? "Missing token usage" : "Missing price";
    hint = usage
      ? "Request token usage from your provider and read streams to the end."
      : "Check the model ID and available rates with <code>tracemeter prices status</code>.";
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

export function waterfall({ trace_id, spans, measurements }, active = false) {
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
  const failures = spans.filter((s) => s.status === "error").length;
  const cost = !priced.length
    ? unknown
      ? "Unpriced"
      : "—"
    : money(total) + (unknown ? " + unpriced" : "");
  return `<div class="run-numbers">
  <div><small>Known cost</small><strong>${cost}</strong></div>
  <div><small>Model calls</small><strong>${calls.length}</strong></div>
  <div><small>Slowest call</small><strong>${slowest ? ms(latency(slowest)) : "—"}</strong></div>
  <div><small>Failed steps</small><strong class="${failures ? "bad" : ""}">${failures}</strong></div>
  </div>
  <small>${date(start)} · ${spans.length} ${spans.length === 1 ? "step" : "steps"} · ${ms(duration * 1000)} · ${esc(trace_id)}</small>
 ${failure(spans)}${active || (failures && !unknown) ? "" : takeaway(spans, measurements, total)}
 <h3>Timeline</h3><p>Expand a step to inspect its attributes.</p>${spans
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
  <pre>${esc(JSON.stringify(s, null, 2))}</pre></details>`;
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
        "<tr><th>Step</th><th>A</th><th>B</th><th>Change (B − A)</th></tr>";
      function table(field, format) {
        const row = (name, x, y, d) =>
          `<tr><td>${esc(name)}</td><td>${format(x)}</td><td>${format(y)}</td><td>${delta(d, format)}</td></tr>`;
        return `<div class="scroll"><table class="comparison"><thead>${header}</thead><tbody>
   ${row("Total", data.a[field], data.b[field], data.delta[field])}
   ${data.steps.map((s) => row(s.name + (s.only_in ? " (only " + s.only_in.toUpperCase() + ")" : ""), s["a_" + field], s["b_" + field], s["b_" + field] - s["a_" + field])).join("")}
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
        return `<p>A · Last success · ${date(a.start_time)}<br>B · Failed run · ${date(b.start_time)}</p>
          ${missing.length ? `<p>Steps recorded only in the successful run · <strong>${missing.map(esc).join(", ")}</strong></p>` : ""}
          <p>A failed run may stop early. Compare the steps that ran before interpreting totals.</p>
          ${timing}${cost}
          <div class="trace-actions"><button id="returnTrace">Back to failed trace</button></div>`;
      }
      return `<p>A · ${esc(a.name)} · ${date(a.start_time)} · ${esc(a.trace_id)}<br>B · ${esc(b.name)} · ${date(b.start_time)} · ${esc(b.trace_id)}</p>${cost}${timing}`;
    },
    recovery
      ? () => {
          $("#returnTrace").onclick = () => {
            if (!$("#watch").hidden) dialog.close();
            else detail(b);
          };
        }
      : undefined,
  );
}
