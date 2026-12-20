import json

import pytest
from fastapi.testclient import TestClient

from relyassist.api import create_app
from relyassist.config import Settings
from relyassist.storage import Store


@pytest.fixture
def client(tmp_path):
    settings = Settings(data_dir=tmp_path, _env_file=None)
    with TestClient(create_app(settings)) as value:
        yield value


def test_chat_sources_history_and_project_isolation(client):
    response = client.post(
        "/api/chat",
        json={
            "message": "checkpointer thread_id persistence",
            "package": "langgraph",
            "version": "0.6.6",
        },
    )
    assert response.status_code == 200
    value = response.json()
    assert value["status"] == "answered"
    assert all(c["version_scope"] == "==0.6.6" for c in value["citations"])
    thread = value["thread_id"]
    assert len(client.get(f"/api/threads/{thread}").json()["messages"]) == 2
    assert client.get(f"/api/threads/{thread}?project_id=other").status_code == 404
    assert (
        client.post(
            "/api/chat", json={"message": "hello", "thread_id": thread, "project_id": "other"}
        ).status_code
        == 404
    )
    trace = client.get(f"/api/runs/{value['run_id']}").json()
    assert trace["source"] == "offline"
    assert trace["events"][0]["kind"] == "retrieval"


def test_memory_crud_persistence_and_isolation(client, tmp_path):
    assert client.put("/api/memory/a", json={"key": "version", "value": "0.2.0"}).status_code == 200
    assert client.get("/api/memory/b").json()["memories"] == []
    store = Store(tmp_path / "app.sqlite3")
    assert store.memories("a")[0]["value"] == "0.2.0"
    client.put("/api/memory/a", json={"key": "version", "value": "0.6.6"})
    assert store.memories("a")[0]["revision"] == 2
    assert client.delete("/api/memory/a/version").json()["deleted"]
    assert store.memories("a") == []


def test_unknown_version_is_not_silently_substituted(client):
    value = client.post(
        "/api/chat",
        json={"message": "checkpoint persistence", "package": "langgraph", "version": "9.9.9"},
    ).json()
    assert value["status"] == "clarification"
    assert value["citations"] == []


def test_stream_event_order_and_terminal_result(client):
    with client.stream(
        "POST",
        "/api/stream",
        json={"message": "checkpoint persistence", "package": "langgraph", "version": "0.6.6"},
    ) as response:
        text = response.read().decode()
    events = [line[7:] for line in text.splitlines() if line.startswith("event: ")]
    assert events[0] == "meta"
    assert "citations" in events and "token" in events
    assert events[-2:] == ["result", "done"]
    payloads = [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]
    assert any(p.get("status") == "answered" for p in payloads)


def test_config_never_returns_credentials(tmp_path):
    settings = Settings(
        data_dir=tmp_path, api_key="secret-value", embedding_api_key="embed-secret", _env_file=None
    )
    with TestClient(create_app(settings)) as client:
        payload = client.get("/api/config").text
        assert "secret-value" not in payload and "embed-secret" not in payload


@pytest.mark.parametrize("transport", ["local", "mcp"])
def test_read_only_mcp_end_to_end_in_chat(client, transport):
    client.app.state.runtime.settings.dependency_transport = transport
    roots = client.get("/api/config").json()["project_roots"]
    value = client.post(
        "/api/chat",
        json={
            "message": "如何保存会话 checkpoint？",
            "project_path": str(__import__("pathlib").Path(roots[0]) / "checkpoint-demo"),
        },
    ).json()
    assert value["environment"]["version_source"] == "lockfile"
    assert value["environment"]["version"] == "0.6.6"
    assert value["tool_calls"] == 1
    trace = client.get(f"/api/runs/{value['run_id']}").json()
    assert trace["metadata"]["dependency_transport"] == transport


def test_requested_target_persists_across_lockfile_followups(client):
    roots = client.get("/api/config").json()["project_roots"]
    first = client.post(
        "/api/chat",
        json={
            "message": "checkpoint persistence",
            "version": "0.2.0",
            "project_path": str(__import__("pathlib").Path(roots[0]) / "checkpoint-demo"),
        },
    ).json()
    second = client.post(
        "/api/chat", json={"message": "改成异步呢？", "thread_id": first["thread_id"]}
    ).json()
    assert second["environment"]["version"] == "0.2.0"
    assert second["environment"]["locked_version"] == "0.6.6"
    assert second["warnings"]
