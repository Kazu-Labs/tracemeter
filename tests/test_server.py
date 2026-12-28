import pytest

try:
    from fastapi.testclient import TestClient
except ModuleNotFoundError as exc:
    if exc.name != "fastapi":
        raise
    pytest.skip("requires the server extra", allow_module_level=True)

from tracemeter.pricing.engine import compute_cost
from tracemeter.server.app import create_app
from tracemeter.storage.sqlite_store import SqliteStore
from tracemeter.tracer import Tracer


@pytest.fixture
def client(tmp_path):
    store = SqliteStore(tmp_path / "test.db")
    tracer = Tracer(store=store)
    with tracer.span("pipeline") as root:
        with tracer.span("call_model") as child:
            child.set_attribute("gen_ai.request.model", "gpt-4o-mini")
            child.set_attribute("gen_ai.usage.input_tokens", 1000)
            child.set_attribute("gen_ai.usage.output_tokens", 500)
            cost = compute_cost("gpt-4o-mini", input_tokens=1000, output_tokens=500)
            child.set_attribute("tracemeter.cost.usd", cost)

    app = create_app(store=store)
    return TestClient(app), root.trace_id


def test_index_serves_html(client):
    c, _ = client
    res = c.get("/")
    assert res.status_code == 200
    assert "TraceMeter" in res.text


def test_list_traces(client):
    c, trace_id = client
    res = c.get("/api/traces")
    assert res.status_code == 200
    data = res.json()
    assert len(data) == 1
    assert data[0]["trace_id"] == trace_id
    assert data[0]["span_count"] == 2
    assert data[0]["total_cost_usd"] > 0


def test_get_trace_detail(client):
    c, trace_id = client
    res = c.get(f"/api/traces/{trace_id}")
    assert res.status_code == 200
    data = res.json()
    assert len(data["spans"]) == 2


def test_get_trace_not_found(client):
    c, _ = client
    res = c.get("/api/traces/does-not-exist")
    assert res.status_code == 404


def test_cost_summary(client):
    c, _ = client
    res = c.get("/api/cost_summary?group_by=model")
    assert res.status_code == 200
    data = res.json()
    assert data[0]["key"] == "gpt-4o-mini"
    assert data[0]["call_count"] == 1


def test_export_json(client):
    c, _ = client
    res = c.get("/api/export?format=json")
    assert res.status_code == 200
    assert len(res.json()) == 2


def test_export_csv(client):
    c, _ = client
    res = c.get("/api/export?format=csv")
    assert res.status_code == 200
    assert "span_id" in res.text.splitlines()[0]


def test_compare_endpoint(tmp_path):
    store = SqliteStore(tmp_path / "test.db")
    tracer = Tracer(store=store)
    with tracer.span("run_a") as a:
        with tracer.span("step") as s:
            s.set_attribute("tracemeter.cost.usd", 0.01)
    with tracer.span("run_b") as b:
        with tracer.span("step") as s:
            s.set_attribute("tracemeter.cost.usd", 0.02)

    app = create_app(store=store)
    c = TestClient(app)
    res = c.get(f"/api/compare?trace_a={a.trace_id}&trace_b={b.trace_id}")
    assert res.status_code == 200
    data = res.json()
    assert round(data["delta"]["cost_usd"], 4) == 0.01


def test_compare_endpoint_missing_trace(tmp_path):
    store = SqliteStore(tmp_path / "test.db")
    app = create_app(store=store)
    c = TestClient(app)
    res = c.get("/api/compare?trace_a=doesnotexist&trace_b=alsomissing")
    assert res.status_code == 404


def test_stats_endpoint(client):
    c, _ = client
    res = c.get("/api/stats")
    assert res.status_code == 200
    data = res.json()
    assert data["trace_count"] == 1
    assert data["span_count"] == 2
    assert data["total_cost_usd"] > 0
    assert data["unknown_cost_span_count"] == 0
    assert data["error_trace_count"] == 0
    assert data["avg_trace_latency_ms"] is not None


def test_stats_and_list_traces_flag_unknown_cost(tmp_path):
    store = SqliteStore(tmp_path / "test.db")
    tracer = Tracer(store=store)
    with tracer.span("pipeline") as root:
        with tracer.span("call_model") as child:
            child.set_attribute("gen_ai.request.model", "some-unpriced-model")
            child.set_attribute("tracemeter.cost.unknown", True)

    app = create_app(store=store)
    c = TestClient(app)

    stats = c.get("/api/stats").json()
    assert stats["unknown_cost_span_count"] == 1
    assert stats["total_cost_usd"] == 0.0

    traces = c.get("/api/traces").json()
    assert traces[0]["trace_id"] == root.trace_id
    assert traces[0]["has_unknown_cost"] is True


def test_cost_summary_flags_unknown_cost_bucket(tmp_path):
    store = SqliteStore(tmp_path / "test.db")
    tracer = Tracer(store=store)
    with tracer.span("call_model") as s:
        s.set_attribute("gen_ai.request.model", "some-unpriced-model")
        s.set_attribute("tracemeter.cost.unknown", True)

    app = create_app(store=store)
    c = TestClient(app)
    res = c.get("/api/cost_summary?group_by=model")
    data = res.json()
    assert data[0]["key"] == "some-unpriced-model"
    assert data[0]["unknown_cost_count"] == 1


def test_complete_runs_match_across_views(tmp_path):
    from tracemeter.tracer import Span

    store = SqliteStore(tmp_path / "window.db")
    store.write_span(Span("run", "a", span_id="root", start_time=86399, end_time=86402))
    store.write_span(
        Span(
            "step_one",
            "a",
            parent_span_id="root",
            start_time=86400,
            end_time=86401,
            status="error",
            attributes={
                "gen_ai.response.model": "custom",
                "gen_ai.usage.input_tokens": 10,
                "gen_ai.usage.output_tokens": 3,
                "tracemeter.cost.usd": 0.125,
            },
        )
    )
    store.write_span(Span("stepXone", "b", start_time=86390, end_time=86391))
    c = TestClient(create_app(store))
    filters = dict(name="STEP_ONE", status="error", model="custom", start_before=86399)
    stats = c.get("/api/stats", params=filters).json()
    assert stats["trace_count"] == stats["error_trace_count"] == 1
    assert stats["span_count"] == 2
    assert stats["daily"][0]["day"] == "1970-01-01"
    assert stats["avg_trace_latency_ms"] == 3000
    (trace,) = c.get("/api/traces", params=filters).json()
    assert trace["name"] == "run"
    assert trace["tokens"] == stats["tokens"] == 13
    (group,) = c.get("/api/cost_summary", params=filters).json()
    assert group["cost_usd"] == trace["total_cost_usd"] == stats["total_cost_usd"] == 0.125
    assert group["key"] == "custom"
    assert len(c.get("/api/export", params=filters).json()) == 2
    assert c.get("/api/stats?start_after=86400").json()["trace_count"] == 0
    assert c.get("/api/stats?name=step_one").json()["trace_count"] == 1
    assert c.get("/api/traces?status=ok").json()[0]["trace_id"] == "b"


def test_pagination_and_weighted_daily_latency(tmp_path):
    from tracemeter.tracer import Span

    store = SqliteStore(tmp_path / "pages.db")
    for trace_id, start, duration in [("a", 5, 2), ("b", 5, 1), ("c", 86400, 6)]:
        store.write_span(Span("test", trace_id, start_time=start, end_time=start + duration))
    c = TestClient(create_app(store))
    stats = c.get("/api/stats").json()
    assert [day["trace_count"] for day in stats["daily"]] == [2, 1]
    assert stats["avg_trace_latency_ms"] == 3000
    pages = [c.get(f"/api/traces?limit=1&offset={i}").json() for i in range(3)]
    assert [p[0]["trace_id"] for p in pages] == ["c", "a", "b"]
    for query in ("limit=-1", "offset=-1", "status=oops"):
        assert c.get("/api/traces?" + query).status_code == 422


def test_dashboard_assets_are_local(client):
    c, _ = client
    for name in (
        "dashboard.css",
        "dashboard.js",
        "charts.js",
        "ui.js",
        "details.js",
        "inter.woff2",
        "mark.svg",
    ):
        assert c.get("/static/" + name).status_code == 200
    assert "Local DB" in c.get("/").text


def test_filter_insights(client):
    c, _ = client
    data = c.get("/api/insights?model=gpt-4o-mini").json()
    assert data["span_count"] == 2
    assert data["pipelines"][0]["name"] == "pipeline"
    assert data["sources"][0]["calls"] == 1
    assert not c.get("/api/insights?name=missing").json()["pipelines"]


def test_budget_utc_boundaries(tmp_path, monkeypatch):
    from datetime import datetime, timezone

    from tracemeter.tracer import Span

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            assert tz == timezone.utc
            return cls(2025, 2, 2, 12, tzinfo=tz)

    monkeypatch.setattr("tracemeter.server.app.datetime", Clock)
    store = SqliteStore(tmp_path / "traces.db")
    c = TestClient(create_app(store=store))
    day = datetime(2025, 2, 2, tzinfo=timezone.utc).timestamp()
    for i, offset in enumerate([-86401, -86400, 0, 50000]):
        store.write_span(
            Span("run", str(i), start_time=day + offset, attributes={"tracemeter.cost.usd": i + 1})
        )
    store.write_span(
        Span("unknown", "u", start_time=day, attributes={"tracemeter.cost.unknown": True})
    )
    assert c.get("/api/budget?period=daily").json() == {
        "spent": 3,
        "unknown": 1,
        "unmeasured": 0,
        "priced_steps": 1,
        "since": "2025-02-02T00:00:00+00:00",
    }
    assert c.get("/api/budget?period=monthly").json()["spent"] == 5
    assert c.get("/api/budget?period=weekly").status_code == 422
    assert str(tmp_path) not in c.get("/").text


def test_report_download(client):
    c, trace_id = client
    response = c.get("/api/export?format=html&model=gpt-4o-mini")
    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]
    assert "Pipeline 01" in response.text and trace_id not in response.text
    assert "gpt-4o-mini" not in response.text and "call_model" not in response.text
    assert c.get("/api/export?format=html&name=missing").status_code == 404


def test_setup_instructions_follow_database_without_disclosing_path(tmp_path, monkeypatch):
    monkeypatch.setenv("TRACEMETER_DB_PATH", str(tmp_path / "default.db"))
    for filename, custom in [("default.db", "false"), ("private-name.db", "true")]:
        store = SqliteStore(tmp_path / filename)
        try:
            html = TestClient(create_app(store=store)).get("/").text
            assert f'data-custom-db="{custom}"' in html
            assert filename not in html
        finally:
            store.close()


def test_project_scopes_budget_and_setup(tmp_path):
    pages = []
    for project in ["support", "orders"]:
        store = SqliteStore(tmp_path / f"{project}.db")
        try:
            pages.append(TestClient(create_app(store=store, project=project)).get("/").text)
        finally:
            store.close()
    assert 'data-project="support"' in pages[0] and 'data-project="orders"' in pages[1]
    assert 'data-custom-db="false"' in pages[0]
    assert str(tmp_path) not in pages[0]
    assert len({html.split('data-budget-scope="')[1].split('"')[0] for html in pages}) == 2


def test_live_revision_tracks_local_and_external_commits(client):
    c, _ = client
    store = c.app.state.store

    def revision():
        return c.get("/api/changes").json()["revision"]

    before = revision()
    assert before == revision()
    with Tracer(store=store).span("first"):
        pass
    local = revision()
    assert local != before
    other = SqliteStore(store.db_path)
    try:
        with Tracer(store=other).span("second"):
            pass
    finally:
        other.close()
    assert revision() != local


def test_whole_trace_filters_across_views(client):
    import json
    from tracemeter.tracer import Span

    c, _ = client
    store = c.app.state.store
    root = Span("checkout", "match", start_time=1, end_time=3)
    store.write_span(root)
    for name, price in (("step1", 0.1), ("step2", 0.2)):
        child = Span(name, "match", parent_span_id=root.span_id, start_time=2, end_time=2.1)
        child.set_attribute("gen_ai.request.model", "test-model")
        child.set_attribute("tracemeter.cost.usd", price)
        if name == "step2":
            child.record_exception(ValueError("Timeout at 50%"))
        store.write_span(child)
    params = dict(
        name="step1",
        error="TIMEOUT at 50%",
        status="error",
        model="test-model",
        min_ms=2000,
        max_ms=2000,
        min_cost=0.3,
        max_cost=0.3,
        ids=json.dumps(["match"]),
    )
    assert c.get("/api/traces", params=params).json()[0]["name"] == "checkout"
    assert c.get("/api/stats", params=params).json()["span_count"] == 3
    assert c.get("/api/insights", params=params).json()["pipelines"][0][
        "avg_cost"
    ] == pytest.approx(0.3)
    assert c.get("/api/cost_summary", params=params).json()[0]["call_count"] == 2
    assert len(c.get("/api/export", params=params).json()) == 3
    for filters in (
        {"min_ms": 2001},
        {"max_ms": 1999},
        {"max_cost": 0.29},
        {"min_cost": 0.31},
        {"error": "%' OR 1=1 --"},
        {"ids": "[]"},
    ):
        assert c.get("/api/traces", params={"name": "checkout", **filters}).json() == []


@pytest.mark.parametrize(
    "params",
    [
        {"ids": "1"},
        {"ids": "["},
        {"ids": "[1]"},
        {"min_ms": -1},
        {"min_cost": "inf"},
        {"max_ms": "nan"},
        {"min_cost": 2, "max_cost": 1},
        {"min_ms": 20, "max_ms": 1},
    ],
)
def test_reject_bad_filters(client, params):
    c, _ = client
    assert c.get("/api/traces", params=params).status_code == 422


def test_unpriced_runs_excluded_from_ranges_and_task_average(client):
    c, _ = client
    tracer = Tracer(store=c.app.state.store)
    for attrs in ({"tracemeter.cost.unknown": True}, {"gen_ai.request.model": "unpriced"}):
        with tracer.span("pipeline"):
            with tracer.span("other") as step:
                step.set_attributes(attrs)
    priced = c.get("/api/traces?min_cost=0").json()
    assert len(priced) == 1
    data = c.get("/api/insights").json()["pipelines"][0]
    assert data["runs"] == 3 and data["priced"] == 1
    assert data["avg_cost"] == priced[0]["total_cost_usd"]


def test_previous_success_only_uses_complete_earlier_runs_of_same_task(client):
    from tracemeter.tracer import Span

    c, _ = client
    store = c.app.state.store
    for trace, start, end, name in [
        ("old", 1, 2, "orders"),
        ("previous", 2, 3, "orders"),
        ("failed-child", 3, 4, "orders"),
        ("similar", 4, 5, "orders v2"),
        ("incomplete", 5, None, "orders"),
        ("overlap", 6, 9, "orders"),
        ("target", 7, 8, "orders"),
        ("newer", 9, 10, "orders"),
    ]:
        store.write_span(Span(name, trace, span_id=trace, start_time=start, end_time=end))
    store.write_span(
        Span(
            "orders",
            "failed-child",
            parent_span_id="failed-child",
            start_time=3,
            end_time=4,
            status="error",
        )
    )
    store.write_span(Span("orders", "similar", parent_span_id="similar", start_time=4, end_time=5))
    for trace in ["old", "unknown"]:
        assert c.get("/api/previous-success", params={"trace_id": trace}).json() is None
    baseline = c.get("/api/previous-success", params={"trace_id": "target"}).json()
    assert baseline["trace_id"] == "previous"
    assert baseline["error_count"] == 0 and "attributes" not in baseline


def test_priced_example_is_isolated(client):
    c, _ = client
    before = c.get("/api/stats").json()
    example = c.get("/api/example").json()
    assert example["measurements"][-1]["known_cost"] == 0.0045
    assert c.get("/api/stats").json() == before
    assert c.get("/api/traces/sample").status_code == 404
    assert c.get("/api/watch?trace_id=sample").json()["spans"] == []


def test_pricing_filter_preserves_whole_runs_and_exports(client):
    c, paid_id = client
    tracer = Tracer(store=c.app.state.store)
    with tracer.span("mixed") as mixed:
        with tracer.span("paid", **{"tracemeter.cost.usd": 0.25}):
            pass
        with tracer.span("missing", **{"gen_ai.request.model": "test-local"}):
            pass
    with tracer.span("free", **{"tracemeter.cost.usd": 0}) as free:
        pass
    with tracer.span("timed") as timed:
        pass

    for pricing, expected in [
        ("priced", {paid_id, free.trace_id}),
        ("unmeasured", {timed.trace_id}),
        ("unpriced", {mixed.trace_id}),
    ]:
        params = {"pricing": pricing}
        traces = c.get("/api/traces", params=params).json()
        assert {r["trace_id"] for r in traces} == expected
        assert c.get("/api/stats", params=params).json()["trace_count"] == len(expected)
        assert c.get("/api/insights", params=params).json()["totals"]["runs"] == len(expected)
        assert {s["trace_id"] for s in c.get("/api/export", params=params).json()} == expected
    assert len(c.get("/api/export?pricing=unpriced&model=test-local").json()) == 3
    assert c.get("/api/stats?pricing=unpriced").json()["total_cost_usd"] == 0.25
    assert c.get("/api/traces?pricing=unpriced&min_cost=0").json() == []
    assert c.get("/api/traces?pricing=unpriced&status=error").json() == []
    assert c.get("/api/traces?pricing=anything").status_code == 422
    assert c.get("/api/setup/tracemeter-node.tgz").status_code == 404
