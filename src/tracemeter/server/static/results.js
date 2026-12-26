import { $, esc, count, money, ms } from "./ui.js";

// Only numeric measurements and fixed labels enter a shareable result.
// Neither the trace nor its identifiers are serialized into the export.
function value(run, key) {
  if (!run.complete || (key === "tokens" && run.missing_usage)) return null;
  return Number.isFinite(run[key]) ? run[key] : null;
}
function change(a, b) {
  if (a == null || b == null) return "—";
  if (a === b) return "0%";
  if (!a) return "From zero";
  const n = (100 * (b - a)) / a;
  return (
    (n > 0 ? "+" : "−") +
    (Math.abs(n) < 0.1 ? "<0.1" : Number(Math.abs(n).toFixed(1))) +
    "%"
  );
}

function metrics(before, after) {
  return [
    ["Cost", "cost_usd", money],
    ["Latency", "latency_ms", ms],
    ["Tokens", "tokens", count],
    ["Model calls", "calls", count],
  ].map(([name, key, fmt]) => {
    const a = value(before, key),
      b = after ? value(after, key) : null;
    const format = (n) => (n == null ? "—" : fmt(n));
    return after
      ? [name, format(a), format(b), change(a, b)]
      : [name, format(a)];
  });
}
function coverage(run) {
  return [
    run.failed ? "Failed run" : "",
    !run.complete
      ? "Incomplete run"
      : run.cost_usd == null
        ? "Incomplete pricing"
        : "",
    run.missing_usage ? "Missing token data" : "",
  ]
    .filter(Boolean)
    .join(" · ");
}
function caveat(a, b) {
  if (!b) return coverage(a) || "One recorded run · Estimated cost in USD";
  return [
    coverage(a) ? "Before · " + coverage(a) : "",
    coverage(b) ? "After · " + coverage(b) : "",
    "One run per side. Compare similar workloads.",
  ]
    .filter(Boolean)
    .join(" / ");
}
function headings(after) {
  return after ? ["Metric", "Before", "After", "Change"] : ["Metric", "Result"];
}
export function resultsTable(a, b) {
  return `<table class="results-table"><thead><tr>${headings(b)
    .map((x) => `<th>${x}</th>`)
    .join("")}</tr></thead><tbody>${metrics(a, b)
    .map((row) => `<tr>${row.map((v) => `<td>${esc(v)}</td>`).join("")}</tr>`)
    .join("")}</tbody></table>`;
}
export function compareOverview(a, b) {
  return `<section class="before-after"><div class="heading"><h3>Before and after</h3><button class="share">Share results</button></div>
  ${resultsTable(a, b)}<small>${caveat(a, b)} Cost changes require prices on both runs.</small></section>`;
}

function card(canvas, a, b) {
  const c = canvas.getContext("2d");
  const dark =
    getComputedStyle(document.documentElement).colorScheme === "dark" ||
    (document.documentElement.dataset.theme !== "light" &&
      matchMedia("(prefers-color-scheme: dark)").matches);
  const ink = dark ? "#faf9f6" : "#242421",
    muted = dark ? "#bab9b4" : "#65645f";
  c.fillStyle = dark ? "#212120" : "#ffffff";
  c.fillRect(0, 0, 1200, 760);
  function text(
    value,
    x,
    y,
    size,
    weight = 500,
    color = ink,
    align = "left",
    width = 1040,
  ) {
    c.font = `${weight} ${size}px Inter, sans-serif`;
    c.fillStyle = color;
    c.textAlign = align;
    c.fillText(value, x, y, width);
  }
  c.fillStyle = "#d65b32";
  c.beginPath();
  c.roundRect(68, 52, 52, 52, 15);
  c.fill();
  c.fillStyle = "#fff";
  [12, 24, 34, 20, 10].forEach((h, i) => {
    c.beginPath();
    c.roundRect(76 + 8 * i, 78 - h / 2, 4, h, 2);
    c.fill();
  });
  text("TraceMeter", 136, 90, 34, 600);
  text("Estimated cost in USD", 1132, 87, 24, 450, muted, "right");
  text(b ? "Before and after" : "Run summary", 68, 188, 56, 600);
  const xs = b ? [68, 580, 870, 1132] : [68, 1132];
  [headings(b), ...metrics(a, b)].forEach((row, i) => {
    const y = 266 + i * 78;
    row.forEach((v, j) =>
      text(
        v,
        xs[j],
        y,
        i ? 30 : 24,
        i && j ? 570 : 450,
        i ? ink : muted,
        j ? "right" : "left",
        j ? 250 : 340,
      ),
    );
    c.fillStyle = dark ? "#444440" : "#e3e2dd";
    c.fillRect(68, y + 25, 1064, 2);
  });
  const warnings = b
    ? [
        coverage(a) && "Before · " + coverage(a),
        coverage(b) && "After · " + coverage(b),
      ].filter(Boolean)
    : [coverage(a)].filter(Boolean);
  if (warnings.length) text(warnings.join("   /   "), 68, 664, 23, 500, muted);
  text(
    b
      ? "One run per side. Compare similar workloads."
      : "Based on one recorded run.",
    68,
    707,
    24,
    450,
    muted,
  );
}
export function share(open, a, b) {
  open(
    "Share results",
    `<p>Only the measurements shown below are included. Names, IDs, prompts and errors stay private.</p>
    <canvas class="result-card" width="1200" height="760" role="img" aria-label="${b ? "Before and after" : "Run summary"}"></canvas>
    <div class="screen-reader">${resultsTable(a, b)}${caveat(a, b)}</div>
    <div class="actions guide-actions"><button class="primary" id="savePng">Download PNG</button><button id="saveHtml">Save HTML</button></div>`,
  );
  const canvas = $(".result-card");
  card(canvas, a, b);
  function save(blob, ext) {
    const link = document.createElement("a");
    link.download = "tracemeter-results." + ext;
    link.href = URL.createObjectURL(blob);
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  }
  $("#savePng").onclick = () => canvas.toBlob((blob) => save(blob, "png"));
  $("#saveHtml").onclick = () => {
    const html = `<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
    <title>TraceMeter results</title><style>:root{color-scheme:light dark}body{font:16px system-ui;max-width:660px;margin:10vh auto;padding:16px}strong{color:#d65b32}h1{letter-spacing:-.04em}table{border-collapse:collapse;width:100%}td,th{text-align:right;border-bottom:1px solid #8886;padding:16px 3px;overflow-wrap:anywhere}td:first-child,th:first-child{text-align:left}p{opacity:.8} @media(max-width:480px){table{font-size:13px;table-layout:fixed}}</style>
    <strong>TraceMeter</strong><h1>${b ? "Before and after" : "Run summary"}</h1>${resultsTable(a, b)}
    <p>${caveat(a, b)}</p>${b || coverage(a) ? "<p>Estimated cost in USD.</p>" : ""}</html>`;
    save(new Blob([html], { type: "text/html" }), "html");
  };
}
