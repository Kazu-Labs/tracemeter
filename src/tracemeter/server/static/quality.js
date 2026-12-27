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
function validate(report) {
  if (
    !Number.isSafeInteger(report.cases) ||
    report.cases < 1 ||
    !valid(report.minimum) ||
    report.minimum > 100 ||
    !Array.isArray(report.models) ||
    !report.models.length ||
    report.models.length > 500 ||
    new Set(report.models.map((r) => r.model)).size !== report.models.length ||
    !report.models.every(
      (r) =>
        typeof r.model === "string" &&
        r.model.length <= 150 &&
        Number.isInteger(r.passed) &&
        r.passed >= 0 &&
        r.passed <= report.cases &&
        valid(r.median_ms) &&
        (r.cost_per_1000 === null || valid(r.cost_per_1000)),
    )
  )
    throw Error();
  return report;
}
export function quality() {
  open(
    "Compare model quality",
    `<div class="quality">
 <p>Choose the lowest cost that meets your pass rate. Each model is scored on the same cases using exact text matches.</p>
 <div class="heading"><strong id="caseCount"></strong><label class="file-button">Open results<input type="file" id="resultsFile" accept=".json,application/json"></label></div>
 <small id="fileMessage" role="status"></small>
 <label class="threshold">Minimum pass rate <input type="range" id="minimum" min="0" max="100" step="0.1"><output id="thresholdOutput" for="minimum"></output></label>
 <div id="qualityRows"></div>
 <p id="bestModel" aria-live="polite"></p>
 <details><summary>Evaluate your own models</summary>
 <p>Create a folder with editable cases and recorded answers. Replace them with your own or try the examples as they are.</p>
 <div class="snippet"><pre>tracemeter evaluate --init evaluation
tracemeter evaluate evaluation/cases.json --recorded evaluation/answers.json -o results.json</pre><button class="copy">Copy</button></div>
 <p>Open results.json above. Your file stays in this browser. For a paid evaluation, preview the cost first with <code>tracemeter evaluate evaluation/cases.json --live gpt-4o gpt-4o-mini</code>. No prompts are sent until you approve.</p></details></div>`,
    true,
  );
  const input = $("#minimum"),
    file = $("#resultsFile"),
    message = $("#fileMessage");
  let report = sample;
  function draw() {
    const threshold = Number(input.value);
    $("#thresholdOutput").textContent = threshold + "%";
    let best = null;
    const rows = report.models.map((r) => {
      const pct = (100 * r.passed) / report.cases;
      const eligible = pct >= threshold && r.cost_per_1000 !== null;
      if (eligible && (!best || r.cost_per_1000 < best.cost_per_1000)) best = r;
      return `<tr><td>${esc(r.model)}</td><td>${money(r.cost_per_1000)}</td><td>${ms(r.median_ms)}</td><td>${Number(pct.toFixed(2))}%</td></tr>`;
    });
    $("#qualityRows").innerHTML =
      `<table class="results-table"><thead><tr><th>Model</th><th>Per 1,000</th><th>Median</th><th>Passed</th></tr></thead><tbody>${rows.join("")}</tbody></table>`;
    $("#bestModel").textContent = best
      ? `${best.model} is the lowest-cost eligible model at ${money(best.cost_per_1000)} per 1,000 runs.`
      : "No priced model meets this threshold.";
  }
  function load() {
    $("#caseCount").textContent =
      (report === sample ? "Sample data" : "Your results") +
      " · " +
      count(report.cases) +
      (report.cases === 1 ? " case per model" : " cases per model");
    input.value = report.minimum;
    draw();
  }
  input.oninput = draw;
  file.onchange = async () => {
    if (!file.files.length) return;
    const f = file.files[0];
    try {
      if (f.size > 1024 * 1024) throw Error();
      const r = validate(JSON.parse(await f.text()));
      if (!file.isConnected || file.files[0] !== f) return;
      report = r;
      message.textContent = "Opened locally. No file uploaded.";
      load();
    } catch {
      message.textContent =
        "Could not load this file. Choose an evaluation report under 1 MB. Previous results are still shown.";
    }
  };
  load();
}
