import {
  $,
  $$,
  esc,
  icon,
  money,
  ms,
  date,
  count,
  latency,
  get,
} from "./ui.js";
import { open, detail, compare } from "./details.js";
import { remember, restore } from "./spaces.js";
import { firstRun, connect } from "./onboarding.js";
import { summary, charts } from "./charts.js";

import { renderInsights } from "./insights.js";
import { checkBudget } from "./budget.js";

import { bookmark, saved } from "./bookmarks.js";
import { liveUpdates, watch } from "./live.js";

let openQuality = false;
let focused,
  revision,
  onlySaved = false;
const pageSize = 25;
const selected = new Map();
let view,
  page = 0,
  request,
  timer,
  modelOptions;
const value = (id) => $("#" + id).value;

function filters() {
  const params = {};
  const period = value("period");
  if (period === "custom") {
    if (value("after")) params.start_after = Date.parse(value("after")) / 1000;
    if (value("before"))
      params.start_before = Date.parse(value("before")) / 1000 + 59.999999;
    if (params.start_after > params.start_before)
      throw new RangeError("Choose a start before the end of the range.");
  } else if (period) params.start_after = Date.now() / 1000 - period * 86400;
  if (view === "traces") {
    if (onlySaved) params.ids = JSON.stringify([...saved]);
    const fields = $$("#advanced input, #advanced select");
    const active = fields.filter((el) => el.value).length;
    $("#more").textContent = active ? "Filters (" + active + ")" : "Filters";
    if (
      ["unpriced", "unmeasured"].includes(value("pricing")) &&
      (value("min_cost") || value("max_cost"))
    )
      throw new RangeError(
        "Clear the cost range to find runs with missing prices.",
      );
    if (fields.some((el) => !el.validity.valid))
      throw new RangeError("Enter a valid nonnegative number.");
    for (const suffix of ["ms", "cost"]) {
      const min = value("min_" + suffix),
        max = value("max_" + suffix);
      if (min && max && Number(min) > Number(max))
        throw new RangeError("The minimum cannot exceed the maximum.");
    }
    for (const field of [
      "name",
      "model",
      "status",
      ...fields.map((el) => el.id),
    ])
      if (value(field)) params[field] = value(field);
  }
  return params;
}
function selection() {
  $("#clear").hidden = !selected.size;
  $("#compare").disabled = selected.size !== 2;
  $("#compare").textContent = "Compare (" + selected.size + "/2)";
  $$(".choose input").forEach(
    (c) => (c.disabled = !c.checked && selected.size === 2),
  );
}
$("#clear").onclick = () => {
  selected.clear();
  $$(".choose input").forEach((c) => (c.checked = false));
  selection();
};
$("#compare").onclick = () =>
  compare([...selected.values()].sort((a, b) => a.start_time - b.start_time));

function renderRuns(runs, total) {
  const explorer = view === "traces";
  $("#runs h2").textContent = explorer
    ? count(total) + (total === 1 ? " trace" : " traces")
    : "Recent traces";
  $("#runs .heading a").hidden = explorer;
  $("#selection").hidden = !explorer;
  $("#runs tbody").innerHTML = runs
    .map(
      (r) => `<tr>
 <td class="choose"><input type="checkbox" ${selected.has(r.trace_id) ? "checked" : ""}></td>
 <td><button class="plain trace">${icon("trace")}<span>${esc(r.name)}</span></button></td>
 <td><span class="badge ${r.error_count ? "bad" : ""}">${r.error_count ? "Error" : "Success"}</span></td>
 <td>${r.span_count}</td><td>${count(r.tokens)}</td><td>${ms(latency(r))}</td>
 <td>${r.unmeasured ? "No cost data" : r.has_unknown_cost && !r.total_cost_usd ? "Unpriced" : money(r.total_cost_usd) + (r.has_unknown_cost ? " + unpriced" : "")}</td>
 <td title="${new Date(r.start_time * 1000).toISOString()}">${date(r.start_time)}</td><td>${explorer ? '<button class="plain bookmark"></button>' : icon("next")}</td></tr>`,
    )
    .join("");
  $$("#runs tbody tr").forEach((tr, i) => {
    const run = runs[i],
      check = tr.querySelector("input");
    if (explorer) bookmark(tr.querySelector(".bookmark"), run.trace_id, true);
    check.setAttribute(
      "aria-label",
      "Compare " + run.name + " " + run.trace_id,
    );
    check.onchange = () => {
      if (check.checked) selected.set(run.trace_id, run);
      else selected.delete(run.trace_id);
      selection();
    };
    tr.onclick = (e) => {
      if (!e.target.closest(".choose")) detail(run);
    };
  });
  selection();
  $("#pages").hidden = !explorer || total <= pageSize;
  $("#pages span").textContent =
    "Page " + (page + 1) + " of " + Math.ceil(total / pageSize);
  $("#prev").disabled = !page;
  $("#next").disabled = (page + 1) * pageSize >= total;
}
function renderCosts(rows) {
  const group = value("group");
  $("#breakdown th").textContent = {
    model: "Model",
    name: "Step",
    day: "Date (UTC)",
  }[group];
  $("#breakdown tbody").innerHTML =
    rows
      .map(
        (r) => `<tr>
 <td>${group === "model" ? `<button class="plain">${esc(r.key)}${icon("right")}</button>` : esc(r.key)}</td>
 <td>${count(r.call_count)}</td><td>${ms(r.avg_latency_ms)}</td><td>${count(r.unknown_cost_count)}</td>
 <td>${!r.priced_steps ? "—" : money(r.cost_usd)}</td></tr>`,
      )
      .join("") ||
    '<tr><td colspan="5">No model calls. Try grouping by step.</td></tr>';
  $$("#breakdown button").forEach(
    (b, i) => (b.onclick = () => selectModel(rows[i].key)),
  );
}
function selectModel(model) {
  $("#model").replaceChildren(new Option(model, model));
  location.hash = "traces";
}
function reviewPricing(pricing) {
  $("#pricing").value = pricing;
  $("#advanced").hidden = false;
  $("#more").setAttribute("aria-expanded", "true");
  const focus = () => {
    window.scrollTo(0, 0);
    $("#pricing").focus({ preventScroll: true });
  };
  if (view !== "traces") {
    window.addEventListener("hashchange", focus, { once: true });
    location.hash = "traces";
  } else {
    change();
    focus();
  }
}
function showMessage(title, description, action, callback) {
  $("#content").hidden = true;
  $("#start").hidden = true;
  $("#message").hidden = false;
  $("#message").innerHTML =
    `<h2>${esc(title)}</h2><p>${esc(description)}</p><button>${action}</button>`;
  $("#message button").onclick = callback;
}
async function refresh(automatic = false) {
  if (
    automatic &&
    ($("#refresh").getAttribute("aria-busy") === "true" ||
      selected.size ||
      timer)
  )
    return;
  clearTimeout(timer);
  timer = null;
  request?.abort();
  request = new AbortController();
  const { signal } = request;
  $("#refresh").setAttribute("aria-busy", "true");
  $("#refresh").classList.toggle("busy", !automatic);
  if (!automatic) $("#export").disabled = true;
  try {
    const state = await get("changes", {}, signal);
    if (signal.aborted) return;
    if (document.body.dataset.instance !== state.instance) {
      location.reload();
      return;
    }
    $("#connection").hidden = true;
    const stamp = JSON.stringify(state);
    if (automatic && stamp === revision) return;
    if (stamp !== revision) modelOptions = null;
    if (automatic) {
      checkBudget();
    }
    if (focused) {
      await watch(focused, state.running, signal);
      if (!signal.aborted) revision = stamp;
      return;
    }
    const params = filters();
    const explorer = view === "traces",
      overview = view === "overview",
      insights = view === "insights";
    const [stats, rows, models] = await Promise.all([
      get(insights ? "insights" : "stats", params, signal),
      insights
        ? null
        : view === "costs"
          ? get("cost_summary", { ...params, group_by: value("group") }, signal)
          : get(
              "traces",
              {
                ...params,
                limit: explorer ? pageSize : 6,
                offset: page * pageSize,
              },
              signal,
            ),
      insights || view === "costs"
        ? null
        : explorer
          ? (modelOptions ?? get("cost_summary", {}, signal))
          : get("cost_summary", params, signal),
    ]);
    if (signal.aborted) return;
    revision = stamp;
    if (explorer) {
      modelOptions = models;
      const names = new Set(models.map((m) => m.key));
      if (params.model) names.add(params.model);
      $("#model").replaceChildren(
        new Option("All models", ""),
        ...[...names].sort().map((n) => new Option(n, n)),
      );
      $("#model").value = params.model || "";
    }
    if (insights ? !stats.pipelines.length : !stats.trace_count) {
      if (onlySaved && !saved.size)
        return showMessage(
          "No saved traces",
          "Use the bookmark in a trace to save it in this browser.",
          "Show all traces",
          reset,
        );
      if (Object.keys(params).length)
        return showMessage(
          "No matching traces",
          "Try another date range or clear the filters.",
          "Clear filters",
          reset,
        );
      firstRun();
      return;
    }
    $("#start").hidden = true;
    if (explorer && page && page * pageSize >= stats.trace_count) {
      page = 0;
      return refresh();
    }
    $("#message").hidden = true;
    $("#content").hidden = false;
    $("#charts").hidden = !overview;
    $("#runs").hidden = !overview && !explorer;
    $("#metrics").hidden = insights;
    $("#costCoverage").hidden = insights || !stats.unmeasured_runs;
    $("#insights").hidden = !insights;
    $("#breakdown").hidden = view !== "costs";
    if (insights)
      renderInsights(
        stats,
        (name, failed) => {
          $("#name").value = name;
          $("#status").value = failed ? "error" : "";
          location.hash = "traces";
        },
        reviewPricing,
      );
    else summary(stats, reviewPricing);
    if (openQuality && insights && $("#quality")) {
      openQuality = false;
      $("#quality").click();
    }
    if (overview) charts(models, selectModel);
    if (view === "costs") renderCosts(rows);
    else if (!insights) renderRuns(rows, stats.trace_count);
    $("#export").disabled = false;
    $("#export").onclick = () =>
      open(
        "Export",
        `<h3>Share a report</h3>
        <p>Save an offline summary of the selected runs. Pipeline names and raw traces stay private.</p>
        <a class="primary" download="tracemeter.html" href="api/export?${new URLSearchParams({ ...params, format: "html" })}">${icon("download")} HTML report</a>
        <h3>Raw data</h3><p>Download all ${count(stats.span_count)} spans from matching traces, including attributes and error messages. Review sensitive data before sharing.</p><div class="actions">${["CSV", "JSON"].map((f) => `<a class="primary" download="tracemeter.${f.toLowerCase()}" href="api/export?${new URLSearchParams({ ...params, format: f.toLowerCase() })}">${icon("download")} ${f}</a>`).join("")}</div>`,
      );
  } catch (e) {
    if (signal.aborted) return;
    if (e instanceof RangeError) {
      showMessage("Check your filters", e.message, "Clear filters", reset);
    } else if (automatic) {
      $("#connection").hidden = false;
      $("#connection").textContent =
        "Live update failed. Showing the last results and retrying…";
    } else {
      revision = null;
      showMessage("Unable to load traces", e.message, "Retry", () => refresh());
    }
  } finally {
    if (!signal.aborted) {
      $("#refresh").classList.remove("busy");
      $("#refresh").setAttribute("aria-busy", "false");
    }
  }
}
function change() {
  page = 0;
  $("#custom").hidden = value("period") !== "custom";
  refresh();
}
function setSaved(enabled) {
  onlySaved = enabled;
  $("#saved").setAttribute("aria-pressed", String(enabled));
}
function reset() {
  setSaved(false);
  for (const el of $$("#filters input,#filters select,#custom input,#period"))
    el.value = "";
  change();
}
function navigate() {
  const [hash, query] = location.hash.split("?");
  const link = $$("nav a").find((a) => a.hash === hash) || $("nav a");
  const options = new URLSearchParams(query);
  focused = hash === "#traces" && options.get("run");
  const month = options.get("month");
  if (month && /^\d{4}-(0[1-9]|1[0-2])$/.test(month)) {
    const stamp = new Date(month + "-01T00:00:00Z");
    const localTime = (d) =>
      new Date(+d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
    $("#period").value = "custom";
    $("#after").value = localTime(stamp);
    stamp.setUTCMonth(stamp.getUTCMonth() + 1);
    $("#before").value = localTime(new Date(+stamp - 60000));
  }
  if (hash === "#traces" && options.has("model")) {
    const model = options.get("model");
    $("#model").replaceChildren(new Option(model, model));
  }
  openQuality = hash === "#insights" && options.get("quality") === "1";
  document.body.classList.toggle("focused", !!focused);
  $("#watch").hidden = true;
  $("#watch").replaceChildren();
  $("#start").hidden = true;
  if ($("dialog").open) $("dialog").close();
  view = link.hash.slice(1);
  if (!focused) remember(view);
  document.body.dataset.view = view;
  $$("nav a").forEach((a) =>
    a.setAttribute("aria-current", a === link ? "page" : "false"),
  );
  $("h1").textContent = link.textContent.trim();
  $("#filters").hidden = view !== "traces" || !!focused;
  if (view !== "traces" || focused) {
    setSaved(false);
    $$("#advanced input,#advanced select").forEach((el) => (el.value = ""));
    $("#name").value = $("#status").value = $("#model").value = "";
    modelOptions = null;
    selected.clear();
  }
  $("#content").hidden = true;
  $("#message").textContent = "Loading traces…";
  $("#message").hidden = false;
  change();
}
$("#prev").onclick = () => {
  page--;
  refresh();
  window.scrollTo(0, 0);
};
$("#next").onclick = () => {
  page++;
  refresh();
  window.scrollTo(0, 0);
};
$("#refresh").onclick = () => {
  checkBudget();
  modelOptions = null;
  refresh();
};
$("#reset").onclick = reset;
$("#more").onclick = () => {
  const panel = $("#advanced");
  panel.hidden = !panel.hidden;
  $("#more").setAttribute("aria-expanded", String(!panel.hidden));
};
$("#saved").onclick = () => {
  setSaved(!onlySaved);
  change();
};
document.addEventListener("bookmarks", () => {
  if (onlySaved) change();
  else
    $$("#runs .bookmark").forEach((button) =>
      bookmark(button, button.dataset.id, true),
    );
});
document.addEventListener("keydown", (e) => {
  if (
    e.ctrlKey ||
    e.metaKey ||
    e.altKey ||
    e.target.closest("input,select,textarea,dialog,[contenteditable]")
  )
    return;
  if (e.key === "/") {
    e.preventDefault();
    if (view !== "traces" || focused) {
      window.addEventListener("hashchange", () => $("#name").focus(), {
        once: true,
      });
      location.hash = "traces";
    } else $("#name").focus();
  }
  if (e.key === "?") $("#guide").click();
});
$$("#name,#advanced input").forEach(
  (input) =>
    (input.oninput = () => {
      request?.abort();
      clearTimeout(timer);
      $("#export").disabled = true;
      timer = setTimeout(change, 200);
    }),
);
$$("#period,#group,#filters select,#custom input").forEach(
  (el) => (el.onchange = change),
);
liveUpdates(() => refresh(true));
window.onhashchange = navigate;
restore();
if (document.body.dataset.team === "true") {
  $("#spaces").hidden = false;
  $("#spaces").title = "All products";
  $("#spaces").setAttribute("aria-label", "All products");
  $("#spaces").onclick = () => location.assign("/portfolio");
  $("#budget").hidden = true;
  $(".brand").href = "/portfolio";
}
const onboarding =
  location.hash === "#connect" && document.body.dataset.budgetScope === "demo";
if (onboarding) history.replaceState(null, "", "#overview");
navigate();
if (onboarding) connect();
