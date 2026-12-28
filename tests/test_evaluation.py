import json
import sys
from types import SimpleNamespace

import pytest

from tracemeter.cli import build_parser
from tracemeter.evaluation import EXAMPLES, load_cases, score


def evaluate(*argv):
    args = build_parser().parse_args(["evaluate", *map(str, argv)])
    return args.func(args)


def test_example_report_is_aggregate_and_no_clobber(tmp_path, capsys):
    out = tmp_path / "results.json"
    args = [EXAMPLES / "cases.json", "--recorded", EXAMPLES / "answers.json", "-o", out]
    assert evaluate(*args) == 0
    data = json.loads(out.read_text())
    assert data["recommended"] == "sample-large"
    assert data["models"][0] == dict(
        model="sample-small", passed=3, pass_pct=75, median_ms=230, cost_per_1000=0.25
    )
    assert "Tokyo" not in out.read_text() + capsys.readouterr().out
    assert evaluate(*args, "--min-pass", 75) == 2
    assert json.loads(out.read_text()) == data


def test_same_cases_and_known_cost_required():
    cases = load_cases(EXAMPLES / "cases.json")
    answers = json.loads((EXAMPLES / "answers.json").read_text())
    for bad in (answers[:-1], answers + [answers[0]], [dict(answers[0], latency_ms=-2)]):
        with pytest.raises(ValueError):
            score(cases, bad, 90)
    answers[-1]["cost_usd"] = None
    assert score(cases, answers, 90)["recommended"] is None
    assert score(cases, answers, 75)["recommended"] == "sample-small"


def test_paid_requests_require_matching_preview(monkeypatch, capsys, tmp_path):
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            status="completed",
            output_text="  secret answer  ",
            usage=SimpleNamespace(
                input_tokens=1000,
                output_tokens=200,
                input_tokens_details=SimpleNamespace(cached_tokens=500),
            ),
        )

    def client(**kwargs):
        assert kwargs["max_retries"] == 0
        return SimpleNamespace(responses=SimpleNamespace(create=create), close=lambda: None)

    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=client))
    path = tmp_path / "cases.json"
    path.write_text(json.dumps([dict(id="1", prompt="secret prompt", expected="secret answer")]))
    args = [path, "--live", "gpt-4o", "--json"]
    assert evaluate(*args) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["calls"] == 1 and preview["estimated_usd"] > 0
    approved = [*args, "--approve", preview["approval"]]
    assert evaluate(*approved, "--max-output", 256) == 2
    assert not calls
    capsys.readouterr()
    assert evaluate(*approved) == 0
    assert calls == [
        dict(model="gpt-4o", input="secret prompt", max_output_tokens=128, store=False)
    ]
    result = capsys.readouterr().out
    assert "secret" not in result
    assert json.loads(result)["models"][0]["cost_per_1000"] == pytest.approx(3.875)
    path.write_text(path.read_text().replace("secret prompt", "changed"))
    assert evaluate(*approved) == 2
    assert len(calls) == 1


def test_example_templates_from_installed_package(tmp_path, capsys):
    folder = tmp_path / "custom"
    assert evaluate("--init", folder) == 0
    assert evaluate("--init", folder) == 2
    capsys.readouterr()
    assert evaluate("--example", "--json") == 0
    demo = json.loads(capsys.readouterr().out)
    assert evaluate(folder / "cases.json", "--recorded", folder / "answers.json", "--json") == 0
    assert json.loads(capsys.readouterr().out) == demo


def test_latency_and_pass_rate_must_both_qualify(capsys):
    args = ["--example", "--json", "--max-median-ms", "230"]
    assert evaluate(*args) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["recommended"] is None and report["max_median_ms"] == 230
    assert evaluate(*args, "--min-pass", 75) == 0
    assert json.loads(capsys.readouterr().out)["recommended"] == "sample-small"
    assert evaluate("--example", "--min-pass", 75, "--max-median-ms", 229.99) == 1


@pytest.mark.parametrize("bad", ["nan", "inf", "-1"])
def test_invalid_latency_rejected_before_live_preview(bad, monkeypatch):
    monkeypatch.setattr("tracemeter.evaluation.plan", lambda *a: pytest.fail("unexpected preview"))
    assert evaluate(EXAMPLES / "cases.json", "--live", "gpt-4o", "--max-median-ms", bad) == 2
