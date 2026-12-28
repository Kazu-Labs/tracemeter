import json
from contextlib import closing

import pytest

from tracemeter.cli import build_parser
from tracemeter.storage.sqlite_store import SqliteStore
from tracemeter.tracer import Span


def run(*args):
    parsed = build_parser().parse_args([str(a) for a in args])
    return parsed.func(parsed)


def sample(path, costs):
    with closing(SqliteStore(path)) as db:
        for i, cost in enumerate(costs):
            attrs = {
                "gen_ai.request.model": "private-model",
                "gen_ai.usage.input_tokens": 100,
                "private-key": "private-content",
            }
            if cost is not None:
                attrs["tracemeter.cost.usd"] = cost
            db.write_span(
                Span(
                    "<script>private-name</script>",
                    f"private-id-{i}",
                    start_time=i,
                    end_time=i + 1,
                    attributes=attrs,
                    status="ok" if i else "error",
                    error_message="private-error" if not i else None,
                )
            )
    return path


def test_check_limits(tmp_path, capsys):
    db = sample(tmp_path / "a.db", [0.1, 0.2])
    original = db.read_bytes()
    assert (
        run(
            "check",
            "--db",
            db,
            "--max-cost",
            ".30",
            "--max-errors",
            1,
            "--max-avg-cost",
            ".15",
            "--max-p95-ms",
            1000,
            "--max-tokens",
            200,
        )
        == 0
    )
    assert "PASS" in capsys.readouterr().out
    assert (
        run(
            "check",
            "--db",
            db,
            "--max-cost",
            ".29",
            "--max-errors",
            0,
            "--max-p95-ms",
            999,
            "--max-tokens",
            199,
            "--json",
        )
        == 1
    )
    result = json.loads(capsys.readouterr().out)
    assert not result["passed"]
    assert {c["metric"] for c in result["checks"] if not c["passed"]} == {
        "cost_usd",
        "failed_runs",
        "p95_ms",
        "tokens",
    }
    assert original == db.read_bytes()


def test_check_cost_coverage(tmp_path):
    db = sample(tmp_path / "test.db", [None, 2.0])
    assert run("check", "--db", db, "--max-cost", 3) == 1
    assert run("check", "--db", db, "--max-cost", 3, "--allow-unpriced") == 0
    assert run("check", "--db", db, "--max-errors", 1) == 0
    assert run("check", "--db", db, "--max-cost", 3, "--model", "absent") == 2


def test_check_average_change(tmp_path):
    current = sample(tmp_path / "trial.db", [1.1, 1.1])
    base = sample(tmp_path / "base.db", [1])
    args = ["check", "--db", current, "--baseline", base, "--max-cost-increase-pct"]
    assert run(*args, 10) == 0
    assert run(*args, 9) == 1
    assert run("check", "--db", current, "--baseline", current, "--max-cost-increase-pct", 0) == 2
    assert run("check", "--db", current, "--baseline", base) == 2
    zero = sample(tmp_path / "free.db", [0])
    assert run("check", "--db", current, "--baseline", zero, "--max-cost-increase-pct", 100) == 1


def test_check_bad_inputs(tmp_path, capsys):
    path = tmp_path / "bad.db"
    assert run("check", "--db", path, "--max-cost", 1, "--json") == 2
    assert "error" in json.loads(capsys.readouterr().out)
    assert not path.exists()
    assert run("check", "--db", sample(path, []), "--max-cost", 0) == 2
    assert run("check", "--db", sample(path, [1])) == 2
    for bad in ["nan", "-1", "inf"]:
        with pytest.raises(SystemExit):
            run("check", "--db", path, "--max-cost", bad)


def test_report_redaction(tmp_path):
    db = sample(tmp_path / "sensitive.db", [0.03, None])
    out = tmp_path / "report.html"
    assert run("report", "--db", db, "-o", out) == 0
    html = out.read_text(encoding="utf-8")
    assert "private-" not in html and "sensitive" not in html
    assert "Pipeline 01" in html and "Unpriced spans" in html and "$0.03" in html
    assert "script>" not in html and "default-src 'none'" in html
    assert run("report", "--db", db, "-o", out, "--include-names") == 2
    assert out.read_text(encoding="utf-8") == html
    named = tmp_path / "names.html"
    assert run("report", "--db", db, "--include-names", "-o", named) == 0
    explicit = named.read_text(encoding="utf-8")
    assert "&lt;script&gt;private-name" in explicit and "<script>" not in explicit
    assert "private-content" not in explicit and "private-error" not in explicit


def test_private_markdown_comparison(tmp_path, capsys):
    before = sample(tmp_path / "before.db", [0.01, 0.01])
    after = sample(tmp_path / "after.db", [0.02, 0.02])
    args = ["compare", "--baseline", before, "--markdown", "--monthly-runs", "10000", "--db"]
    assert run(*args, after) == 0
    result = capsys.readouterr().out
    assert "+$100.00" in result and "private" not in result
    assert "Tokens per run | —" in result and "Small sample" in result
    assert run(*args, sample(tmp_path / "unknown.db", [None])) == 0
    assert "Estimated change" not in capsys.readouterr().out
