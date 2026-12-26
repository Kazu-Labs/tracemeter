import { $, icon, esc } from "./ui.js";
import { open, pricedExample } from "./details.js";

const demo = document.body.dataset.budgetScope === "demo";
const custom = document.body.dataset.customDb === "true";
const project = document.body.dataset.project;
if (project) $(".source").title = "Project · " + project;
const script = project
  ? `python -m tracemeter run --project ${project} --name first_run app.py`
  : custom
    ? 'python -m tracemeter run --db "PATH_TO_DB" --name first_run app.py'
    : "python -m tracemeter run --name first_run app.py";

function snippet(code) {
  return `<div class="snippet"><pre>${esc(code)}</pre><button type="button" class="copy">Copy</button></div>`;
}
document.addEventListener("click", async (event) => {
  const button = event.target.closest(".snippet .copy");
  if (!button) return;
  const pre = button.previousElementSibling;
  try {
    await navigator.clipboard.writeText(pre.textContent);
    button.textContent = "Copied";
  } catch {
    getSelection().selectAllChildren(pre);
    button.textContent = "Selected";
  }
  setTimeout(() => (button.textContent = "Copy"), 2000);
});

const record = `<p>Replace <code>app.py</code> with your script. ${custom ? "Replace <code>PATH_TO_DB</code> with the database path printed by this server. " : ""}Use the same Python environment as your app. Normal API charges apply.</p>
  ${snippet(script)}`;
const example = `<p>Save this as <code>first_run.py</code>. Each timed step in a run is called a span.</p>
  ${snippet(`import tracemeter as tm

with tm.span("first_run"):
    with tm.span("prepare"):
        print("Hello, TraceMeter!")`)}
  ${snippet(project ? `python -m tracemeter run --project ${project} first_run.py` : "python first_run.py")}
  <p>Open <strong>first_run</strong> and expand <strong>prepare</strong>. This script records timing only. A dash means no price was recorded.</p>`;

const { version, source, install } = document.body.dataset;

export function connect() {
  const location =
    source === "Checkout"
      ? " Run this from the TraceMeter checkout."
      : source === "Wheel"
        ? " Run this in the folder containing the wheel."
        : "";
  open(
    "Trace your app",
    `
    <div class="setup-flow">
      <p>Open a second terminal and activate your app’s Python environment.</p>
      <h3>1. Install TraceMeter <small>${esc(version)} · ${esc(source)}</small></h3>
      <p>Skip this step if you already have this version.${location}</p>
      ${snippet(install)}
      <h3>2. Run your script</h3>
      <div class="fields">
        <label class="analysis-field">Python file
          <input class="control" id="scriptFile" type="text" value="app.py" autocomplete="off" spellcheck="false" aria-describedby="fileHint">
        </label>
        <label class="analysis-field">Client
          <span class="control"><select id="client">
            <option value="auto">OpenAI or Anthropic</option>
            <option value="litellm">LiteLLM</option>
          </select>${icon("down")}</span>
        </label>
      </div>
      <p id="fileHint" class="bad" hidden>Enter a .py file path. Leave out quotes, commands and arguments.</p>
      <div id="runCommand">${snippet("")}</div>
      <p>Run from your app folder to see a live trace in a new tab. Your script makes its usual API calls and may incur charges.</p>
      <details><summary>Check setup without making a call</summary>
        <p>Check your version, client, database and pricing offline.</p>
        ${snippet("python -m tracemeter doctor")}
      </details>
    </div>`,
  );
  const file = $("#scriptFile"),
    client = $("#client"),
    run = $("#runCommand");
  function update() {
    const path = file.value.trim();
    // Only generate commands for plain file paths. Never interpret shell input.
    const valid = /^(?!-)[\p{L}\p{N}_./\\: -]+\.py$/iu.test(path);
    $("#fileHint").hidden = valid;
    file.setAttribute("aria-invalid", String(!valid));
    run.hidden = !valid;
    const provider = client.value === "litellm" ? " --provider litellm" : "";
    const arg = path.includes(" ") || path.includes("\\") ? `"${path}"` : path;
    run.querySelector("pre").textContent = valid
      ? `python -m tracemeter run --open --port 0${provider} ${arg}`
      : "";
    run.querySelector("button").textContent = "Copy";
  }
  file.onfocus = () => file.select();
  file.oninput = client.onchange = update;
  update();
}

function guide() {
  open(
    "Getting started",
    `
    <p>TraceMeter ${esc(version)} · ${esc(source)}</p>
    <div class="actions guide-actions">${demo ? '<button id="guideConnect" class="primary">Trace your app</button>' : ""}
    <button id="guideSample">Try a priced example</button></div>
    ${demo ? "" : `<h3>Trace an existing script</h3>${record}`}
    <p>OpenAI and Anthropic clients are traced automatically. For LiteLLM, add <code>--provider litellm</code> before the script name.</p>
    <p>Run <code>tracemeter doctor</code> to check your setup. Press Ctrl+C to stop the dashboard after a successful run. To revisit a failed run, use the command printed in your terminal.</p>
    <details><summary>Explore the dashboard</summary><p>Press <code>/</code> to search traces and <code>?</code> for this guide. Open a trace to save it or copy its local link. Saved traces stay in this browser for the same database and port.</p>
    <p>Live checks every two seconds. Updates wait while you inspect a dialog or expanded step. Choose Live to pause. In Insights, use Cost per task to estimate spend for a different volume.</p></details>
    ${custom ? "" : `<details><summary>Try a Python example without an API key</summary>${example}${demo ? "<p>Start the dashboard with <code>python -m tracemeter serve</code> after running the example.</p>" : ""}</details>`}
    <details><summary>Investigate a failure</summary>
    <p>Choose Error in Traces, open a run and select Inspect step. Compare with last success shows the previous completed success with the same trace name. Runs that stopped early may have fewer steps.</p>
    <p>To reopen the most recent failure after stopping the dashboard, use this command with the same database.</p>
    ${snippet("tracemeter serve --open --last-error" + (project ? " --project " + project : custom ? ' --db "PATH_TO_DB"' : ""))}</details>
    <details><summary>Track separate projects</summary>
    <p>Replace <code>support</code> with a short lowercase name. Each project has its own local data and budget. Stop the running dashboard before starting another on the same port.</p>
    ${snippet("tracemeter run --open --project support --name first_run app.py")}
    <p>Run <code>tracemeter projects</code> to compare spend across projects.</p></details>
    <details><summary>Check prices and budgets</summary>
    <p>Insights estimates a model switch. Budget tracks spending in this database. Unpriced calls are excluded from totals.</p>
    <p>Bundled rates work offline. To download community rates from LiteLLM and check daily during use, run</p>${snippet("python -m tracemeter prices enable")}
    <p>Use <code>tracemeter prices status</code> to check or <code>tracemeter prices disable</code> to switch back. Recorded costs stay unchanged.</p></details>
    <details><summary>Find your data</summary><p>TraceMeter stores traces in local SQLite. Run <code>tracemeter where${project ? " --project " + project : ""}</code> to find your database. When using <code>--db</code>, use the same file for recording and serving. Keep the server local and review raw exports before sharing.</p></details>
  `,
  );
  $("#guideSample").onclick = pricedExample;
  if (demo) $("#guideConnect").onclick = connect;
}
$("#guide").onclick = guide;

export function firstRun() {
  $("#content").hidden = true;
  $("#message").hidden = true;
  const box = $("#start");
  box.hidden = false;
  if (box.childElementCount) return;
  box.innerHTML = `<h2>Record your first trace</h2>
    <p>Run a Python script in a second terminal. TraceMeter times the run and records supported OpenAI and Anthropic calls.</p>
    ${record}
    <div class="start-actions">
      <button id="pricedExample">Try a priced example</button>
      ${custom ? "" : '<button class="plain" id="example">Run a Python example</button>'}
      <button id="setup" class="plain">Setup guide ${icon("right")}</button>
    </div>
    <small role="status">Waiting for your first trace. This page updates automatically.</small>`;
  $("#setup").onclick = guide;
  $("#pricedExample").onclick = pricedExample;
  if (!custom)
    $("#example").onclick = () => open("Try a no-key example", example);
}

if (demo) {
  $("#tour").hidden = false;
  $("#tour a").onclick = () => {
    $("#period").value = "";
  };
  $("#connect").onclick = connect;
  $("#failures").onclick = () => {
    $("#period").value = "";
    $("#status").value = "error";
    location.hash = "traces";
  };
}
