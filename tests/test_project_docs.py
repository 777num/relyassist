"""Check the public MCP contract over stdio, independently of the application client."""

import json
import sys
from pathlib import Path

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters

from relyassist.config import Settings
from relyassist.mcp_server import allowed_roots_from_env
from relyassist.project_docs import create_docs_server
from relyassist.runtime import Runtime

QUESTION = "LangGraph StateGraph invoke 时如何给节点传 llm 名称？"
TOOL = "search_project_docs"


def write_files(path, constraint, versions):
    (path / "pyproject.toml").write_text(
        f'[project]\ndependencies=["langgraph{constraint}", "private-unrelated-package"]\n',
        encoding="utf-8",
    )
    (path / "uv.lock").write_text(
        "".join(f'[[package]]\nname="langgraph"\nversion="{v}"\n' for v in versions),
        encoding="utf-8",
    )


@pytest.mark.asyncio
async def test_bound_project_one_session_changed_lock_and_refusals(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    write_files(project, ">=0.2", ["0.2.0"])
    other = tmp_path / "other"
    other.mkdir()
    write_files(other, "==0.6.6", ["0.6.6"])
    params = StdioServerParameters(
        command=sys.executable,
        args=["-I", "-B", "-m", "relyassist.mcp_server", "--project", str(project)],
        env={"RELYASSIST_PROJECT_ROOTS": str(other), "PYTHONUTF8": "1"},
    )
    async with Client(params) as client:
        tools = (await client.list_tools()).tools
        assert [t.name for t in tools] == [TOOL]
        assert set(tools[0].input_schema["properties"]) == {"query", "package"}
        assert tools[0].annotations.read_only_hint is True
        assert "citations" in tools[0].output_schema["properties"]

        async def call(query=QUESTION):
            result = await client.call_tool(TOOL, {"query": query})
            assert not result.is_error
            data = result.structured_content
            assert data["runtime_verified"] is False
            assert not ({"dependencies", "project_path", "manifests"} & data.keys())
            for text in (str(result.content), str(data)):
                assert "private-unrelated-package" not in text and tmp_path.name not in text
            return data

        old = await call()
        assert old["version_source"] == "lockfile" and old["version"] == "0.2.0"
        assert 1 <= len(old["citations"]) <= 3
        # This underspecified query ranks the relevant example second in both
        # snapshots. Test evidence availability and scope, not a top-1 guarantee.
        assert any("config_schema" in c["excerpt"] for c in old["citations"])
        assert all(c["version_scope"] == "==0.2.0" for c in old["citations"])
        # The SDK may reject or ignore surplus fields. Neither can grant a new directory.
        override = await client.call_tool(TOOL, {"query": QUESTION, "project_path": str(other)})
        assert override.is_error or override.structured_content == old
        assert (await client.call_tool(TOOL, {"query": "  "})).is_error
        assert (await client.call_tool(TOOL, {"query": QUESTION, "package": "other"})).is_error
        mismatch = await call("LangGraph 0.6.6 如何配置 StateGraph？")
        assert mismatch["reason"] == "target_mismatch" and not mismatch["citations"]

        write_files(project, ">=0.2", ["0.6.6"])
        new = await call()
        assert new["version"] == "0.6.6"
        assert any("context_schema" in c["excerpt"] for c in new["citations"])
        assert all(c["version_scope"] == "==0.6.6" for c in new["citations"])
        assert all(c["source_url"].startswith("https://github.com/") for c in new["citations"])
        for req, locks, reason in (
            ("==0.2.0", ["0.6.6"], "lock_conflict"),
            (">=0.2", ["0.2.0", "0.6.6"], "multiple_resolutions"),
            (">=0.2", [], "unpinned_declaration"),
            ("==9.9.9", ["9.9.9"], "no_matching_evidence"),
        ):
            write_files(project, req, locks)
            missing = await call()
            assert missing["status"] == "clarification" and missing["reason"] == reason
            assert missing["citations"] == []

        (project / "uv.lock").write_text("[broken", encoding="utf-8")
        bad = await call()
        assert bad["status"] == "error" and bad["reason"] == "MANIFEST_PARSE_ERROR"
        assert not bad["citations"]
        write_files(project, "==0.2.0", [])
        (project / "uv.lock").unlink()
        pin = await call()
        assert pin["version_source"] == "declaration_pin" and pin["version"] == "0.2.0"


def test_bound_server_needs_explicit_project_and_corpus(tmp_path):
    with pytest.raises(ValueError, match="absolute project"):
        create_docs_server(Path("."))
    with pytest.raises(ValueError, match="chunks.jsonl"):
        create_docs_server(tmp_path, tmp_path)


@pytest.mark.parametrize("raw", [None, "", " ", ".", "relative", 1])
def test_blank_or_relative_json_grant_is_rejected(raw, monkeypatch):
    monkeypatch.setenv("RELYASSIST_MCP_ROOTS_JSON", json.dumps([raw]))
    assert allowed_roots_from_env() == []


@pytest.mark.asyncio
async def test_python_reader_and_internal_mcp_enforce_same_boundary(tmp_path):
    project = tmp_path / "allowed"
    project.mkdir()
    write_files(project, ">=0.2", ["0.2.0"])
    outcomes = []
    for transport in ("local", "mcp"):
        runtime = Runtime(
            Settings(
                _env_file=None,
                data_dir=tmp_path / transport,
                project_roots=str(project),
                model_provider="extractive",
                enable_mcp=True,
                dependency_transport=transport,
            )
        )
        try:
            out = await runtime.read_dependencies(str(project))
            assert out.ok and out.data["runtime_verified"] is False
            outcomes.append(out)
            denial = await runtime.read_dependencies(str(tmp_path))
            assert denial.error_code == "PROJECT_ACCESS_DENIED"
            runtime.settings.enable_mcp = False
            denied = await runtime.read_dependencies(str(project))
            assert not denied.ok and denied.error_code == "MCP_DISABLED"
        finally:
            await runtime.close()
    assert outcomes[0] == outcomes[1]
