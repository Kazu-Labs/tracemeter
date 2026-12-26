import { icon } from "./ui.js";

const key = "tracemeter.saved." + document.body.dataset.budgetScope;
export const saved = new Set();
function read() {
  try {
    const items = JSON.parse(localStorage.getItem(key) || "[]");
    if (!Array.isArray(items)) return;
    saved.clear();
    items
      .filter((id) => typeof id === "string")
      .slice(0, 100)
      .forEach((id) => saved.add(id));
  } catch {}
}
read();

function changed() {
  document.dispatchEvent(new Event("bookmarks"));
}
window.addEventListener("storage", (e) => {
  if (e.key === key || !e.key) {
    read();
    changed();
  }
});

export function bookmark(button, id, compact = false) {
  button.dataset.id = id;
  function paint() {
    const active = saved.has(id);
    button.title = active ? "Remove from saved traces" : "Save trace";
    button.setAttribute("aria-label", button.title);
    button.setAttribute("aria-pressed", String(active));
    button.innerHTML =
      icon("bookmark") + (compact ? "" : active ? "Saved" : "Save");
  }
  paint();
  button.onclick = (e) => {
    e.stopPropagation();
    if (saved.has(id)) saved.delete(id);
    else if (saved.size >= 100) {
      alert(
        "You can save 100 traces per database. Remove one to save another.",
      );
      return;
    } else saved.add(id);
    paint();
    try {
      localStorage.setItem(key, JSON.stringify([...saved]));
    } catch {
      button.title = "Saved for this tab only";
    }
    changed();
  };
}

export function traceActions(box, id) {
  const actions = document.createElement("div");
  actions.className = "trace-actions";
  actions.innerHTML =
    '<button class="bookmark"></button><button class="link">Copy local link</button><small role="status"></small>';
  box.prepend(actions);
  bookmark(actions.querySelector(".bookmark"), id);
  const link = new URL(location.pathname, location.origin);
  link.hash = "traces?run=" + encodeURIComponent(id);
  actions.querySelector(".link").onclick = async () => {
    const status = actions.querySelector("small");
    try {
      await navigator.clipboard.writeText(link.href);
      status.textContent = "Copied. Open with this database and port.";
    } catch {
      status.textContent = link.href;
      getSelection().selectAllChildren(status);
    }
  };
}
