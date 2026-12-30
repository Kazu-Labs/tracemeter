import { $, icon, esc, get } from "./ui.js";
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

function nodeGuide() {
  const separate = demo && document.body.dataset.workspace !== "true";
  const port = window.location.port === "8765" ? "8766" : "8765";
  const endpoint = separate
    ? "http://127.0.0.1:" + port + "/v1/traces"
    : new URL(
        demo ? "/space/local/v1/traces" : "v1/traces",
        window.location.href,
      ).href;
  const setup = `import { createTraceMeter } from "@kazu-labs/tracemeter";

const meter = createTraceMeter({
  endpoint: ${JSON.stringify(endpoint)},
  onError: console.warn
});`;
  return `<section id="nodeGuide" hidden>
   <p>Use Node.js 18+ on this computer. The package includes TypeScript declarations.</p>
   ${separate ? `<p>This demo is temporary. Start a local dashboard in another terminal and leave it running.</p>${snippet("tracemeter serve --open --port " + port)}` : ""}
   <h3>1. Install the local package</h3>
   <p>Save the package in your app folder, then run the command below.</p>
   <a class="node-download" href="api/setup/tracemeter-node.tgz" download="tracemeter-node.tgz">${icon("download")}Download TraceMeter for Node.js</a>
   ${snippet("npm install ./tracemeter-node.tgz")}
   <h3>2. Connect your app</h3>
   <p>Add this to a server-side ES module. Keep the dashboard running at this address.</p>
   ${snippet(setup)}
   <details><summary>Trace a function</summary>
   <p>Replace generateReply with your function and use the provider and model you actually call. The function should return a result with usage counts.</p>
   ${snippet(`const result = await meter.trace(
  "reply", () => generateReply(),
  { provider: "openai", model: "gpt-4o" }
);`)}
   </details>
   <details><summary>Use Vercel AI SDK</summary>
   <p>Wrap your existing baseModel. Match the middleware version to the model specification, then use model in generateText or streamText.</p>
   ${snippet(`import { wrapLanguageModel } from "ai";

const model = wrapLanguageModel({
  model: baseModel,
  middleware: meter.middleware({ version: "v4" })
});`)}
   </details>
   <p>Choose one integration. Your usual model charges apply.</p>
  </section>`;
}

export function connect() {
  const folderHint =
    source === "Checkout"
      ? " Run this from the TraceMeter checkout."
      : source === "Wheel"
        ? " Run this in the folder containing the wheel."
        : "";
  open(
    "Trace your app",
    `
    <div class="setup-flow">
      ${document.body.dataset.managed === "true" ? `<div class="setup-platform" role="group" aria-label="Application runtime"><button id="pythonSetup" aria-pressed="true">Python</button><button id="nodeSetup" aria-pressed="false">Node.js</button></div>` : ""}
      <section id="pythonGuide">
      <p>Open a second terminal in your app’s Python environment.</p>
      <h3>1. Install TraceMeter <small>${esc(version)} · ${esc(source)}</small></h3>
      <p>Skip this step if you already have this version.${folderHint}</p>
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
            <option value="gemini">Google Gemini</option>
            <option value="openrouter">OpenRouter</option>
            <option value="ollama">Ollama</option>
            <option value="bedrock">AWS Bedrock</option>
            <option value="langchain">LangChain</option>
            <option value="llamaindex">LlamaIndex</option>
          </select>${icon("down")}</span>
        </label>
      </div>
      <p id="fileHint" class="bad" hidden>Enter a .py file path. Leave out quotes, commands and arguments.</p>
      <p id="providerHelp"></p>
      <div id="runCommand">${snippet("")}</div>
      <p>Run from your app folder and check the dashboard for new traces. Your script makes its usual API calls and may incur charges.</p>
      </section>
      ${document.body.dataset.managed === "true" ? nodeGuide() : ""}
      <div id="captureStatus" role="status" hidden></div>
      <div class="setup-check" id="setupCheck" hidden>
        <button id="offlineTest">Test capture offline</button>
        <small role="status" id="offlineResult">Check this dashboard without making an API call.</small>
      </div>
      <div id="pythonHelp">
      <details><summary>Check your app’s Python environment</summary>
        <div id="detected"></div>
        <p>Run this in the app environment to compare versions, clients and pricing.</p>
        ${snippet("python -m tracemeter doctor --test")}
      </details></div>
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
    const help = {
      auto: "Use OpenAI or Anthropic clients created in this Python process.",
      litellm: "Use completion or acompletion through LiteLLM.",
      gemini:
        "Use google-genai Client with generate_content or generate_content_stream.",
      openrouter:
        "Use an OpenAI client pointed at OpenRouter. Reported request cost takes precedence.",
      ollama:
        "Use ollama.chat or generate. Local compute requires a custom rate for cost estimates.",
      bedrock: "Use boto3’s bedrock-runtime client with converse.",
      langchain: "Add the TraceMeter callback from the LangChain guide.",
      llamaindex: "Register the TraceMeter handler from the LlamaIndex guide.",
    };
    const framework = ["langchain", "llamaindex"].includes(client.value);
    $("#providerHelp").textContent = help[client.value];
    if (framework) {
      const link = document.createElement("a");
      link.href =
        "https://github.com/Kazu-Labs/tracemeter/blob/main/docs/integrations.md#" +
        client.value;
      link.textContent = "Open guide";
      link.target = "_blank";
      link.rel = "noopener";
      $("#providerHelp").append(" ", link);
    }
    const provider =
      client.value === "auto" ? "" : " --provider " + client.value;
    const arg = path.includes(" ") || path.includes("\\") ? `"${path}"` : path;
    run.querySelector("pre").textContent = valid
      ? framework
        ? `python ${arg}`
        : `python -m tracemeter run --open --port 0${provider} ${arg}`
      : "";
    run.querySelector("button").textContent = "Copy";
  }
  file.onfocus = () => file.select();
  file.oninput = client.onchange = update;
  update();
  if ($("#nodeSetup")) {
    for (const id of ["pythonSetup", "nodeSetup"]) {
      $("#" + id).onclick = () => {
        const python = id === "pythonSetup";
        $("#pythonGuide").hidden = $("#pythonHelp").hidden = !python;
        $("#nodeGuide").hidden = python;
        $("#pythonSetup").setAttribute("aria-pressed", String(python));
        $("#nodeSetup").setAttribute("aria-pressed", String(!python));
      };
    }
    checkSetup();
  }
}

function guide() {
  if (document.body.dataset.team === "true") {
    open(
      "Team workspace",
      '<p>Open the workspace to connect your product, review shared budgets or import charges. This dashboard is read-only.</p><a class="primary" href="/portfolio">All products</a>',
    );
    return;
  }
  open(
    "Getting started",
    `
    <p>TraceMeter ${esc(version)} · ${esc(source)}</p>
    <div class="actions guide-actions">${demo || (!custom && !project) ? '<button id="guideConnect" class="primary">Trace your app</button>' : ""}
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
  if ($("#guideConnect")) $("#guideConnect").onclick = connect;
}
$("#guide").onclick = guide;

export function firstRun() {
  $("#content").hidden = true;
  $("#message").hidden = true;
  const box = $("#start");
  box.hidden = false;
  if (box.childElementCount) return;
  if (document.body.dataset.team === "true") {
    box.innerHTML =
      '<h2>Waiting for traces</h2><p>Choose the product in your workspace and select Connect app to start collecting calls.</p><a class="primary" href="/portfolio">All products</a>';
    return;
  }
  box.innerHTML = `<h2>Record your first trace</h2>
    ${
      !custom && !project && document.body.dataset.managed === "true"
        ? `<p>Connect Python or Node.js to see model costs, latency and failures. You can also explore a priced example without making a model call.</p>
    <button class="primary" id="startConnect">Trace your app ${icon("right")}</button>`
        : `<p>Run a Python script in a second terminal. TraceMeter times the run and records supported OpenAI and Anthropic calls.</p>${record}`
    }
    <div class="start-actions">
      <button id="pricedExample">Try a priced example</button>
      ${custom ? "" : '<button class="plain" id="example">Run a Python example</button>'}
      <button id="setup" class="plain">Setup guide ${icon("right")}</button>
    </div>
    <small role="status">Waiting for your first trace. This page updates automatically.</small>`;
  if ($("#startConnect")) $("#startConnect").onclick = connect;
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

async function checkSetup() {
  const box = $("#setupCheck"),
    status = $("#captureStatus"),
    button = $("#offlineTest"),
    result = $("#offlineResult");
  box.hidden = false;
  button.onclick = async () => {
    button.disabled = true;
    try {
      const test = await get("setup/test");
      result.textContent = test.passed
        ? "Sample priced and read back in memory. No API call."
        : "Sample capture failed. Run doctor --test.";
    } catch {
      result.textContent = "Reconnect to the dashboard and retry.";
    } finally {
      button.disabled = false;
    }
  };
  let setup;
  try {
    setup = await get("setup");
  } catch {
    result.textContent = "Use tracemeter doctor --test in your terminal.";
    return;
  }
  if (!box.isConnected) return;
  $("#detected").innerHTML =
    `<strong>Dashboard environment · Python ${esc(setup.python)}</strong>
  <small>${esc(setup.clients.join(", ") || "No optional clients detected here. Check your app environment separately.")}</small>
  <small>${esc(setup.pricing)}</small>`;
  if (document.body.dataset.workspace !== "true") return;
  status.hidden = false;
  const waiting = "Waiting for a new run in Local DB…";
  status.textContent = waiting;
  let last;
  async function poll() {
    if (!status.isConnected || !$("dialog").open) return;
    try {
      const response = await fetch("/capture?since=" + setup.since);
      if (!response.ok) throw Error();
      const data = await response.json();
      const stamp = JSON.stringify(data);
      if (data.id && last !== stamp) {
        last = stamp;
        status.innerHTML = "<strong></strong>";
        status.querySelector("strong").textContent = data.calls
          ? `${data.calls} model call${data.calls === 1 ? "" : "s"} captured · ${data.priced} priced`
          : "Timing recorded";
        if (!data.calls)
          status.append(
            " · No model calls yet. Check the selected client and interpreter.",
          );
        if (data.calls > data.priced)
          status.append(" · Check token usage and model rates.");
        const link = document.createElement("a");
        link.href = "/space/local/#traces?run=" + encodeURIComponent(data.id);
        link.textContent = "Inspect run";
        status.append(" ", link);
      } else if (!data.id && status.textContent !== waiting) {
        last = null;
        status.textContent = waiting;
      }
    } catch {
      last = null;
      status.textContent =
        "Check your database with tracemeter doctor. Retrying…";
    }
    setTimeout(poll, 2000);
  }
  poll();
}
