export const $ = (selector) => document.querySelector(selector);
export const $$ = (selector) => [...document.querySelectorAll(selector)];
const icons = {
  bookmark: "M6 4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v17l-6-4-6 4z",
  insights:
    "M10 3l2.5 6.5L19 12l-6.5 2.5L10 21l-2.5-6.5L1 12l6.5-2.5ZM20 2v5m-2.5-2.5h5",
  wallet:
    "M20 8V6H5a2 2 0 0 1 0-4h12v4M3 4v15a2 2 0 0 0 2 2h15v-5M21 10h-5a3 3 0 1 0 0 6h5z",
  grid: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  layers: "M12 3 2 8l10 5 10-5zM2 12l10 5 10-5M2 16l10 5 10-5",
  chart: "M4 20v-6M10 20V4M16 20V9M22 20v-7",
  book: "M12 6C9 4 5 4 2 5v14q5-2 10 0 5-2 10 0V5q-5-2-10 1v13",
  moon: "M20.8 14A9 9 0 1 1 10 3.2 8 8 0 0 0 20.8 14Z",
  sun: "M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0",
  calendar:
    "M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2ZM7 3v4m10-4v4M3 10h18",
  refresh: "M20 11a8 8 0 1 0-2 7M20 5v6h-6",
  download: "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
  down: "M6 9l6 6 6-6",
  right: "M4 12h16m-6-6 6 6-6 6",
  next: "M9 6l6 6-6 6",
  close: "M6 6l12 12M18 6 6 18",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6",
  dollar: "M12 2v20m5-15c-1-4-10-4-10 1s10 3 10 8-9 5-10 1",
  clock: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2",
  error: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 7v6m0 3v.2",
  trace: "M4 6h6v3H4zm5 6h8v3H9zm5 6h7v3h-7z",
};
export const icon = (key) =>
  `<svg aria-hidden="true" viewBox="0 0 24 24"><path d="${icons[key]}"/></svg>`;
$$("[data-icon]").forEach((el) => (el.outerHTML = icon(el.dataset.icon)));

const systemDark = matchMedia("(prefers-color-scheme: dark)");
function theme() {
  const value = document.documentElement.dataset.theme;
  const dark = value === "dark" || (value !== "light" && systemDark.matches);
  const button = $("#theme");
  button.innerHTML = icon(dark ? "sun" : "moon");
  button.title = "Switch to " + (dark ? "light" : "dark") + " mode";
  button.setAttribute("aria-label", button.title);
  button.onclick = () => {
    document.documentElement.dataset.theme = dark ? "light" : "dark";
    try {
      localStorage.setItem("theme", document.documentElement.dataset.theme);
    } catch {}
    theme();
  };
}
theme();
systemDark.onchange = theme;
window.addEventListener("pageshow", (event) => {
  if (event.persisted && document.body.dataset.team === "true")
    location.reload();
});

// Only interpolate escaped text or formatted numbers into dashboard markup.
export function esc(value) {
  const node = document.createElement("span");
  node.textContent = String(value);
  return node.innerHTML;
}
export const count = (n) => Number(n).toLocaleString();
export const money = (n) =>
  n == null
    ? "—"
    : n > 0 && n < 0.000001
      ? "<$0.000001"
      : "$" +
        Number(n)
          .toFixed(n === 0 || n >= 1 ? 2 : 6)
          .replace(/(\.\d\d\d*?)0+$/, "$1");
export const ms = (n) =>
  n == null
    ? "—"
    : n >= 1000
      ? (n / 1000).toFixed(2) + " s"
      : Math.round(n) + " ms";
export const date = (n) =>
  new Date(n * 1000).toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
export const latency = (run) =>
  run.end_time == null ? null : (run.end_time - run.start_time) * 1000;
export async function get(path, params, signal) {
  const response = await fetch(
    "api/" + path + "?" + new URLSearchParams(params),
    { signal },
  );
  if (response.status === 401 && document.body.dataset.team === "true")
    location.replace("/portfolio");
  if (!response.ok)
    throw Error(
      response.status === 404
        ? "Trace not found. Refresh the dashboard."
        : "Could not load data. Check the server and try again.",
    );
  return response.json();
}
