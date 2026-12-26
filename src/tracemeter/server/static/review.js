import { esc, money, count, ms } from "./ui.js";

function explain(item) {
  switch (item.kind) {
    case "cost":
      return [
        item.before
          ? `Cost rose ${Math.round((item.after / item.before - 1) * 100)}%`
          : "Cost rose from zero",
        `${money(item.before)} to ${money(item.after)} since the last successful run. Compare token counts and repeated calls.`,
      ];
    case "models":
      return [
        "Model change",
        `${item.before.join(", ")} → ${item.after.join(", ")}. Check that the switch was intentional.`,
      ];
    case "repeat":
      return [
        `Same step called ${item.count} times`,
        "Check whether these calls are retries or repeated work you could reuse.",
      ];
    case "input":
      return [
        `Large input · ${count(item.size)} tokens`,
        "Review the context sent to this call for redundant history or documents.",
      ];
    case "slow":
      return [
        `Slow call · ${ms(item.ms)}`,
        "Inspect response length and time to first token for this call.",
      ];
  }
}
export function findings(box, review, compare) {
  const items = review.findings;
  const pane = box.querySelector(".run-finding");
  if (!pane) return;
  function draw(i) {
    const item = items[i];
    const [title, hint] = explain(item);
    pane.innerHTML = `<div><strong>${esc(title)}</strong><p>${esc(hint)}</p></div><div class="actions">
      <button class="reviewFinding">${item.step != null ? "Review step" : "Compare runs"}</button>
      ${items.length > 1 ? `<button class="plain" aria-label="Next finding">${i + 1} / ${items.length} →</button>` : ""}</div>`;
    pane.querySelector(".reviewFinding").onclick = () => {
      if (item.step == null) return compare();
      const step = box.querySelectorAll("details")[item.step];
      step.open = true;
      step.querySelector("summary").focus();
      step.scrollIntoView({ block: "nearest" });
    };
    if (items.length > 1)
      pane.querySelector(".plain").onclick = () => draw((i + 1) % items.length);
  }
  draw(0);
}

export function forecast(review) {
  if (!review || !review.complete || review.failed || review.cost_usd == null)
    return "";
  const { cost_usd: cost, suggestion: s } = review;
  return `<section class="forecast"><div><strong>${money(cost * 10000)}</strong> for 10,000 similar runs per month</div>
  ${s ? `<p>Switching ${esc(s.model)} to <strong>${esc(s.target)}</strong> could bring that to <strong>${money(s.projected * 10000)}</strong> at the same token counts. Verify quality first.</p>` : ""}
  <small>Estimate from one run · Assumes similar usage and rates</small></section>`;
}
