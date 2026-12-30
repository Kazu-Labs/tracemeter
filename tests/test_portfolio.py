import json
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from tracemeter.portfolio.core import Portfolio, month_window
from tracemeter.portfolio.imports import parse
from tracemeter.portfolio.reports import configure, html_report, maintain, snapshot
from tracemeter.server.workspace import workspace
from tracemeter.storage.sqlite_store import SqliteStore
from tracemeter.tracer import Span


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    return Portfolio()


def record(space, key, start, cost=0.0045, failed=False):
    attrs = {
        "gen_ai.request.model": "gpt-4o",
        "gen_ai.usage.input_tokens": 1000,
        "gen_ai.usage.output_tokens": 200,
    }
    if cost is None:
        attrs["tracemeter.cost.unknown"] = True
    else:
        attrs["tracemeter.cost.usd"] = cost
    with closing(SqliteStore(space.path(key, exists=False))) as store:
        store.write_span(
            Span(
                "private task",
                uuid.uuid4().hex,
                start_time=start,
                end_time=start + 0.1,
                attributes=attrs,
                status="error" if failed else "ok",
            )
        )


def test_utc_named_projects_and_incomplete_pricing(local):
    start, end = [t.timestamp() for t in month_window("2025-01")]
    record(local, "dev", start, None)
    local.product("app", "Customer support", "production", 0.01, create=True)
    record(local, "app", start - 1, 0.02)
    record(local, "app", start, failed=True)
    record(local, "app", end - 1)
    record(local, "app", end, 0.05)
    local.volumes("app", "2025-01", 3, 2, 9, 9)
    local.volumes("dev", "2025-01", 1)
    data = local.summary("2025-01")
    assert data["totals"]["calls"] == 3 and data["totals"]["unknown"] == 1
    assert data["totals"]["cost"] == pytest.approx(0.009)
    assert data["products"][1]["units"]["customers"] is None
    assert data["products"][1]["environment"] == "development"
    (prod,) = local.summary("2025-01", "production")["products"]
    assert prod["calls"] == 2 and prod["errors"] == 1 and prod["previous"] == 0.02
    assert prod["budget_pct"] == pytest.approx(90)
    assert prod["units"] == pytest.approx(
        dict(
            customers=0.003,
            conversations=0.0045,
            documents=0.001,
            revenue_pct=0.1,
            successful_task=0.009,
        )
    )
    assert prod["savings"] > 0
    local.path("app").rename(local.folder / "backup.db")
    data = local.summary("2025-01")
    assert data["unavailable"] == 1 and data["totals"]["calls"] == 1


def test_import_is_a_daily_replacement_and_separate_from_traces(local):
    record(local, "dev", month_window("2025-01")[0].timestamp())
    local.product("dev", "Bot", "production", 10, "bill")
    local.volumes("dev", "2025-01", 5)

    def upload(text, confirm=None):
        return local.invoice("dev", "openai", text, confirm)

    def row():
        return local.summary("2025-01")["products"][0]

    text = "date,cost_usd\n2025-01-01,1\n2025-01-01,2\n2025-01-02,4"
    first = upload(text)
    assert row()["bill"] is None
    assert first["days"] == 2 and first["amount"] == 7
    upload(text, first["confirm"])
    with pytest.raises(ValueError, match="changed"):
        upload(text, first["confirm"])
    again = upload(text)
    assert again["replaced"] == 2 and again["previous"] == 7
    upload(text, again["confirm"])
    fix = "date,cost_usd\n2025-01-01,6"
    upload(fix, upload(fix)["confirm"])
    usage = "date,model,input_tokens,output_tokens\n2025-01-01,gpt-4o,1000,200"
    upload(usage, upload(usage)["confirm"])
    product = row()
    assert product["cost"] == 0.0045 and product["bill"] == 10 and product["usage"] > 0
    assert product["gap"] == pytest.approx(10 - 0.0045)
    assert product["budget_pct"] == 100 and product["units"]["customers"] == 2
    assert local.summary("2025-02")["totals"]["bill"] is None


def test_provider_formats():
    export = {
        "data": [
            {"start_time": 1735689600, "results": [{"amount": {"currency": "usd", "value": 1.25}}]}
        ]
    }
    assert parse(json.dumps(export), "main", "bot")["days"] == {"2025-01-01": 1.25}
    assert parse(
        "start_time,amount_currency,amount_value\n2025-01-02T01:00:00+02:00,USD,1.25", "main", "bot"
    )["days"] == {"2025-01-01": 1.25}


@pytest.mark.parametrize(
    "text",
    [
        "date,cost_usd\n2025-02-29,7",
        "date,cost_usd\n2024-02-29,NaN",
        "date,cost_usd\n2025-01-01,-1",
        "date,cost_usd,currency\n2025-01-01,3,EUR",
        "date,cost_usd,product\n2025-01-01,1,other",
        "date,cost_usd,project_id\n2025-01-01,1,a\n2025-01-02,1,b",
        "date,cost_usd,cost_usd\n2025-01-01,1,2",
        '{"has_more":true,"data":[]}',
        "date,model,input_tokens,output_tokens\n2025-01-01,unknown-model,12,4",
    ],
)
def test_failed_import_has_no_partial_result(text):
    with pytest.raises(ValueError):
        parse(text, "main", "app")


def test_tracking_requires_eligible_complete_runs(local, monkeypatch):
    now = month_window("2025-04")[0].timestamp() + 1000
    monkeypatch.setattr(time, "time", lambda: now)
    record(local, "app", now - 60)
    with pytest.raises(ValueError):
        local.track("app", "2025-04", "not-a-suggestion")
    local.track("app", "2025-04", "gpt-4o")

    def current():
        return local.summary("2025-04")["products"][0]

    assert current()["tracking"]["change"] is None
    with pytest.raises(ValueError):
        local.track("app", "2025-04", "gpt-4o")
    now += 100
    record(local, "app", now - 30, 0.001)
    assert current()["tracking"]["change"] == pytest.approx(0.0035)
    record(local, "app", now - 10, None)
    assert current()["tracking"]["change"] is None
    local.track("app", "2025-04")
    assert "tracking" not in current()


def test_reports_and_opt_in_retention(local, tmp_path):
    with pytest.raises(ValueError):
        configure(local, "Local", "daily", 30, "DELETE")
    team = Portfolio(tmp_path / "shared")
    now = datetime(2025, 3, 1, tzinfo=timezone.utc).timestamp()
    record(team, "app", now - 90 * 86400)
    record(team, "app", now - 300)
    with pytest.raises(ValueError):
        configure(team, "Acme", "daily", 30)
    configure(team, "Acme <script>", "daily", 30, "DELETE")
    with team.db(True) as db:
        db.execute("UPDATE settings SET next_report=?", (now,))
    maintain(team, now, cleanup=True)
    maintain(team, now)
    with team.db() as db:
        (report,) = db.execute("SELECT summary FROM reports")
    result = json.loads(report[0])
    assert result == snapshot(team.summary("2025-02"))
    html = html_report(result)
    assert "&lt;script&gt;" in html and "private task" not in html
    assert team.summary("2024-12")["totals"]["runs"] == 0
    assert team.summary("2025-02")["totals"]["runs"] == 1


def test_loopback_protection_and_input_validation(local):
    origin = "http://localhost"
    headers = {"Origin": origin, "X-TraceMeter": "workspace"}
    with TestClient(workspace(), base_url=origin) as client:
        api = "/portfolio/api"
        new = {"key": "bot", "name": "My bot", "environment": "production"}
        assert client.post(api + "/create", json=new).status_code == 403
        client.headers.update(headers)
        for bad in [
            dict(budget=1e-310),
            dict(key="../bad"),
            dict(environment="other"),
            dict(key=None),
        ]:
            assert client.post(api + "/create", json={**new, **bad}).status_code == 400
        assert local.keys() == []
        assert client.post(api + "/create", json=new).status_code == 200
        assert client.post(api + "/create", json=new).status_code == 400
        assert client.get(api + "?month=2024-13").status_code == 400
        assert client.get(api + "?environment=test").status_code == 400
        assert client.get(api + "/status/bot?since=0").json() == {}
        record(local, "bot", time.time() - 1)
        assert client.get(api + "/status/bot?since=0").json()["priced"] == 1
        assert client.get(api + "/report?month=2025-01").status_code == 200


def test_capture_prefers_recent_call_and_skips_older_runs(local):
    record(local, "bot", 120)
    with closing(SqliteStore(local.path("bot"))) as store:
        spans = [
            Span("started earlier", "older", start_time=90, end_time=149),
            Span(
                "ongoing",
                "older",
                start_time=145,
                end_time=146,
                attributes={"gen_ai.request.model": "other"},
            ),
            Span("timing", "latest", start_time=150, end_time=155),
        ]
        store.write_spans(spans)
        captured = store.capture_since(100)
        assert captured["calls"] == captured["priced"] == 1
        assert captured["cost"] == 0.0045
        assert store.capture_since(125)["id"] == "latest"
        assert store.capture_since(151) == {}


def test_history_groups_boundary_spans_and_marks_missing_prices(local):
    start = month_window("2025-06")[0].timestamp()
    record(local, "bot", start - 100, None)
    with closing(SqliteStore(local.path("bot"))) as store:
        store.write_spans(
            [
                Span("start in May", "crossing", start_time=start - 1, end_time=start + 10),
                Span(
                    "finish in June",
                    "crossing",
                    start_time=start + 5,
                    end_time=start + 9,
                    attributes={"tracemeter.cost.usd": 0.75},
                ),
            ]
        )
    product = local.summary("2025-06")["products"][0]
    assert product["previous"] == 0.75 and product["previous_partial"]
    assert product["last"] == start - 1 and product["cost"] is None


def test_usage_import_cannot_become_bill(local):
    local.product("app", "Customer support", "production", 10, create=True)
    text = "date,model,input_tokens,output_tokens\n2025-01-01,gpt-4o,1000,200"
    preview = local.invoice("app", "main", text)
    with pytest.raises(ValueError, match="actual bills"):
        local.invoice("app", "main", text, preview["confirm"], use_bill=True)
    product = local.summary("2025-01")["products"][0]
    assert product["charges"] == [] and product["basis"] == "traces"
