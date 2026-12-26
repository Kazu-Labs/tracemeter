import { $, icon, esc, get } from "./ui.js";
import { waterfall } from "./details.js";
import { traceActions } from "./bookmarks.js";

export function liveUpdates(refresh) {
  const toggle = $("#live");
  let live = true;
  function poll() {
    // Leave the user's selection, forms and expanded details undisturbed.
    if (
      !live ||
      document.hidden ||
      $(
        "dialog[open], #watch details[open], #plot:focus-within, #insights:focus-within, #runs :focus-visible, #filters input:focus",
      ) ||
      !getSelection().isCollapsed
    )
      return;
    refresh();
  }
  toggle.onclick = () => {
    live = !live;
    toggle.setAttribute("aria-pressed", String(live));
    toggle.textContent = live ? "Live" : "Paused";
    toggle.title = live
      ? "Pause automatic updates"
      : "Resume automatic updates";
    if (live) poll();
  };
  setInterval(poll, 2000);
  document.addEventListener("visibilitychange", poll);
  $("dialog").addEventListener("close", poll);
}

export async function watch(id, running, signal) {
  const box = $("#watch");
  const active = running?.id === id;
  // An active root is committed only when the script exits.
  const spans = await get(
    "export",
    { ids: JSON.stringify([id]), format: "json" },
    signal,
  );
  if (signal.aborted) return;
  const root = spans.find((s) => !s.parent_span_id);
  const name = active
    ? running.name
    : root?.name || spans[0]?.name || "Trace unavailable";
  const failed = spans.some((s) => s.status === "error");
  const status = active ? "Running" : failed ? "Error" : "Complete";
  box.innerHTML = `<div class="heading"><h2>${esc(name)} ${active || spans.length ? `<span class="badge ${failed ? "bad" : ""}">${status}</span>` : ""}</h2>
  <a href="#traces">All traces ${icon("right")}</a></div>
  <div class="watched">${spans.length ? waterfall({ trace_id: id, spans }) : `<p>${active ? "Waiting for the first step to finish. Each step appears here when it completes." : "This trace isn’t in the current database. Open the link with the original project and port."}</p>`}</div>`;
  if (spans.length) traceActions(box.querySelector(".watched"), id);
  $("#message").hidden = true;
  box.hidden = false;
}
