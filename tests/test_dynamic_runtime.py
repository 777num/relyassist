"""Scripted model only. The graph, corpus search, SQLite and stdio peers are real."""

import json
import sys
from pathlib import Path

import pytest

from relyassist.config import Settings
from relyassist.models import ChatRequest, Chunk
from relyassist.runtime import Runtime


def requested(call_id, name, **arguments):
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


class Script:
    """Take a scripted planning decision and capture the next generation's exact input."""

    def __init__(self):
        self.next_calls = []
        self.schema = {}
        self.final = []

    async def complete(self, messages, *, tools=None, on_token=None):
        if tools:
            self.schema = {t["function"]["name"]: t["function"] for t in tools}
            message = {"role": "assistant", "content": "", "tool_calls": self.next_calls}
        else:
            self.final = messages
            message = {"role": "assistant", "content": "Use a checkpointer [S1]."}
            await on_token(message["content"])
        return {"message": message, "usage": {}}

    def outputs(self):
        return [
            (m["tool_call_id"], json.loads(m["content"])) for m in self.final if m["role"] == "tool"
        ]


@pytest.fixture
async def scenario(tmp_path, monkeypatch):
    # A tiny, authored corpus makes the generation branch deterministic even as the
    # production document collection changes.
    chunk = Chunk(
        id="checkpoint",
        title="Checkpoint",
        text="Persist state with a checkpointer.",
        repo="test/fixture",
        commit="0" * 40,
        source_url="https://example.invalid/fixture",
        path="checkpoint.md",
        package="langgraph",
        version_scope="==0.6.6",
        snapshot_id="scripted-runtime",
    )
    (tmp_path / "chunks.jsonl").write_text(chunk.model_dump_json(), encoding="utf-8")
    peer = str(Path(__file__).with_name("registry_stdio_peer.py").resolve())
    records = []
    for name in ("left", "right", "without"):
        project = tmp_path / name
        project.mkdir()
        (project / "requirements.txt").write_text("langgraph==0.6.6\n", encoding="utf-8")
        if name != "without":
            records.append(
                {
                    "name": name,
                    "command": sys.executable,
                    "project": str(project),
                    "args": ["-I", "-B", peer, name, "{project}"],
                    "tools": ["read"],
                }
            )
    config = tmp_path / "servers.json"
    config.write_text(json.dumps({"servers": records}), encoding="utf-8")
    runtime = Runtime(
        Settings(
            _env_file=None,
            data_dir=tmp_path / "state",
            corpus_dir=tmp_path,
            project_roots=str(tmp_path),
            mcp_config=config,
            enable_mcp=True,
            dependency_transport="local",
            model_provider="api",
            model="scripted-test-only",
            api_key="",
            embedding_api_key="",
            embedding_provider="tfidf",
            tracerca_url="",
            max_tool_calls=5,
            max_model_calls=2,
        )
    )
    script = Script()
    monkeypatch.setattr(runtime.provider, "complete", script.complete)
    await runtime.start()
    try:
        yield runtime, script
    finally:
        await runtime.close()


async def discard(kind, payload):
    pass


def question(project, thread_id=None):
    return ChatRequest(
        message="How does LangGraph persist checkpoint state with a checkpointer?",
        project_path=str(project),
        thread_id=thread_id,
    )


async def test_dynamic_dispatch_ids_and_scope_changes_on_same_thread(scenario, tmp_path):
    runtime, script = scenario
    left, right = "mcp__left__read", "mcp__right__read"
    script.next_calls = [requested("first", left, value="from-left")]
    first = await runtime.chat(question(tmp_path / "left"), discard)
    assert first.status == "answered" and first.tool_calls == first.model_calls == 2
    assert left in script.schema and right not in script.schema
    assert script.schema[left]["parameters"]["required"] == ["value"]
    [(call_id, out)] = script.outputs()
    assert call_id == "first" and out["data"]["server"] == "left"
    assert out["data"]["tool"] == "read" and out["data"]["value"] == "from-left"

    script.next_calls = [
        requested("stale", left, value="blocked"),
        requested("denied", right, value="blocked", project_path=str(tmp_path / "left")),
        requested("hidden", "mcp__right__other", value="blocked"),
        requested("valid", right, value="from-right"),
    ]
    second = await runtime.chat(question(tmp_path / "right", first.thread_id), discard)
    assert second.status == "answered" and second.tool_calls == 5
    assert right in script.schema and left not in script.schema
    outputs = script.outputs()
    assert [key for key, _ in outputs] == ["stale", "denied", "hidden", "valid"]
    assert [result["error_code"] for _, result in outputs[:3]] == [
        "MCP_TOOL_NOT_ALLOWED",
        "INVALID_TOOL_ARGUMENTS",
        "MCP_TOOL_NOT_ALLOWED",
    ]
    assert outputs[-1][1]["data"]["server"] == "right"
    assert outputs[-1][1]["data"]["value"] == "from-right"
    trace = runtime.store.run(second.run_id, second.project_id)
    assert trace["metadata"]["mcp_tools"] == [right]
    assert [m["tool_call_id"] for m in trace["messages"] if m["type"] == "tool"] == [
        key for key, _ in outputs
    ]

    script.next_calls = [requested("no-longer-visible", right, value="blocked")]
    third = await runtime.chat(question(tmp_path / "without", first.thread_id), discard)
    assert third.status == "answered"
    assert not any(name.startswith("mcp__") for name in script.schema)
    assert script.outputs()[0][1]["error_code"] == "MCP_TOOL_NOT_ALLOWED"


async def test_budget_reserves_manifest_and_trims_calls_and_responses_together(scenario, tmp_path):
    runtime, script = scenario
    runtime.settings.max_tool_calls = 2
    runtime.settings.max_model_calls = 4
    script.next_calls = [
        requested("kept", "mcp__left__read", value="ok"),
        requested("overflow", "mcp__left__read", value="exit"),
    ]
    result = await runtime.chat(question(tmp_path / "left"), discard)
    assert result.status == "answered"
    assert result.tool_calls == 2 and result.model_calls == 2
    assert [k for k, _ in script.outputs()] == ["kept"]
    assert [call["id"] for m in script.final for call in m.get("tool_calls", [])] == ["kept"]
    assert script.outputs()[0][1]["data"]["value"] == "ok"
    trace = runtime.store.run(result.run_id, result.project_id)
    assert [e["name"] for e in trace["events"] if e["kind"] == "tool_result"] == [
        "read_project_dependencies",
        "mcp__left__read",
    ]
