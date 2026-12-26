"""A portable, script-free aggregate report. Raw spans never enter the template."""

from __future__ import annotations

from datetime import datetime, timezone
from html import escape
from pathlib import Path
from string import Template


def _date(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%d %b %Y")


def _money(n):
    if n == 0:
        return "$0.00"
    if n >= 1:
        return f"${n:,.2f}"
    digits = 4 if n >= 0.01 else 6 if n >= 0.00001 else 8
    return f"${n:.{digits}f}".rstrip("0")


def _duration(n):
    if n is None:
        return "—"
    return f"{n / 1000:.2f} s" if n >= 1000 else f"{n:,.0f} ms"


def render_report(data: dict, *, include_names: bool = False) -> str:
    total = data["totals"]
    if not total:
        raise ValueError("No matching traces.")
    start, end = _date(data["started"]), _date(data["latest"])
    dates = start if start == end else f"{start} – {end}"
    pipelines = sorted(data["pipelines"], key=lambda p: -p["cost_usd"])
    rows = []
    for index, p in enumerate(pipelines, 1):
        name = escape(p["name"]) if include_names else f"Pipeline {index:02d}"
        share = 100 * p["cost_usd"] / total["cost_usd"] if total["cost_usd"] else 0
        cost = _money(p["cost_usd"]) if p["measured"] else "—"
        if p["priced"] < p["runs"]:
            cost += " *"
        rows.append(f"""<tr><th scope="row">{name}</th>
          <td data-label="Runs">{p["runs"]:,}</td>
          <td data-label="Known cost">{cost}</td>
          <td data-label="Share"><div class="share"><span><i style="width:{share:.3f}%"></i></span>{share:.1f}%</div></td>
          <td data-label="Tokens">{p["tokens"]:,}</td>
          <td data-label="P95">{_duration(p["p95_ms"])}</td>
          <td data-label="Failed">{p["errors"]:,}</td></tr>""")
    notes = []
    if data["unknown"]:
        notes.append(f"* Unpriced spans excluded from spend: {data['unknown']:,}.")
    if total["unmeasured"]:
        notes.append(
            f"* {total['unmeasured']:,} of {total['runs']:,} runs had no recorded model call or cost. Their spend is unknown."
        )
    if total["completed"] < total["runs"]:
        notes.append(f"Latency covers {total['completed']:,} completed runs.")
    privacy = "Pipeline names included." if include_names else "Pipeline names hidden."
    assets = Path(__file__).parent / "server" / "static"
    template = Template((assets / "report.html").read_text(encoding="utf-8"))
    return template.substitute(
        logo=(assets / "mark.svg").read_text(encoding="utf-8"),
        dates=dates,
        runs=f"{total['runs']:,}",
        tokens=f"{total['tokens']:,}",
        spend=_money(total["cost_usd"]) if total["measured"] else "—",
        p95=_duration(total["p95_ms"]),
        failed=f"{total['errors']:,}",
        rows="".join(rows),
        notes=" ".join(notes),
        privacy=privacy,
    )
