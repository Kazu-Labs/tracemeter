import { $, $$, esc, icon, count, money, ms } from "./ui.js";

const metrics = [
  ["total_cost_usd", "Known cost", "dollar", money, "#e37249"],
  ["trace_count", "Traces", "layers", count, "#8273db"],
  ["avg_trace_latency_ms", "Avg. latency", "clock", ms, "#23a188"],
  ["error_trace_count", "Errors", "error", count, "#e26370"],
];
let key = "total_cost_usd";
let days = [];
const dayMs = 86400000;
// Keep actual spacing between active days, including gaps in long histories.
function series(rows) {
  const points = rows
    .filter((r) => r.day)
    .map((r) => ({ ...r, time: Date.parse(r.day) }));
  const result = [];
  for (const point of points) {
    const previous = result.at(-1);
    if (previous && point.time - previous.time > dayMs) {
      const gap = { total_cost_usd: 0, trace_count: 0, error_trace_count: 0 };
      result.push({ ...gap, time: previous.time + dayMs });
      if (point.time - previous.time > 2 * dayMs)
        result.push({ ...gap, time: point.time - dayMs });
    }
    result.push(point);
  }
  return result;
}
function coordinates(field, w, h, max) {
  const first = days[0].time;
  const range = days.at(-1).time - first;
  return days
    .filter((d) => d[field] != null)
    .map((d) => ({
      x: range ? ((d.time - first) / range) * w : w / 2,
      y: h - (d[field] / max) * h,
      value: d[field],
      time: d.time,
    }));
}
function line(points, h, id, color) {
  if (!points.length) return "";
  const path = points
    .map(({ x, y }, i) => (i ? "L" : "M") + x + "," + y)
    .join(" ");
  return `<defs><linearGradient id="${id}" x2="0" y2="1">
 <stop stop-color="${color}" stop-opacity=".22"/><stop offset="1" stop-color="${color}" stop-opacity=".01"/></linearGradient></defs>
 <path fill="url(#${id})" d="${path} V${h} H${points[0].x}Z"/>
 <path fill="none" stroke="${color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" d="${path}"/>
 ${points.length === 1 ? `<circle fill="${color}" cx="${points[0].x}" cy="${points[0].y}" r="3"/>` : ""}`;
}
function spark(field, color) {
  const max = days.reduce((max, d) => Math.max(max, d[field] || 0), 1e-8);
  return `<svg class="spark" viewBox="-3 -3 100 38" aria-hidden="true">${line(coordinates(field, 94, 32, max), 32, field, color)}</svg>`;
}
export function summary(stats, reviewPricing) {
  days = series(
    stats.daily.map((d) =>
      d.priced_steps ? d : { ...d, total_cost_usd: null },
    ),
  );
  const missing = stats.unmeasured_runs;
  $("#costCoverage").textContent = missing
    ? `${count(missing)} of ${count(stats.trace_count)} ${stats.trace_count === 1 ? "run" : "runs"} ${missing === 1 ? "has" : "have"} no cost data. `
    : "";

  if (missing && $("#pricing").value !== "unmeasured") {
    const link = document.createElement("button");
    link.className = "plain pricing-link";
    link.textContent = "Review runs";
    link.onclick = () => reviewPricing("unmeasured");
    $("#costCoverage").append(link);
  }
  const cost = stats.total_cost_usd;
  const headline =
    !stats.priced_steps && !stats.unknown_cost_span_count
      ? "—"
      : !stats.priced_steps
        ? "Unpriced"
        : cost >= 0.01
          ? "$" + cost.toFixed(2)
          : money(cost);
  const notes = [
    stats.unknown_cost_span_count
      ? $("#pricing").value === "unpriced"
        ? `${count(stats.unknown_cost_span_count)} unpriced`
        : `<button id="reviewUnpriced" class="plain pricing-link" aria-label="Review traces with unpriced steps">${count(stats.unknown_cost_span_count)} unpriced ${icon("right")}</button>`
      : "USD",
    count(stats.span_count) + (stats.span_count === 1 ? " span" : " spans"),
    "Per trace",
    ((100 * stats.error_trace_count) / stats.trace_count).toFixed(1) +
      "% of traces",
  ];
  const help = [
    "Estimated spend in USD. Calls with missing prices are excluded.",
    "A trace is one run. Each recorded step in the run is a span.",
    "Average time from the first step starting to the last step finishing.",
    "Runs with at least one failed step. Each run counts once.",
  ];
  $("#metrics").innerHTML = metrics
    .map(
      ([field, title, symbol, format, color], i) => `
 <article class="card"><div>${icon(symbol)}${title}<button class="hint plain" aria-label="About ${title}" aria-describedby="metric-${i}">?</button><span role="tooltip" id="metric-${i}">${help[i]}</span></div>
 <strong>${field === "total_cost_usd" ? headline : format(stats[field])}</strong>
 <small>${notes[i]}</small>${days.length > 1 ? spark(field, color) : ""}</article>`,
    )
    .join("");
  const review = $("#reviewUnpriced");
  if (review) review.onclick = () => reviewPricing("unpriced");
}
function plot() {
  const box = $("#plot");
  const margin = key === "total_cost_usd" ? 84 : 66;
  const w = box.clientWidth - margin;
  if (w < 1 || !days.length) return;
  const h = 164;
  const [, title, , format, color] = metrics.find((m) => m[0] === key);
  $$("#series button").forEach((b) =>
    b.setAttribute("aria-pressed", String(b.dataset.key === key)),
  );
  const peak = days.reduce((max, d) => Math.max(max, d[key] || 0), 0);
  const unit = peak ? 10 ** (Math.floor(Math.log10(peak / 4)) - 1) : 1;
  const step =
    key === "trace_count" || key === "error_trace_count"
      ? Math.max(1, Math.ceil(peak / 4))
      : Math.ceil(peak / 4 / unit) * unit || 0.01;
  const points = coordinates(key, w, h, 4 * step);
  if (
    !points.length ||
    (key === "total_cost_usd" && !days.some((d) => d.priced_steps))
  ) {
    box.textContent =
      key === "total_cost_usd"
        ? "No prices recorded. Select Traces or Latency to see activity."
        : "No completed traces.";
    return;
  }
  const label = (time) =>
    new Date(time).toLocaleDateString("en-US", {
      timeZone: "UTC",
      month: "short",
      day: "numeric",
    });
  const grid = Array.from(
    { length: 5 },
    (_, i) =>
      `<g transform="translate(0 ${(i * h) / 4})"><line x2="${w}" stroke="var(--border)" stroke-dasharray="4 4"/><text x="-10" y="4" text-anchor="end">${format((4 - i) * step)}</text></g>`,
  ).join("");
  const ticks = Math.max(1, Math.min(days.length - 1, Math.floor(w / 85)));
  const start = days[0].time,
    range = days.at(-1).time - start;
  const dates = Array.from({ length: range ? ticks + 1 : 1 }, (_, i) => {
    const ratio = range
      ? (Math.round(((range / dayMs) * i) / ticks) * dayMs) / range
      : 0.5;
    return `<text x="${w * ratio}" y="${h + 26}" text-anchor="${i === ticks ? "end" : ratio ? "middle" : "start"}">${label(start + Math.round((range / dayMs) * ratio) * dayMs)}</text>`;
  }).join("");
  box.innerHTML = `<svg viewBox="${9 - margin} -10 ${w + margin} ${h + 46}" role="img" tabindex="0" aria-label="Daily ${title} in UTC. Use the arrow keys for values.">
 ${grid}${dates}${line(points, h, "area", color)}
 ${points.length < 45 ? points.map((p) => `<circle cx="${p.x}" cy="${p.y}" r="3.3" fill="var(--card)" stroke="${color}" stroke-width="2"/>`).join("") : ""}
 <g id="cursor" visibility="hidden"><line y2="${h}" stroke="var(--muted)" stroke-dasharray="3 3"/><circle fill="${color}" r="5"/></g></svg>
 <div role="status" hidden></div>`;
  const svg = box.querySelector("svg"),
    tip = box.querySelector("div");
  let index = points.length - 1;
  function show(i) {
    index = Math.min(Math.max(0, i), points.length - 1);
    const p = points[index];
    $("#cursor").setAttribute("visibility", "visible");
    $("#cursor").setAttribute("transform", `translate(${p.x} 0)`);
    $("#cursor circle").setAttribute("cy", p.y);
    tip.hidden = false;
    tip.textContent =
      new Date(p.time).toISOString().slice(0, 10) + " UTC · " + format(p.value);
    tip.style.left =
      Math.max(
        0,
        Math.min(
          w + margin - tip.offsetWidth,
          p.x + margin - 9 - tip.offsetWidth / 2,
        ),
      ) + "px";
  }
  svg.onpointermove = (e) => {
    const x = e.clientX - svg.getBoundingClientRect().left - margin + 9;
    show(
      points.reduce(
        (i, p, j) => (Math.abs(p.x - x) < Math.abs(points[i].x - x) ? j : i),
        0,
      ),
    );
  };
  svg.onfocus = () => show(index);
  svg.onkeydown = (e) => {
    if (["ArrowRight", "ArrowLeft"].includes(e.key)) {
      e.preventDefault();
      show(index + (e.key === "ArrowRight" ? 1 : -1));
    }
  };
  svg.onblur = svg.onpointerleave = () => {
    tip.hidden = true;
    $("#cursor").setAttribute("visibility", "hidden");
  };
}
$$("#series button").forEach(
  (b) =>
    (b.onclick = () => {
      key = b.dataset.key;
      plot();
    }),
);
new ResizeObserver(plot).observe($("#plot"));

export function charts(models, select) {
  plot();
  const box = $("#distribution");
  const palette = [
    "#e5764d",
    "#9081db",
    "#4bb59f",
    "#edb859",
    "#75a6dc",
    "#a4a49d",
  ];
  const total = models.reduce((s, m) => s + m.cost_usd, 0);
  if (!models.length) {
    box.textContent = "No model calls recorded.";
    return;
  }
  const items = models.slice(0, 6);
  if (models.length > 6)
    items[5] = {
      key: "Other models",
      cost_usd: models.slice(5).reduce((s, m) => s + m.cost_usd, 0),
      unknown_cost_count: models
        .slice(5)
        .reduce((s, m) => s + m.unknown_cost_count, 0),
      priced_steps: models.slice(5).reduce((s, m) => s + m.priced_steps, 0),
      other: true,
    };
  let offset = 0;
  const arcs = items
    .map((m, i) => {
      const pct = total ? (m.cost_usd / total) * 100 : 0;
      const arc = `<circle cx="90" cy="90" r="75" pathLength="100" stroke="${palette[i]}" stroke-dasharray="${Math.max(0, pct - Math.min(0.5, pct / 6))} 100" stroke-dashoffset="${-offset}"/>`;
      offset += pct;
      return arc;
    })
    .join("");
  box.innerHTML = `<div class="ring"><svg viewBox="0 0 180 180" aria-hidden="true"><circle cx="90" cy="90" r="75" stroke="var(--subtle)"/>${arcs}</svg><div><strong>${models.length}</strong>Model${models.length === 1 ? "" : "s"}</div></div>
 <div class="legend">${items.map((m, i) => `<button class="plain"><b style="background:${palette[i]}"></b><span>${esc(m.key)}</span>${m.unknown_cost_count && !m.priced_steps ? "Unpriced" : money(m.cost_usd) + (m.unknown_cost_count ? "+" : "")}</button>`).join("")}</div>`;
  $$(".legend button").forEach((b, i) => {
    const m = items[i];
    b.title = m.other ? "See all models" : "Show traces using " + m.key;
    b.onclick = () => (m.other ? (location.hash = "costs") : select(m.key));
  });
}
