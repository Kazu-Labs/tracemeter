import { $, esc, money, ms, date, latency, get } from "./ui.js";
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
async function load(title, path, params, render) {
  open(title, "Loading…", true);
  request = new AbortController();
  try {
    const data = await get(path, params, request.signal);
    body.innerHTML = render(data);
  } catch (e) {
    if (e.name !== "AbortError") body.textContent = e.message;
  }
}
export const guide = `<p>TraceMeter stores runs in a local SQLite file. A trace is one run. Each timed step in it is a span.</p>
<h3>Trace an existing script</h3>
<p>For OpenAI or Anthropic, use the same Python environment as your app. The script makes its usual calls and may incur charges.</p>
<pre>tracemeter run app.py</pre>
<p>Add <code>--name batch</code> before the script to group calls. For LiteLLM use <code>tracemeter run --provider litellm app.py</code>.</p>
<h3>Record your first trace</h3>
<p>Run this in Python in the same environment as TraceMeter.</p>
<pre>import tracemeter as tm

with tm.span("first_run"):
    with tm.span("prepare"):
        print("Hello, TraceMeter!")</pre>
<p>Start <code>tracemeter serve</code> and open the printed URL. If the demo is running, stop it with Ctrl+C first. Refresh after each run.</p>
<h3>See model costs</h3>
<p>Wrap an existing client with <code>tm.instrument_openai(client)</code> or <code>tm.instrument_anthropic(client)</code> before making calls. Prices are estimates in USD. Unpriced calls are excluded from cost totals.</p>
<h3>Keep prices current</h3>
<p>TraceMeter uses bundled prices by default. Run <code>tracemeter prices enable</code> to download LiteLLM’s community rates for OpenAI and Anthropic and check daily during use. No API key is required. Run <code>tracemeter prices status</code> to check the cache or <code>tracemeter prices disable</code> to return to bundled rates. Recorded costs stay unchanged.</p>
<h3>Understand spending</h3>
<p>Open Insights to see trends, estimate a model switch and compare groups of runs. Use Budget to set a daily or monthly alert for this database in your browser.</p>
<h3>Explore the demo</h3>
<p>Run <code>tracemeter demo</code> for synthetic traces in memory. Choose a model to find its runs. Select two traces to compare steps, or filter by Error to investigate failures.</p>
<p>Use <code>tracemeter where</code> to find the default database. Keep the server local. Exports can contain sensitive attributes.</p>`;
$("#guide").onclick = () => open("Getting started", guide);

function waterfall({ trace_id, spans }) {
  const start = Math.min(...spans.map((s) => s.start_time));
  const end = Math.max(...spans.map((s) => s.end_time ?? s.start_time));
  const duration = end - start;
  const total = spans.reduce((sum, s) => sum + Number(s.attributes["tracemeter.cost.usd"] || 0), 0);
  const unknown = spans.filter((s) => s.attributes["tracemeter.cost.unknown"]).length;
  const parents = new Map(spans.map((s) => [s.span_id, s.parent_span_id]));
  return `<p>${esc(trace_id)} · ${date(start)} · ${spans.length} spans · ${ms(duration * 1000)} · ${money(total)} ${unknown ? " + " + unknown + " unpriced" : ""}</p>
 <h3>Timeline</h3><p>Expand a step to inspect its attributes.</p>${spans
   .map((s) => {
     const attrs = s.attributes;
     const model = attrs["gen_ai.request.model"] || attrs["gen_ai.response.model"] || "";
     const cost = attrs["tracemeter.cost.unknown"]
       ? "Unpriced"
       : money(attrs["tracemeter.cost.usd"]);
     const left = duration ? ((s.start_time - start) / duration) * 100 : 0;
     const width = duration ? (latency(s) / 1000 / duration) * 100 : 0;
     let depth = 0;
     for (let id = s.parent_span_id; id && depth < 5; id = parents.get(id)) depth++;
     return `<details class="${s.status === "error" ? "bad" : ""}"><summary>
  <span style="padding-left:${depth * 10}px">▸ ${esc(s.name)}<small>${esc(model)}</small></span>
  <span class="track"><b style="left:${left}%;width:${width}%"></b></span>
  <span>${ms(latency(s))}</span><span>${cost}</span></summary>
  <pre>${esc(JSON.stringify(s, null, 2))}</pre></details>
  ${s.error_message ? `<p class="bad">${esc(s.error_message)}</p>` : ""}`;
   })
   .join("")}`;
}
export function detail(run) {
  load(run.name, "traces/" + encodeURIComponent(run.trace_id), {}, waterfall);
}

function delta(value, fmt) {
  return (value > 0 ? "+" : value < 0 ? "−" : "") + fmt(Math.abs(value));
}
export function compare([a, b]) {
  load("Compare traces", "compare", { trace_a: a.trace_id, trace_b: b.trace_id }, (data) => {
    const header = "<tr><th>Step</th><th>A</th><th>B</th><th>Change (B − A)</th></tr>";
    function table(field, format) {
      const row = (name, x, y, d) =>
        `<tr><td>${esc(name)}</td><td>${format(x)}</td><td>${format(y)}</td><td>${delta(d, format)}</td></tr>`;
      return `<div class="scroll"><table><thead>${header}</thead><tbody>
   ${row("Total", data.a[field], data.b[field], data.delta[field])}
   ${data.steps.map((s) => row(s.name + (s.only_in ? " (only " + s.only_in.toUpperCase() + ")" : ""), s["a_" + field], s["b_" + field], s["b_" + field] - s["a_" + field])).join("")}
   </tbody></table></div>`;
    }
    return `<p>A · ${esc(a.name)} · ${date(a.start_time)} · ${esc(a.trace_id)}<br>B · ${esc(b.name)} · ${date(b.start_time)} · ${esc(b.trace_id)}</p>
  <h3>Known cost</h3>${a.has_unknown_cost || b.has_unknown_cost ? '<p class="warn">Unpriced calls excluded. Cost changes may be incomplete.</p>' : ""}
  ${table("cost_usd", money)}<h3>Latency</h3>${table("latency_ms", ms)}`;
  });
}
