import { $, get, esc, icon, count } from "./ui.js";
import { open } from "./details.js";
import { saved } from "./bookmarks.js";

const { project, budgetScope, workspace, managed } = document.body.dataset;
const demo = budgetScope === "demo";
const viewKey = "tracemeter.view." + budgetScope;
const label = demo
  ? "Sample data"
  : project ||
    (document.body.dataset.customDb === "true"
      ? "Custom database"
      : "Local DB");

export function remember(view) {
  if (workspace !== "true" || demo) return;
  try {
    localStorage.setItem("tracemeter.last", project ? "p-" + project : "local");
    localStorage.setItem(viewKey, view);
  } catch {}
}
export function restore() {
  if (managed !== "true") return;
  const button = $("#spaces");
  button.hidden = false;
  button.onclick = projects;
  if (workspace !== "true" || demo || location.hash) return;
  try {
    const view = localStorage.getItem(viewKey);
    if (["overview", "costs", "insights", "traces"].includes(view))
      history.replaceState(null, "", "#" + view);
  } catch {}
}
async function projects() {
  open("Projects and data", "<p>Loading…</p>");
  const body = $("#body");
  const marker = body.firstChild;
  try {
    const names =
      workspace === "true" ? await (await fetch("/projects")).json() : [];
    const stats = await get("stats");
    if (marker !== body.firstChild) return;
    const link = (name, key, selected) =>
      `<a href="/space/${encodeURIComponent(key)}/" ${selected ? 'aria-current="true"' : ""}><span>${esc(name)}</span>${selected ? "<small>Current</small>" : icon("right")}</a>`;
    body.innerHTML = `${
      workspace === "true"
        ? `<div class="project-links"><a href="/portfolio"><span>All products</span>${icon("grid")}</a>
      ${link("Local DB", "local", !demo && !project)}
      ${names.map((name) => link(name, "p-" + name, project === name)).join("")}
      ${link("Sample data", "sample", demo)}
      </div><small>Run <code>tracemeter run --project support --name task app.py</code> to start a project.</small>`
        : ""
    }
      <h3>${esc(label)}</h3>
      <p>${count(stats.trace_count)} runs · ${count(stats.span_count)} steps. ${demo ? "This sample is temporary." : "Export your traces before deleting anything you may need later."}</p>
      <div class="actions guide-actions"><a class="primary" href="api/export?format=json" download="traces.json">Export raw data</a>
      ${stats.trace_count && !demo ? '<button class="bad" id="clearRuns">Delete all runs…</button>' : ""}</div>
      <p>Raw exports can include sensitive text and error messages.</p>`;
    if ($("#clearRuns")) $("#clearRuns").onclick = () => confirmDelete();
  } catch {
    if (body.firstChild === marker)
      body.textContent = "Could not load projects. Try again.";
  }
}

export async function changeRun(action, id, state, confirm) {
  const response = await fetch("api/manage", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-TraceMeter": state.instance,
    },
    body: JSON.stringify({ action, id, revision: state.revision, confirm }),
  });
  if (!response.ok)
    throw Error(
      (await response.json()).detail || "Could not update this database.",
    );
}

export async function confirmDelete(run) {
  open(
    run ? "Delete this run?" : "Delete all runs?",
    "<p>Checking local data…</p>",
  );
  const body = $("#body"),
    marker = body.firstChild;
  try {
    const state = await get("changes");
    if (state.instance !== document.body.dataset.instance) {
      body.textContent =
        "The server restarted. Reload this page before deleting runs.";
      return;
    }
    const stats = await get(
      "stats",
      run ? { ids: JSON.stringify([run.trace_id]) } : {},
    );
    if (marker !== body.firstChild) return;
    if (!stats.trace_count) {
      body.textContent = "No matching runs.";
      return;
    }
    body.innerHTML = `<p>Permanently delete <strong>${run ? esc(run.name) : count(stats.trace_count) + " runs"}</strong> and ${count(stats.span_count)} steps from <strong>${esc(label)}</strong>? This removes associated baselines and cannot be undone.</p>
      <label class="analysis-field">Type DELETE to confirm<input id="confirmText" class="control" autocomplete="off"></label>
      <p class="bad" role="alert"></p><div class="actions"><button id="cancelDelete">Cancel</button><button id="deleteNow" class="bad" disabled>Delete permanently</button></div>`;
    const input = $("#confirmText"),
      button = $("#deleteNow");
    input.oninput = () => (button.disabled = input.value !== "DELETE");
    $("#cancelDelete").onclick = () => $("dialog").close();
    button.onclick = async () => {
      input.disabled = button.disabled = true;
      try {
        await changeRun(
          run ? "delete" : "clear",
          run?.trace_id,
          state,
          input.value,
        );
        if (run) saved.delete(run.trace_id);
        else saved.clear();
        try {
          localStorage.setItem(
            "tracemeter.saved." + budgetScope,
            JSON.stringify([...saved]),
          );
        } catch {}
        location.replace(location.pathname + "#traces");
        location.reload();
      } catch (e) {
        body.querySelector('[role="alert"]').textContent = e.message;
      }
    };
    input.focus();
  } catch (e) {
    if (marker === body.firstChild) body.textContent = e.message;
  }
}
