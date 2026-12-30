import { $, $$, money, esc, count, icon, date } from "./ui.js";
import { forms } from "./portfolio-forms.js";

const api = "/portfolio/api";
const dialog = $("dialog");
let data,
  requestId = 0;
const role = () => data.user.role;
const admin = () => role() === "admin";
const editor = () => role() !== "viewer";
const product = (key) => data.products.find((p) => p.key === key);
const action = (name, label, key = "", cls = "") =>
  `<button type="button" data-do="${name}" data-key="${key}" class="${cls}">${label}</button>`;
const go = (p, view = "overview", label = "Open dashboard", query = {}) => {
  const suffix = new URLSearchParams({ month: data.month, ...query });
  return editor()
    ? `<a class="primary" href="/space/p-${p.key}/#${view}?${esc(suffix)}">${label} ${icon("right")}</a>`
    : "";
};
function close() {
  dialog.close();
  $("#form").replaceChildren();
}
$("#close").onclick = close;
dialog.addEventListener("close", () => {
  if (!dialog.open) $("#form").replaceChildren();
});
function open(title, body) {
  $("#title").textContent = title;
  $("#form").innerHTML = body;
  $("#problem").hidden = true;
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
}
function error(message) {
  const alert = dialog.open ? $("#problem") : $("#error");
  alert.hidden = false;
  alert.textContent = message;
}
function signIn() {
  requestId++;
  data = null;
  close();
  $("#panel").replaceChildren();
  $("#tiles").replaceChildren();
  $("#alerts").replaceChildren();
  $("#company").textContent = $("#type").textContent = "";
  $("#workspace").hidden = $("#logout").hidden = $("#settings").hidden = true;
  $("#login").hidden = false;
  $("#signin").reset();
  $("#signin input").focus();
  $("#error").hidden = true;
}
async function fetchData(path, body) {
  const response = await fetch(
    path,
    body
      ? {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-TraceMeter": "workspace",
          },
          body: JSON.stringify(body),
        }
      : { cache: "no-store" },
  );
  if (response.status === 401 && path !== "/session") {
    signIn();
    throw Error("Sign in to continue.");
  }
  const value = await response.json();
  if (!response.ok)
    throw Error(
      typeof value.detail === "string"
        ? value.detail
        : "Check the fields and try again.",
    );
  return value;
}
const post = (name, body) => fetchData(api + "/" + name, body);
const fmt = (value) =>
  value == null
    ? "—"
    : value >= 1000
      ? value.toLocaleString("en-US", { style: "currency", currency: "USD" })
      : money(value);
const percent = (n) =>
  n == null
    ? "—"
    : n.toLocaleString("en-US", { maximumFractionDigits: 1 }) + "%";
const diff = (n) => (n == null ? "—" : (n < 0 ? "−" : "+") + fmt(Math.abs(n)));
const valid = () => data.products.filter((p) => !p.unavailable);
function productLabel(p) {
  return `<strong>${esc(p.name)}</strong><small><i class="dot ${p.last ? "connected" : ""}"></i>${p.environment} · ${p.last ? date(p.last) : p.charges.length ? "Imported" : "Waiting for traces"}</small>`;
}
function metrics() {
  const t = data.totals;
  const tiles = [
    [
      "wallet",
      "Traced spend",
      fmt(t.cost),
      t.unknown || t.unmeasured
        ? `${count(t.unknown)} unpriced steps · ${count(t.unmeasured)} unmeasured runs`
        : "Known costs only",
    ],
    [
      "dollar",
      "Billed",
      fmt(t.bill),
      t.bill == null ? "Import a provider bill" : "Separate from traces",
    ],
    [
      "insights",
      "Potential savings",
      t.cost == null ? "—" : fmt(t.savings),
      "Same tokens · estimated",
    ],
    [
      "chart",
      "Model calls",
      count(t.calls),
      `${count(t.priced_calls)} priced · ${count(t.errors)} failed runs`,
    ],
  ];
  $("#tiles").innerHTML = tiles
    .map(
      ([i, title, value, help]) =>
        `<div><span>${icon(i)}${title}</span><strong class="${i === "insights" && t.savings ? "pos" : ""}">${value}</strong><small>${help}</small></div>`,
    )
    .join("");
  const alerts = valid()
    .filter((p) => p.budget_pct >= 80)
    .map(
      (p) =>
        `<div class="${p.budget_pct >= 100 ? "warn" : ""}">${action("detail", esc(p.name), p.key, "p-link")} · ${percent(p.budget_pct)} of ${fmt(p.budget)} monthly budget used (${p.basis === "bill" ? "billed" : "traced"})</div>`,
    );
  if (data.unavailable)
    alerts.unshift(
      `<div class="warn">${data.unavailable} unavailable products excluded from totals.</div>`,
    );
  $("#alerts").innerHTML = alerts.join("");
}
function table(columns, rows, note) {
  return `<div class="card"><div class="p-table"><table><thead><tr>${columns.map((c) => `<th>${c}</th>`).join("")}</tr></thead><tbody>${rows.map((row) => `<tr>${row.map((cell, i) => `<td ${i && columns[i] ? 'data-label="' + columns[i] + '"' : ""}>${cell}</td>`).join("")}</tr>`).join("")}</tbody></table></div><p class="note">${note}</p></div>`;
}
function empty(title, help, button = "") {
  return `<div class="card empty">${icon("layers")}<h2>${title}</h2><p>${help}</p>${button}</div>`;
}
function products() {
  const peak = Math.max(0, ...valid().map((p) => p.cost || 0));
  const rows = valid().map((p) => {
    const delta =
      p.previous &&
      !p.previous_partial &&
      !p.unknown &&
      !p.unmeasured &&
      p.cost != null
        ? (p.cost / p.previous - 1) * 100
        : null;
    return [
      productLabel(p),
      `<strong>${fmt(p.cost)}</strong>${peak && p.cost ? `<div class="cost-bar"><i style="width:${(100 * p.cost) / peak}%"></i></div>` : ""}${p.unknown || p.unmeasured ? "<small>Partial data</small>" : ""}`,
      delta == null ? "—" : (delta > 0 ? "+" : "") + percent(delta),
      fmt(p.bill),
      count(p.calls),
      p.runs ? percent((p.errors / p.runs) * 100) : "—",
      p.savings ? `<span class="pos">${fmt(p.savings)}</span>` : "—",
      action("detail", "Details", p.key),
    ];
  });
  for (const p of data.products.filter((p) => p.unavailable))
    rows.push([
      `<strong>${esc(p.name)}</strong><small class="warn">Unavailable</small>`,
      ...Array(7).fill("—"),
    ]);
  return (
    table(
      [
        "Product",
        "Traced",
        "vs. prior month",
        "Billed",
        "Calls",
        "Error rate",
        "Potential savings",
        "",
      ],
      rows,
      "Each product uses a separate project. Change compares traced spend with the full preceding month. We hide changes when pricing is incomplete. Partial months can skew results.",
    ) + (suggestions().length ? spotlight() : "")
  );
}
function suggestions() {
  return valid()
    .flatMap((p) => p.opportunities.map((s, i) => ({ p, s, i })))
    .sort((a, b) => b.s.saved - a.s.saved);
}
function spotlight() {
  const { p, s, i } = suggestions()[0];
  return `<section class="card notice"><div class="line"><div><h2>${icon("insights")} Explore ${fmt(s.saved)} in possible savings</h2><p>${esc(p.name)} · Compare ${esc(s.model)} with ${esc(s.target)} across ${count(s.calls)} calls.</p></div>${action("suggestion", "Review estimate", p.key + ":" + i)}</div></section>`;
}
function savings() {
  const tracked = valid()
    .filter((p) => p.tracking)
    .map((p) => {
      const t = p.tracking;
      return `<section class="card notice"><div class="line"><h2>${esc(p.name)} · Since ${date(t.started)}</h2>${editor() ? action("stop", "Stop tracking", p.key) : ""}</div>
 <p>${fmt(t.baseline)} per run before (${count(t.runs)}) · ${fmt(t.after)} after (${count(t.count)} of ${count(t.total)} runs priced)</p>
 <p>${t.change == null ? "Waiting for complete, fully priced runs." : `<strong>${fmt(Math.abs(t.change))} ${t.change >= 0 ? "lower" : "higher"} spend</strong> at the new volume.`} This compares the whole product against its saved average. Traffic mix and other changes can affect it.</p></section>`;
    })
    .join("");
  const options = suggestions()
    .map(
      ({ p, s, i }) =>
        `<section class="card notice"><div class="line"><div><h2>${esc(p.name)} · ${esc(s.model)} → ${esc(s.target)}</h2><p>${count(s.calls)} calls · <strong class="pos">${fmt(s.saved)} estimated savings</strong> this period</p></div>${action("suggestion", "Review estimate", p.key + ":" + i)}</div></section>`,
    )
    .join("");
  return (
    tracked +
    (options ||
      empty(
        "No model switches to suggest",
        "Capture priced generation calls with token counts. TraceMeter only suggests a lower rate from the same provider.",
      )) +
    "<small>Switch estimates use standard text rates. Tracking continues across months until stopped.</small>"
  );
}
function billing() {
  return (
    table(
      ["Product", "Billed", "Traced", "Bill − traces", "Usage estimate", ""],
      valid().map((p) => [
        productLabel(p),
        fmt(p.bill),
        fmt(p.cost),
        diff(p.gap),
        fmt(p.usage),
        action("charges", "Reconcile", p.key),
      ]),
      "Compare the same products, dates and providers. Uploaded bills, usage estimates and traced spend can overlap and are never added together. Missing sources show a dash.",
    ) +
    (editor()
      ? `<section class="card notice"><div class="line"><div><h2>Bring your own data</h2><p>Import a product’s daily charges or token counts. No API key required.</p></div>${action("import", "Import file", "", "primary")}</div></section>`
      : "")
  );
}
function business() {
  return table(
    [
      "Product",
      "Per customer",
      "Per chat",
      "Per document",
      "Per success",
      "% of revenue",
      "",
    ],
    valid().map((p) => [
      productLabel(p) +
        `<small>${p.basis === "bill" ? "Billed" : "Traced"} · ${fmt(p.basis === "bill" ? p.bill : p.cost)}</small>`,
      fmt(p.units.customers),
      fmt(p.units.conversations),
      fmt(p.units.documents),
      fmt(p.units.successful_task),
      percent(p.units.revenue_pct),
      action("units", editor() ? "Edit inputs" : "View inputs", p.key),
    ]),
    "Monthly spend divided by each volume. Cost per success includes failed attempts in spend. Add business totals for this month and choose the cost source under product settings. Incomplete trace pricing leaves unit costs blank.",
  );
}
const screens = { products, savings, billing, business };
function render() {
  const tab = location.hash.slice(1);
  const active = Object.hasOwn(screens, tab) ? tab : "products";
  $$("nav a").forEach((a) =>
    a.setAttribute("aria-current", a.hash === "#" + active ? "page" : "false"),
  );
  $("#panel").innerHTML = !data.products.length
    ? $("#env").value !== "all"
      ? empty(
          "No products in this environment",
          "Change your environment filter or add a product.",
          action("reset", "Show all environments"),
        )
      : empty(
          "Bring your products together",
          admin()
            ? "Start with one app. Connect a workload or import a provider bill, then compare costs across products."
            : "Ask your workspace owner to add a product.",
          admin() ? action("add", "Add your first product", "", "primary") : "",
        )
    : screens[active]();
}
async function load() {
  const rid = ++requestId;
  $("#reload").disabled = true;
  $("#error").hidden = true;
  try {
    const next = await fetchData(
      api +
        "?" +
        new URLSearchParams({
          month: $("#month").value,
          environment: $("#env").value,
        }),
    );
    if (requestId !== rid) return;
    data = next;
    data.receivedAt = performance.now();
    const url = new URL(location.href);
    url.search = new URLSearchParams({
      month: data.month,
      environment: data.environment,
    });
    history.replaceState(null, "", url);
    $("#tiles").hidden = data.products.length === 0;
    $("#reports").hidden = !data.products.length && !data.reports.length;
    $("#login").hidden = true;
    $("#workspace").hidden = false;
    $("#month").value = data.month;
    $("#company").textContent = data.settings.name;
    document.body.dataset.team = String(data.team);
    $("#type").textContent = data.team
      ? "Team workspace · " + data.user.name + " · " + role()
      : "Local workspace · Named projects";
    $("#logout").hidden = !data.team;
    $("#settings").hidden = !admin();
    $("#add").hidden =
      !admin() || (!data.products.length && data.environment === "all");
    $("#updated").textContent =
      "Updated " + new Date(data.now * 1000).toLocaleTimeString();
    metrics();
    render();
  } catch (e) {
    if (rid === requestId) error(e.message);
    if (data) {
      $("#month").value = data.month;
      $("#env").value = data.environment;
    }
  } finally {
    $("#reload").disabled = false;
  }
}
const methods = forms({
  getData: () => data,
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
});
const handle = async (f) => {
  try {
    await f();
  } catch (e) {
    error(e.message);
  }
};
$("#add").onclick = () => methods.add();
$("#reports").onclick = () => methods.reports();
$("#settings").onclick = () => methods.settings();
$("#logout").onclick = () =>
  handle(async () => {
    await fetchData("/session", {});
    signIn();
  });
$("#signin").onsubmit = (e) => {
  e.preventDefault();
  handle(async () => {
    const { personal } = await fetchData("/session", {
      key: $("#signin input").value.trim(),
    });
    $("#signin").reset();
    await load();
    if (personal)
      methods.secret(
        "Save your personal key",
        personal,
        "Your invitation has been used. Store this key securely to sign in again. It will only appear once.",
      );
  });
};
document.addEventListener("click", (e) => {
  const el = e.target.closest("[data-do]");
  if (!el) return;
  handle(async () => {
    el.disabled = true;
    try {
      if (el.dataset.do === "reset") {
        $("#env").value = "all";
        await load();
      } else await methods[el.dataset.do](el.dataset.key, el);
    } finally {
      el.disabled = false;
    }
  });
});
window.onhashchange = () => {
  if (data) render();
};
function restoreFilters() {
  const search = new URLSearchParams(location.search);
  const month = search.get("month") || "";
  $("#month").value =
    /^(?:19[789]\d|[2-9]\d{3})-(?:0[1-9]|1[0-2])$/.test(month) &&
    month <= "9998-12"
      ? month
      : "";
  $("#env").value = search.get("environment") || "all";
  if (!$("#env").value) $("#env").value = "all";
}
restoreFilters();
window.addEventListener("popstate", () => {
  if (!data || dialog.open || $("#reload").disabled) return;
  restoreFilters();
  if ($("#env").value !== data.environment || $("#month").value !== data.month)
    load();
});
$("#month").onchange = $("#env").onchange = $("#reload").onclick = load;
setInterval(() => {
  if (
    data &&
    !document.hidden &&
    !dialog.open &&
    !$("#reload").disabled &&
    !$("main :focus-visible") &&
    getSelection().isCollapsed
  )
    load();
}, 60000);
load();
