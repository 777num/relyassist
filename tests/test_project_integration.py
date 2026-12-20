"""The decision to call, actual stdio invocation, scope gate and citation are separate checks."""

import json

from relyassist.config import Settings, signature_registration
from relyassist.models import ChatRequest
from relyassist.runtime import Runtime
from relyassist.tool_evidence import symbol_call
from relyassist.version_binding import initial_environment


async def discard(*args):
    pass


def test_clear_directory_overrides_thread_selection():
    previous = {
        "package": "langgraph",
        "project_path": "/tmp/a",
        "version": "0.6.6",
        "version_source": "current_request",
    }
    keep = initial_environment(ChatRequest(message="graph"), previous, {})
    clear = initial_environment(ChatRequest(message="graph", project_path=""), previous, {})
    assert keep["project_path"] and keep["version"] == "0.6.6"
    assert clear["project_path"] is None and clear["version"] is None


def test_ambiguous_offline_schema_never_guesses():
    item = {
        "function": {
            "name": "demo",
            "parameters": {
                "required": ["symbol"],
                "properties": {"symbol": {"enum": ["StateGraph", "StateGraph.add_node"]}},
            },
        }
    }
    assert not symbol_call("StateGraph 特点", [item], "langgraph")
    assert not symbol_call("参数 StateGraph", [item, item], "langgraph")
    assert not symbol_call("参数 StateGraph.foo", [item], "langgraph")
    assert symbol_call("StateGraph.add_node 的签名", [item], "langgraph")


async def test_docs_empty_static_signature_only_and_cross_version_rejection(tmp_path):
    project = tmp_path / "project"
    site = project / ".venv/Lib/site-packages"
    meta = site / "langgraph-1.0.5.dist-info/METADATA"
    meta.parent.mkdir(parents=True)
    meta.write_text("Name: langgraph\nVersion: 1.0.5\n", encoding="utf-8")
    source = site / "langgraph/graph/state.py"
    source.parent.mkdir(parents=True)
    source.write_text(
        "class StateGraph:\n    def __init__(self, state, context_schema=None): ...\n",
        encoding="utf-8",
    )
    lock = project / "uv.lock"
    lock.write_text('[[package]]\nname="langgraph"\nversion="1.0.5"\n', encoding="utf-8")
    cfg = tmp_path / "servers.json"
    cfg.write_text(json.dumps({"servers": [signature_registration(project)]}), encoding="utf-8")
    rt = Runtime(
        Settings(
            _env_file=None,
            corpus_dir=tmp_path / "empty_docs",
            data_dir=tmp_path / "data",
            project_roots=str(project),
            enable_mcp=True,
            mcp_config=cfg,
            model_provider="extractive",
            embedding_provider="tfidf",
            tracerca_url="",
        )
    )
    try:
        await rt.start()
        query = "LangGraph StateGraph.__init__ 的参数"
        first = await rt.chat(ChatRequest(message=query, project_path=str(project)), discard)
        assert first.status == "answered" and first.model_calls == 0 and first.tool_calls == 2
        assert len(first.citations) == 1 and first.citations[0].chunk_id.startswith("mcp:")
        assert "context_schema" in first.answer and "[S1]" in first.answer
        assert not first.environment["runtime_verified"]
        lock.write_text('[[package]]\nname="langgraph"\nversion="0.2.0"\n', encoding="utf-8")
        second = await rt.chat(ChatRequest(message=query, thread_id=first.thread_id), discard)
        assert not second.citations and second.status == "clarification"
        assert any("MCP_TARGET_MISMATCH" in w for w in second.warnings)
        third = await rt.chat(
            ChatRequest(message=query, thread_id=first.thread_id, project_path=""), discard
        )
        assert not third.citations and third.tool_calls == 0
        assert rt.store.run(third.run_id, third.project_id)["metadata"]["mcp_tools"] == []
    finally:
        await rt.close()


async def test_patch_workaround_needs_more_than_general_guide(tmp_path):
    rt = Runtime(
        Settings(
            _env_file=None,
            data_dir=tmp_path,
            model_provider="extractive",
            embedding_provider="tfidf",
            tracerca_url="",
        )
    )
    try:
        await rt.start()
        result = await rt.chat(
            ChatRequest(message="LangGraph 1.0.5 的 checkpoint 丢失，有适合这个版本的规避方案吗？"),
            discard,
        )
        assert result.status == "clarification" and not result.citations
        assert "补丁版本" in result.answer
    finally:
        await rt.close()
