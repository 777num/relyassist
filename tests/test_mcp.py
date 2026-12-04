import asyncio
import json
from pathlib import Path

import mcp.client.stdio
import pytest

from relyassist.mcp_client import ProjectMCPClient


@pytest.mark.asyncio
async def test_real_stdio_discovery_business_errors_and_subprocess_cleanup(tmp_path, monkeypatch):
    processes = []
    original = mcp.client.stdio._create_platform_compatible_process

    async def record_process(**kwargs):
        process = await original(**kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(mcp.client.stdio, "_create_platform_compatible_process", record_process)
    project = tmp_path / "project"
    project.mkdir()
    (project / "pyproject.toml").write_text(
        '[project]\ndependencies=["langgraph>=0.6,<0.7"]\n', encoding="utf-8"
    )
    async with ProjectMCPClient([project]) as client:
        assert await client.list_tools() == ["read_project_dependencies"]
        result = await client.read_dependencies(str(project))
        assert result.ok
        assert result.data["dependencies"][0]["name"] == "langgraph"
        assert result.data["dependencies"][0]["resolved"] is None
        denied = await client.read_dependencies(str(tmp_path))
        assert denied.error_code == "PROJECT_ACCESS_DENIED"
        (project / "pyproject.toml").write_text("[broken", encoding="utf-8")
        bad = await client.read_dependencies(str(project))
        assert bad.error_code == "MANIFEST_PARSE_ERROR"
        # A domain error does not poison the MCP connection.
        (project / "pyproject.toml").write_text(
            '[project]\ndependencies=["httpx==0.28.1"]', encoding="utf-8"
        )
        recovered = await client.read_dependencies(str(project))
        assert recovered.ok
        assert recovered.data["dependencies"][0]["name"] == "httpx"
        assert processes and processes[0].returncode is None
    assert processes[0].returncode is not None
    assert (await client.read_dependencies(str(project))).error_code == "MCP_NOT_CONNECTED"


@pytest.mark.asyncio
async def test_dead_server_is_transport_failure_not_business_failure(tmp_path, monkeypatch):
    processes = []
    original = mcp.client.stdio._create_platform_compatible_process

    async def record_process(**kwargs):
        process = await original(**kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(mcp.client.stdio, "_create_platform_compatible_process", record_process)
    async with ProjectMCPClient([tmp_path], timeout=2) as client:
        processes[0].terminate()
        await processes[0].wait()
        await asyncio.sleep(0)
        result = await client.read_dependencies(str(tmp_path))
        assert result.error_code == "MCP_TRANSPORT_ERROR"
        assert result.retryable is True
    assert processes[0].returncode is not None


@pytest.mark.asyncio
async def test_client_does_not_forward_api_credentials(tmp_path, monkeypatch):
    environments = []
    original = mcp.client.stdio._create_platform_compatible_process

    async def record_process(**kwargs):
        environments.append(kwargs["env"])
        return await original(**kwargs)

    monkeypatch.setattr(mcp.client.stdio, "_create_platform_compatible_process", record_process)
    monkeypatch.setenv("RELYASSIST_API_KEY", "test-secret-not-forwarded")
    monkeypatch.setenv("OPENAI_API_KEY", "test-secret-not-forwarded")
    async with ProjectMCPClient([tmp_path]) as client:
        assert await client.list_tools()
    assert "RELYASSIST_API_KEY" not in environments[0]
    assert "OPENAI_API_KEY" not in environments[0]
    assert json.loads(environments[0]["RELYASSIST_MCP_ROOTS_JSON"]) == [
        str(Path(tmp_path).resolve())
    ]
