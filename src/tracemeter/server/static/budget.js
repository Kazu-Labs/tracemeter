import { $, get, icon, money } from "./ui.js";
import { open } from "./details.js";

const key = "tracemeter.budget." + document.body.dataset.budgetScope;
const status = $("#budgetStatus");
const button = $("#budget");
let budget, request;
function read() {
  try {
    const saved = JSON.parse(localStorage.getItem(key));
    if (
      Number.isFinite(saved?.limit) &&
      saved.limit > 0 &&
      ["daily", "monthly"].includes(saved.period)
    )
      return saved;
  } catch {}
  return null;
}

export async function checkBudget() {
  request?.abort();
  budget = read();
  button.classList.toggle("configured", !!budget);
  if (!budget) {
    status.hidden = true;
    status.replaceChildren();
    return;
  }
  request = new AbortController();
  const { signal } = request;
  try {
    const { spent, unknown, unmeasured, priced_steps } = await get(
      "budget",
      { period: budget.period },
      signal,
    );
    if (signal.aborted) return;
    // Match the eight decimal places stored for USD, including 0.04 / 0.05.
    const missing = priced_steps === 0 && (unknown || unmeasured);
    const ratio = Math.round(spent * 1e8) / Math.round(budget.limit * 1e8);
    const level = ratio >= 1 ? "over" : ratio >= 0.8 ? "near" : "normal";
    const title =
      ratio >= 1
        ? "Budget reached"
        : ratio >= 0.8
          ? "Approaching budget"
          : budget.period === "daily"
            ? "Daily budget"
            : "Monthly budget";
    const pct = Math.floor(ratio * 100);
    status.dataset.level = level;
    status.innerHTML = `<b>${title}</b><span>${missing ? "—" : money(spent)} of ${money(budget.limit)} · ${budget.period === "daily" ? "Today" : "This month"} (UTC)${unknown ? ` · ${unknown} unpriced` : ""}${unmeasured ? ` · ${unmeasured} without cost data` : ""}</span>
      <div class="bar"><span style="width:${Math.min(100, ratio * 100)}%"></span></div>
      <b>${missing ? "—" : pct + "%"}</b><button class="plain">Edit</button>`;
    status.querySelector("button").onclick = configure;
  } catch (e) {
    if (signal.aborted) return;
    status.dataset.level = "near";
    status.textContent = "Budget check unavailable. Refresh to retry.";
  }
  status.hidden = false;
}
function configure() {
  open(
    "Budget alerts",
    `<form id="budgetForm">
    <p>Get an alert here at 80% and 100% of your limit. Calls keep running.</p>
    <div class="fields">
      <label class="analysis-field">Limit (USD)<input id="limit" type="number" step="0.01" min="0.01" max="1000000000" placeholder="25.00" required></label>
      <label class="analysis-field">Reset<span class="control"><select id="cycle"><option value="monthly">Monthly</option><option value="daily">Daily</option></select>${icon("down")}</span></label>
    </div>
    <p>Includes all known costs for ${document.body.dataset.project ? "this project" : "this database"}, regardless of filters. Resets at midnight UTC. Saved in this browser and checked every minute while the dashboard is open.</p>
    <div id="saveError" role="alert" class="bad"></div>
    <div class="actions">${budget ? '<button type="button" class="plain" id="removeBudget">Remove limit</button>' : ""}<button class="primary">Save budget</button></div>
  </form>`,
  );
  function save(value) {
    try {
      if (value) localStorage.setItem(key, JSON.stringify(value));
      else localStorage.removeItem(key);
    } catch {
      $("#saveError").textContent =
        "Enable local storage in your browser to save a budget.";
      return;
    }
    $("dialog").close();
    checkBudget();
  }
  if (budget) {
    $("#limit").value = budget.limit;
    $("#cycle").value = budget.period;
    $("#removeBudget").onclick = () => save(null);
  }
  $("#budgetForm").onsubmit = (e) => {
    e.preventDefault();
    save({ limit: $("#limit").valueAsNumber, period: $("#cycle").value });
  };
  $("#limit").focus();
}
button.onclick = configure;
window.addEventListener("storage", (e) => {
  if (e.key === key || e.key === null) checkBudget();
});
setInterval(() => {
  if (budget && !document.hidden) checkBudget();
}, 60000);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) checkBudget();
});
checkBudget();
