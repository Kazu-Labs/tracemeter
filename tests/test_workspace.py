"""The launcher exposes only local projects. Mutations require a current local session."""

import errno
import sys
from contextlib import closing
from unittest.mock import Mock, call

import pytest
from fastapi.testclient import TestClient

from tracemeter.browser import bind_local
from tracemeter.cli import main
from tracemeter.projects import project_path
from tracemeter.server.app import create_app
from tracemeter.server.workspace import workspace
from tracemeter.storage.sqlite_store import SqliteStore
from tracemeter.tracer import Span

URL = "http://127.0.0.1:8765"


def test_bare_command_opens_launcher(monkeypatch):
    serve = Mock()
    monkeypatch.setattr("tracemeter.cli.serve_dashboard", serve)
    monkeypatch.setattr(sys, "argv", ["tracemeter"])
    with pytest.raises(SystemExit) as result:
        main()
    assert result.value.code == 0
    app, args, _ = serve.call_args.args
    assert args.open and args.port is None and args.host == "127.0.0.1"
    with TestClient(app, base_url=URL) as client:
        assert "Trace my application" in client.get("/").text


def test_auto_port_fallback_only_on_conflict():
    sock = Mock()
    busy = OSError(errno.EADDRINUSE, "busy")
    sock.bind.side_effect = [busy, None, busy, PermissionError()]
    bind_local(sock, None)
    assert sock.bind.call_args_list == [call(("127.0.0.1", 8765)), call(("127.0.0.1", 0))]
    with pytest.raises(OSError, match="busy"):
        bind_local(sock, 8765)
    with pytest.raises(PermissionError):
        bind_local(sock, None)


def seed(path):
    with closing(SqliteStore(path)) as store:
        for i, task in enumerate(("reply", "reply", "other")):
            store.write_span(Span(task, str(i), start_time=i, end_time=i + 1))


def mutate(client, state, action, trace="0", *, origin=URL, confirm=None, prefix=""):
    return client.post(
        prefix + "/api/manage",
        headers={"Origin": origin, "X-TraceMeter": state["instance"]},
        json=dict(action=action, id=trace, revision=state["revision"], confirm=confirm),
    )


def test_project_switch_persistence_and_isolation(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    local = tmp_path / "local.db"
    monkeypatch.setenv("TRACEMETER_DB_PATH", str(local))
    path = project_path("orders")
    seed(path)
    path.with_name("bad name.db").touch()
    prefix = "/space/p-orders"
    with TestClient(workspace(), base_url=URL) as client:
        assert client.get("/", headers={"host": "untrusted.invalid"}).status_code == 400
        assert client.get("/projects").json() == ["orders"]
        assert client.get("/space/p-unknown/api/stats").status_code == 404
        assert client.get("/space/sample/api/stats").json()["trace_count"] == 71
        assert not local.exists()
        state = client.get(prefix + "/api/traces/0").json()["management"]
        assert mutate(client, state, "pin", prefix=prefix).is_success
        assert client.get(prefix + "/api/traces/2").json()["review"]["baseline"] is None
    seed(local)
    with TestClient(workspace(), base_url=URL) as client:
        review = client.get(prefix + "/api/traces/1").json()["review"]
        assert review["baseline"]["trace_id"] == "0"
        assert client.get("/space/local/api/traces/1").json()["review"]["baseline"] is None
        assert mutate(client, state, "clear", prefix=prefix, confirm="DELETE").status_code == 403
        state = client.get(prefix + "/api/changes").json()
        assert mutate(client, state, "clear", prefix=prefix, confirm="DELETE").is_success
        assert client.get(prefix + "/api/stats").json()["trace_count"] == 0
        assert client.get("/space/local/api/stats").json()["trace_count"] == 3
    assert path.is_file()


def test_manage_guards_and_baseline_cleanup(tmp_path):
    path = tmp_path / "local.db"
    seed(path)
    with closing(SqliteStore(path)) as store:
        assert TestClient(create_app(store)).post("/api/manage").status_code == 404
        app = create_app(store, managed=True)
        with TestClient(app, base_url=URL) as client:

            def current():
                return client.get("/api/changes").json()

            state = current()
            assert mutate(client, state, "pin", origin="https://other.test").status_code == 403
            assert mutate(client, state, "delete").status_code == 400
            assert mutate(client, state, "clear", confirm="delete").status_code == 400
            app.state.running = {"id": "0", "name": "reply"}
            assert "review" not in client.get("/api/traces/0").json()
            assert mutate(client, state, "clear", confirm="DELETE").status_code == 409
            app.state.running = None
            assert mutate(client, state, "pin").is_success
            assert mutate(client, state, "delete", confirm="DELETE").status_code == 409
            state = current()
            with closing(SqliteStore(path)) as writer:
                writer.write_span(Span("reply", "new"))
            assert mutate(client, state, "clear", confirm="DELETE").status_code == 409
            assert mutate(client, current(), "pin", "1").is_success
            assert store.baseline("reply")["trace_id"] == "1"
            assert mutate(client, current(), "unpin", "1").is_success
            assert not store.baseline("reply")
            assert mutate(client, current(), "pin").is_success
            assert mutate(client, current(), "delete", confirm="DELETE").json()["removed"] == 1
            assert not store.baseline("reply")
            assert store.stats()["trace_count"] == 3


def test_running_project_does_not_redirect_local_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    default = tmp_path / "local.db"
    monkeypatch.setenv("TRACEMETER_DB_PATH", str(default))
    path = project_path("orders")
    seed(path)
    with closing(SqliteStore(path)) as store:
        root = create_app(store, project="orders", managed=True)
        app = workspace(root)
        # run --project changes the script's destination after starting the dashboard.
        monkeypatch.setenv("TRACEMETER_DB_PATH", str(path))
        with TestClient(app, base_url=URL) as client:
            assert client.get("/api/stats").json()["trace_count"] == 3
            assert client.get("/space/local/api/stats").json()["trace_count"] == 0
            assert 'data-custom-db="false"' in client.get("/space/local/").text
            assert (
                client.get("/space/p-orders/api/changes").json()
                == client.get("/api/changes").json()
            )


def test_setup_confirms_only_new_local_calls(tmp_path, monkeypatch):
    path = tmp_path / "local.db"
    monkeypatch.setenv("TRACEMETER_DB_PATH", str(path))
    with TestClient(workspace(), base_url=URL) as client:
        info = client.get("/space/sample/api/setup").json()
        assert info["python"] and str(path) not in str(info)
        assert client.get("/space/sample/api/setup/test").json() == {"passed": True}
        capture = "/capture?since=" + str(info["since"])
        assert client.get(capture).json() == {}
        assert not path.exists()
        seed(path)
        assert client.get(capture).json() == {}
        with closing(SqliteStore(path)) as store:
            store.write_span(
                Span(
                    "private",
                    "abc",
                    start_time=info["since"] + 1,
                    end_time=info["since"] + 2,
                    attributes={"gen_ai.request.model": "custom", "tracemeter.cost.usd": 0},
                )
            )
        assert client.get(capture).json() == {"id": "abc", "calls": 1, "priced": 1}


def test_launcher_serves_only_the_bundled_node_package(tmp_path, monkeypatch):
    import io
    import json
    import tarfile
    from tracemeter import __version__

    monkeypatch.setenv("TRACEMETER_DB_PATH", str(tmp_path / "local.db"))
    with TestClient(workspace(), base_url=URL) as client:
        response = client.get("/space/sample/api/setup/tracemeter-node.tgz")
        assert response.status_code == 200
        with tarfile.open(fileobj=io.BytesIO(response.content), mode="r:gz") as archive:
            assert set(archive.getnames()) == {
                "package/" + name
                for name in ("index.js", "index.d.ts", "package.json", "README.md")
            }
            manifest = json.load(archive.extractfile("package/package.json"))
            assert manifest["version"] == __version__
            assert manifest["name"] == "@kazu-labs/tracemeter"
    assert not (tmp_path / "local.db").exists()
