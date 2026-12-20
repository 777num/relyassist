from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from mcp import MCPError
from mcp.types import REQUEST_TIMEOUT

from relyassist.config import Settings
from relyassist.environment import read_project_dependencies
from relyassist.mcp_client import ProjectMCPClient
from relyassist.models import ChatRequest, ToolResult
from relyassist.runtime import Runtime
from relyassist.version_binding import initial_environment


@pytest.mark.parametrize(
    ("text", "pin"),
    [
        ("langgraph==0.2.0", "0.2.0"),
        ("langgraph==0.6.*", None),
        ("langgraph==0.2.0\nlanggraph>=0.6", None),
        ("langgraph==0.2.0; python_version<'3.12'", None),
        ("langgraph==0.2.0\nlanggraph @ https://example.invalid/fork.whl", None),
    ],
)
def test_main_pin_must_be_unconditional_and_consistent(tmp_path, text, pin):
    (tmp_path / "requirements.txt").write_text(text, encoding="utf-8")
    result = read_project_dependencies(str(tmp_path), [tmp_path])
    assert result.ok
    assert result.data["dependencies"][0]["declared_pin"] == pin


def test_optional_pin_is_not_a_main_pin(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[project.optional-dependencies]\ndev=["langgraph==0.6.6"]', encoding="utf-8"
    )
    result = read_project_dependencies(str(tmp_path), [tmp_path])
    assert result.ok
    assert result.data["dependencies"][0]["declared_pin"] is None


@pytest.mark.parametrize(
    "text", ["LangGraph >=0.6 怎么存档", "改成0.2.*还能继续吗", "LangGraph==0.6.x"]
)
def test_named_range_does_not_inherit_an_exact_version(text):
    previous = {"version": "0.2.0", "version_source": "current_request", "package": "langgraph"}
    env = initial_environment(ChatRequest(message=text), previous, {"version": "0.6.6"})
    assert env["version"] is None and env["version_source"] == "invalid_target"


def test_version_parser_preserves_prerelease_and_respects_package():
    request = ChatRequest(message="请说明LangGraph版本为0.6.6rc1如何保存会话")
    assert initial_environment(request, {}, {})["version"] == "0.6.6rc1"
    other = request.model_copy(update={"package": "langchain"})
    assert initial_environment(other, {}, {})["version"] is None
    wildcard = ChatRequest(message="LangGraph==0.6.*")
    assert initial_environment(wildcard, {}, {})["version"] is None


@pytest.mark.parametrize("error", [TimeoutError(), MCPError(code=REQUEST_TIMEOUT, message="test")])
async def test_mcp_timeout_has_a_distinct_retriable_code(error):
    client = ProjectMCPClient([])
    client._client = AsyncMock()
    client._client.call_tool.side_effect = error
    result = await client.read_dependencies("fixture")
    assert result.error_code == "MCP_TIMEOUT" and result.retryable


async def test_invalid_success_envelope_is_not_an_empty_project():
    client = ProjectMCPClient([])
    client._client = AsyncMock()
    client._client.call_tool.return_value = SimpleNamespace(
        is_error=False, structured_content={"ok": True, "data": {"dependencies": [{}]}}
    )
    assert (await client.read_dependencies("fixture")).error_code == "MCP_PROTOCOL_ERROR"


async def discard(event, payload):
    pass


async def test_clarification_then_bare_version_restores_the_question(tmp_path):
    rt = Runtime(
        Settings(
            data_dir=tmp_path,
            enable_mcp=False,
            model_provider="extractive",
            embedding_provider="tfidf",
            tracerca_url="",
            _env_file=None,
        )
    )
    try:
        await rt.start()
        rt.store.remember("default", "version", "0.6.6")
        first = await rt.chat(
            ChatRequest(message="checkpoint persistence", project_path=str(tmp_path)), discard
        )
        assert first.environment["mcp_error_code"] == "MCP_DISABLED"
        assert first.status == "clarification" and first.citations == []
        for message in ("0.6.*", ">=0.6, <0.7", "0.6.invalid", "9.9.9"):
            invalid = await rt.chat(
                ChatRequest(thread_id=first.thread_id, message=message), discard
            )
            assert invalid.status == "clarification" and invalid.citations == []
        corrected = await rt.chat(ChatRequest(thread_id=first.thread_id, message="0.2.0"), discard)
        assert corrected.status == "answered" and corrected.warnings
        assert {c.version_scope for c in corrected.citations} == {"==0.2.0"}
    finally:
        await rt.close()


async def test_model_tool_reread_reuses_one_snapshot_per_turn(tmp_path):
    rt = Runtime(
        Settings(
            data_dir=tmp_path,
            max_model_calls=2,
            model_provider="api",
            embedding_provider="tfidf",
            tracerca_url="",
            api_key="",
            _env_file=None,
        )
    )
    try:
        await rt.start()
        rt.read_dependencies = AsyncMock(
            return_value=ToolResult(
                ok=True, data={"dependencies": [{"name": "langgraph", "resolved": "0.2.0"}]}
            )
        )
        plan = {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "fixture",
                    "type": "function",
                    "function": {"name": "read_project_dependencies", "arguments": "{}"},
                }
            ],
        }
        rt.provider.complete = AsyncMock(
            side_effect=[
                {"message": plan, "usage": {}},
                {"message": {"content": "Fixture [S1]"}, "usage": {}},
            ]
        )
        result = await rt.chat(
            ChatRequest(message="checkpoint persistence", project_path=str(tmp_path)), discard
        )
        assert result.status == "answered" and result.tool_calls == 2
        rt.read_dependencies.assert_awaited_once_with(str(tmp_path))
        messages = rt.provider.complete.await_args.args[0]
        tool_message = next(m for m in messages if m["role"] == "tool")
        assert "0.2.0" in tool_message["content"]
    finally:
        await rt.close()
