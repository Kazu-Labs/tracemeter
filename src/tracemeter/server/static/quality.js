import { $, esc, money, ms, count } from "./ui.js";
import { open } from "./details.js";

// Same synthetic cases as the bundled evaluation examples.
const sample = {
  cases: 4,
  minimum: 90,
  models: [
    { model: "sample-small", passed: 3, median_ms: 230, cost_per_1000: 0.25 },
    { model: "sample-large", passed: 4, median_ms: 530, cost_per_1000: 2.5 },
  ],
};
const valid = (n) => Number.isFinite(n) && n >= 0;
// Keep only the aggregate fields we display, in memory for this page.
let current;
function validate({ cases, minimum, max_median_ms, models }) {
  if (
    !Number.isSafeInteger(cases) ||
    cases < 1 ||
    !valid(minimum) ||
    minimum > 100 ||
    (max_median_ms != null && !valid(max_median_ms)) ||
    !Array.isArray(models) ||
    !models.length ||
    models.length > 500 ||
    new Set(models.map((r) => r.model)).size !== models.length
  )
    throw Error();
  const rows = models.map(({ model, passed, median_ms, cost_per_1000 }) => {
    if (
      typeof model !== "string" ||
      !/^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,149}$/.test(model) ||
      !Number.isInteger(passed) ||
      passed < 0 ||
      passed > cases ||
      !valid(median_ms) ||
      (cost_per_1000 !== null && !valid(cost_per_1000))
    )
      throw Error();
    return { model, passed, median_ms, cost_per_1000 };
  });
  // Match Python's cost, quality, latency and model ID tie breaks even for unsorted files.
  rows.sort(
    (a, b) =>
      (a.cost_per_1000 ?? Infinity) - (b.cost_per_1000 ?? Infinity) ||
      b.passed - a.passed ||
      a.median_ms - b.median_ms ||
      (a.model < b.model ? -1 : a.model > b.model ? 1 : 0),
  );
  return { cases, minimum, max_median_ms, models: rows };
}

export function quality() {
  open(
    "Compare model quality",
    `<div class="quality">
 <p>Find the lowest cost that meets your quality and speed requirements. Answers are scored by exact match.</p>
 <div class="heading"><strong id="caseCount"></strong><div class="actions"><button id="useSample" class="plain" hidden>Clear results</button><label class="file-button">Open results<input type="file" id="resultsFile" accept=".json,application/json"></label></div></div>
 <small id="fileMessage" role="status"></small>
 <div class="quality-limits">
 <label for="minimum">Minimum pass rate <span class="threshold"><input type="range" id="minimum" min="0" max="100" step="0.1"><output id="thresholdOutput" for="minimum"></output></span></label>
 <label>Max. median latency (ms)<input id="maxMedian" class="control" type="number" min="0" step="any" placeholder="No limit" inputmode="decimal"></label>
 </div>
 <div id="qualityRows"></div>
 <p id="bestModel" aria-live="polite"></p>
 <details><summary>Evaluate your own models</summary>
 <p>Create a folder with editable cases and recorded answers. Replace them with your own or try the examples as they are.</p>
 <div class="snippet"><pre>tracemeter evaluate --init evaluation
tracemeter evaluate evaluation/cases.json --recorded evaluation/answers.json -o results.json</pre><button class="copy">Copy</button></div>
 <p>Open results.json above. It stays in this tab until you clear it or reload. For a paid evaluation, preview the cost first with <code>tracemeter evaluate evaluation/cases.json --live gpt-4o gpt-4o-mini</code>. No prompts are sent until you approve.</p></details></div>`,
    true,
  );
  const input = $("#minimum"),
    limit = $("#maxMedian"),
    file = $("#resultsFile"),
    message = $("#fileMessage"),
    reset = $("#useSample");
  function draw() {
    const { report, minimum, maximum } = current;
    $("#thresholdOutput").textContent = minimum + "%";
    const validLimit = limit.validity.valid;
    limit.setAttribute("aria-invalid", String(!validLimit));
    let best;
    const rows = report.models.map((r) => {
      const pct = (100 * r.passed) / report.cases;
      const low = pct < minimum,
        slow = maximum != null && r.median_ms > maximum;
      const issues = [
        low && "Low pass rate",
        slow && "Too slow",
        r.cost_per_1000 === null && "Unpriced",
      ].filter(Boolean);
      if (validLimit && !best && !issues.length) best = r;
      const status = !validLimit
        ? ""
        : best === r
          ? "Best fit"
          : issues.join(" · ") || "Eligible";
      return `<tr class="${best === r ? "best" : ""}"><td>${esc(r.model)}<small>${status}</small></td><td>${money(r.cost_per_1000)}</td><td>${ms(r.median_ms)}</td><td>${Number(pct.toFixed(2))}%<small>${count(r.passed)} of ${count(report.cases)}</small></td></tr>`;
    });
    $("#qualityRows").innerHTML =
      `<table class="results-table"><thead><tr><th>Model</th><th>Per 1,000</th><th>Median</th><th>Passed</th></tr></thead><tbody>${rows.join("")}</tbody></table>`;
    $("#bestModel").textContent = !validLimit
      ? "Enter a non-negative latency or leave the field blank."
      : best
        ? `${best.model} is the lowest-cost eligible model at ${money(best.cost_per_1000)} per 1,000 runs.`
        : "No priced model meets these limits. Check the reasons under each model.";
  }
  function load(report) {
    current = {
      report,
      minimum: report.minimum,
      maximum: report.max_median_ms,
    };
    restore();
  }
  function restore() {
    const { report, minimum, maximum } = current;
    reset.hidden = report === sample;
    $("#caseCount").textContent =
      (report === sample ? "Sample data" : "Your results") +
      " · " +
      count(report.cases) +
      (report.cases === 1 ? " case per model" : " cases per model");
    input.value = minimum;
    limit.value = maximum ?? "";
    draw();
  }
  input.oninput = () => {
    current.minimum = input.valueAsNumber;
    draw();
  };
  limit.oninput = () => {
    if (limit.validity.valid)
      current.maximum = limit.value === "" ? null : limit.valueAsNumber;
    draw();
  };
  reset.onclick = () => {
    file.value = "";
    message.textContent = "";
    load(sample);
  };
  file.onchange = async () => {
    const f = file.files[0];
    if (!f) return;
    try {
      if (f.size > 1024 * 1024) throw Error();
      const r = validate(JSON.parse(await f.text()));
      if (!file.isConnected || file.files[0] !== f) return;
      message.textContent = "Opened locally. No file uploaded.";
      load(r);
    } catch {
      if (file.isConnected && file.files[0] === f)
        message.textContent =
          "Could not load this file. Choose an evaluation report under 1 MB. Previous results are still shown.";
    } finally {
      if (file.files[0] === f) file.value = "";
    }
  };
  if (current) restore();
  else load(sample);
}
