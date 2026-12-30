import json
import time
import uuid

import pytest
from fastapi.testclient import TestClient

from tracemeter.portfolio.collect import encode
from tracemeter.portfolio.team import team_app
from tracemeter.tracer import Span

ORIGIN = "https://team.test"
OWNER = "A" * 43
HEADERS = {"Origin": ORIGIN, "X-TraceMeter": "workspace"}
API = "/portfolio/api"
TRACES = "/space/p-support/api/traces"
ENDPOINT = "/collect/support/v1/traces"


@pytest.fixture
def app(tmp_path):
    return team_app(tmp_path, ORIGIN, OWNER)


def client(app):
    return TestClient(app, base_url=ORIGIN, headers=HEADERS)


def login(c, key):
    r = c.post("/session", json={"key": key})
    assert r.status_code == 200
    assert "HttpOnly" in r.headers["set-cookie"] and "Secure" in r.headers["set-cookie"]
    return r.json()["personal"]


def change(c, action, **values):
    response = c.post(f"{API}/{action}", json=values)
    assert response.status_code == 200, response.text
    return response.json()


def setup(c):
    login(c, OWNER)
    change(c, "create", key="support", name="Support", environment="production")
    return change(c, "collector", key="support")["key"]


def packet():
    stamp = time.time() - 2
    span = Span(
        "reply",
        uuid.uuid4().hex,
        start_time=stamp,
        end_time=stamp + 1,
        status="error",
        attributes={
            "private": "Sensitive",
            "gen_ai.request.model": "gpt-4o",
            "gen_ai.usage.input_tokens": 1000,
            "gen_ai.usage.output_tokens": 200,
        },
    )
    body = encode([vars(span)])
    assert b"Sensitive" not in body
    obj = json.loads(body)
    raw = obj["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
    raw["attributes"].append(dict(key="gen_ai.prompt", value={"stringValue": "Sensitive"}))
    raw["status"]["message"] = "Sensitive"
    return obj


def test_team_does_not_expose_local_apis_or_anonymous_reports(app):
    with client(app) as c:
        for path in [API, API + "/report", API + "/node.tgz", TRACES]:
            assert c.get(path).status_code == 401
        assert (
            c.post(
                "/session", json={"key": OWNER}, headers={"origin": "https://other.test"}
            ).status_code
            == 403
        )
        assert c.post("/session", json={"key": "wrong"}).status_code == 401
        assert c.get(API, headers={"host": "other.test"}).status_code == 400
        setup(c)
        for path in ["/projects", "/space/local/", "/space/sample/", "/space/p-support/api/setup"]:
            assert c.get(path).status_code == 404
        assert c.get("/space/p-support/").status_code == 200
        assert c.post("/space/p-support/v1/traces").status_code == 403
        assert (
            c.post(API + "/settings", json={}, headers={"origin": "https://other.test"}).status_code
            == 403
        )
        c.post("/session", json={})
        assert c.get(API).status_code == 401


@pytest.mark.parametrize("role", ["viewer", "editor"])
def test_role_and_single_use_invite(app, role):
    with client(app) as c:
        setup(c)
        invite = change(c, "invite", name="Alex", role=role)["key"]
        with client(app) as guest:
            personal = login(guest, invite)
            assert personal and personal != invite
            assert guest.post("/session", json={"key": invite}).status_code == 401
            login(guest, personal)
            summary = guest.get(API).json()
            assert summary["user"]["role"] == role
            assert "members" not in summary and "collectors" not in summary
            assert guest.get(API + "/report?month=2025-01").status_code == 200
            for name in ("revoke", "invite", "edit", "create", "collector", "settings"):
                assert guest.post(API + "/" + name, json={}).status_code == 403
            allowed = 200 if role == "editor" else 403
            assert guest.get(TRACES).status_code == allowed
            assert (
                guest.post(
                    API + "/volumes", json={"key": "support", "month": "2025-01", "customers": 2}
                ).status_code
                == allowed
            )
            change(c, "revoke", member=summary["user"]["id"])
            assert guest.get(API).status_code == 401
            assert guest.post("/session", json={"key": personal}).status_code == 401


def test_ingest_scoping_atomicity_and_privacy(app):
    with client(app) as c:
        token = setup(c)
        headers = {"Authorization": "Bearer " + token}
        payload = packet()
        assert c.post(ENDPOINT, json=payload).status_code == 401
        assert c.post("/collect/other/v1/traces", headers=headers, json=payload).status_code == 401
        batch = payload["resourceSpans"][0]["scopeSpans"][0]["spans"]
        batch.append({})
        assert c.post(ENDPOINT, headers=headers, json=payload).status_code == 400
        assert c.get(API).json()["totals"]["runs"] == 0
        batch.pop()
        assert c.post(ENDPOINT, headers=headers, content=b"x" * 2000001).status_code == 413
        for _ in range(2):
            assert c.post(ENDPOINT, headers=headers, json=payload).json() == {"spans_written": 1}
        totals = c.get(API).json()["totals"]
        assert totals["calls"] == totals["errors"] == totals["priced_calls"] == 1
        data = c.get("/space/p-support/api/export")
        assert "Sensitive" not in data.text and "gpt-4o" in data.text
        new = change(c, "collector", key="support")["key"]
        assert c.post(ENDPOINT, headers=headers, json=payload).status_code == 401
        change(c, "collector", key="support", disable=True)
        assert (
            c.post(ENDPOINT, headers={"Authorization": "Bearer " + new}, json=payload).status_code
            == 401
        )


def test_origin_validation_and_owner_rotation(tmp_path):
    for origin in ("http://team.test", "https://team.test/path", "https://user@team.test"):
        with pytest.raises(ValueError):
            team_app(tmp_path, origin, OWNER)
    with pytest.raises(ValueError):
        team_app(tmp_path, ORIGIN, "short")
    with client(team_app(tmp_path, ORIGIN, OWNER)) as c:
        login(c, OWNER)
        team_app(tmp_path, ORIGIN, "B" * 43)
        assert c.get(API).status_code == 401
        assert c.post("/session", json={"key": OWNER}).status_code == 401


def test_only_owner_can_switch_cost_source_when_confirming_import(app):
    with client(app) as c, client(app) as guest:
        setup(c)
        login(guest, change(c, "invite", name="Editor", role="editor")["key"])
        data = dict(key="support", source="main", text="date,cost_usd\n2026-06-01,100")
        change(c, "edit", key="support", name="Support", environment="production", budget=120)
        change(guest, "volumes", key="support", month="2026-06", conversations=250, revenue=2000)
        confirm = change(guest, "import", **data)["confirm"]
        assert (
            guest.post(
                API + "/import", json=dict(**data, confirm=confirm, use_bill=True)
            ).status_code
            == 403
        )
        change(guest, "import", **data, confirm=confirm)

        def product():
            return guest.get(API + "?month=2026-06").json()["products"][0]

        assert product()["basis"] == "traces"
        confirm = change(c, "import", **data)["confirm"]
        change(c, "import", **data, confirm=confirm, use_bill=True)
        row = product()
        assert row["basis"] == "bill" and row["budget"] == 120
        assert row["units"]["conversations"] == 0.4 and row["units"]["revenue_pct"] == 5
        assert row["budget_pct"] == pytest.approx(100 * 100 / 120)


def test_team_otlp_protobuf_acknowledgement(app):
    proto = pytest.importorskip("opentelemetry.proto.collector.trace.v1.trace_service_pb2")
    payload = proto.ExportTraceServiceRequest()
    span = payload.resource_spans.add().scope_spans.add().spans.add()
    span.trace_id = uuid.uuid4().bytes
    span.span_id = uuid.uuid4().bytes[:8]
    span.start_time_unix_nano = time.time_ns() - 100000
    span.end_time_unix_nano = time.time_ns()
    span.name = "reply"
    with client(app) as c:
        token = setup(c)
        response = c.post(
            ENDPOINT,
            content=payload.SerializeToString(),
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/x-protobuf"},
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/x-protobuf"
        assert (
            proto.ExportTraceServiceResponse.FromString(response.content)
            == proto.ExportTraceServiceResponse()
        )
        assert c.get(API).json()["totals"]["runs"] == 1
