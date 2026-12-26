import { $, icon } from "./ui.js";
import { open, pricedExample } from "./details.js";

const demo = document.body.dataset.budgetScope === "demo";
const custom = document.body.dataset.customDb === "true";
const project = document.body.dataset.project;
if (project) $(".source").title = "Project · " + project;
const script = project
  ? `python -m tracemeter run --project ${project} --name first_run app.py`
  : custom
    ? 'python -m tracemeter run --db "PATH_TO_DB" --name first_run app.py'
    : demo
      ? "python -m tracemeter run --open app.py"
      : "python -m tracemeter run --name first_run app.py";

function snippet(code) {
  return `<div class="snippet"><pre>${code}</pre><button type="button" class="copy">Copy</button></div>`;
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

function guide() {
  open(
    "Getting started",
    `
    ${demo ? `<p>Stop the demo with Ctrl+C. Install TraceMeter in your app’s Python environment if needed. To install the GitHub preview, run the following command.</p>${snippet('python -m pip install "tracemeter[server] @ git+https://github.com/Kazu-Labs/tracemeter.git@main"')}` : ""}
    <button id="guideSample">Try a priced example</button>
    <h3>Trace an existing script</h3>${record}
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
  $("#connect").onclick = guide;
  $("#failures").onclick = () => {
    $("#period").value = "";
    $("#status").value = "error";
    location.hash = "traces";
  };
}
