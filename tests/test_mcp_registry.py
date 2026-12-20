"""Real stdio discovery, validation, routing, failure isolation and cleanup."""

import asyncio
import json
import sys
from pathlib import Path

import mcp.client.stdio
import pytest

from relyassist.mcp_registry import MCPRegistry

PEER = str(Path(__file__).with_name("registry_stdio_peer.py").resolve())
READ = "mcp__one__read"


def server(project, name="one", **overrides):
    return {
        "name": name,
        "project": str(project),
        "command": sys.executable,
        "args": ["-I", "-B", PEER, name, "{project}"],
        "tools": ["read"],
        **overrides,
    }


def config(path, *rows):
    target = path / "registry.json"
    target.write_text(json.dumps({"servers": rows}), encoding="utf-8")
    return target


@pytest.fixture
def spawned(monkeypatch):
    processes = []
    launch = mcp.client.stdio._create_platform_compatible_process

    async def observe(**kwargs):
        process = await launch(**kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(mcp.client.stdio, "_create_platform_compatible_process", observe)
    return processes


async def test_discovery_pagination_namespace_and_refresh(tmp_path, monkeypatch, spawned):
    monkeypatch.setenv("RELYASSIST_API_KEY", "not-forwarded")
    one = server(tmp_path, tools=["read", "write", "redirect"])
    two = server(tmp_path, "two")
    file = config(tmp_path, one, two)
    async with MCPRegistry(file, [tmp_path], str(tmp_path)) as reg:
        assert reg.warnings == ["MCP_TOOLS_FILTERED:one"]
        assert [x["function"]["name"] for x in reg.tools] == [READ, "mcp__two__read"]
        assert reg.tools[0]["function"]["parameters"]["additionalProperties"] is False
        for name in ("one", "two"):
            ret = await reg.call(f"mcp__{name}__read", {"value": "ok"})
            assert ret.ok and ret.data == {
                "server": name,
                "tool": "read",
                "value": "ok",
                "secret_inherited": False,
                "inside_project": False,
            }
        config(tmp_path, two)
        assert len(reg.tools) == 2  # no route mutation between planning and execution
    assert len(spawned) == 2 and all(p.returncode is not None for p in spawned)
    assert (await reg.call(READ, {"value": "ok"})).error_code == "MCP_TOOL_NOT_ALLOWED"
    async with MCPRegistry(file, [tmp_path], str(tmp_path)) as reg:
        assert [x["function"]["name"] for x in reg.tools] == ["mcp__two__read"]


async def test_selection_and_invalid_config_never_spawn(tmp_path, spawned):
    other = tmp_path / "different"
    other.mkdir()
    one = server(tmp_path)
    file = config(tmp_path, one)
    for conf, roots, project in [
        (None, [tmp_path], str(tmp_path)),
        (file, [tmp_path], None),
        (file, [tmp_path], str(other)),
        (file, [other], str(tmp_path)),
        (file, [], str(tmp_path)),
    ]:
        async with MCPRegistry(conf, roots, project) as reg:
            assert not reg.tools
    for rows in [
        (one, one),
        (server(tmp_path, command="python"),),
        (server(tmp_path, args=["-m", "server"]),),
        (server(tmp_path, env={"UNSAFE": "not permitted"}),),
        (server(tmp_path, "bad__alias"),),
        (server(tmp_path, "bad_"),),
        (server(tmp_path, tools=[]),),
    ]:
        async with MCPRegistry(config(tmp_path, *rows), [tmp_path], str(tmp_path)) as reg:
            assert not reg.tools and reg.warnings
    file.write_text("[broken", encoding="utf-8")
    async with MCPRegistry(file, [tmp_path], str(tmp_path)) as reg:
        assert reg.warnings == ["MCP_CONFIG_UNAVAILABLE"]
    assert spawned == []


async def test_input_output_limits_and_disconnect(tmp_path):
    file = config(tmp_path, server(tmp_path))
    async with MCPRegistry(file, [tmp_path], str(tmp_path)) as reg:
        for args in (
            {},
            {"value": 3},
            {"value": ""},
            {"value": "x" * 4097},
            {"value": "ok", "project_path": "ignored"},
        ):
            assert (await reg.call(READ, args)).error_code == "INVALID_TOOL_ARGUMENTS"
        for name in ("read", "other", "mcp__one__write", "mcp__one__other"):
            assert (await reg.call(name, {})).error_code == "MCP_TOOL_NOT_ALLOWED"
        for value, error in [
            ("big", "MCP_RESULT_TOO_LARGE"),
            ("unstructured", "MCP_PROTOCOL_ERROR"),
            ("business", "MCP_TOOL_ERROR"),
            ("exit", "MCP_TRANSPORT_ERROR"),
        ]:
            result = await reg.call(READ, {"value": value})
            assert result.error_code == error and "hidden detail" not in result.model_dump_json()


async def test_timeout_and_broken_pagination_leave_other_peers_usable(tmp_path, spawned):
    file = config(
        tmp_path, server(tmp_path, "repeat"), server(tmp_path, timeout=0.7), server(tmp_path, "ok")
    )
    async with MCPRegistry(file, [tmp_path], str(tmp_path)) as reg:
        assert reg.warnings == ["MCP_DISCOVERY_FAILED:repeat"]
        failed = await reg.call(READ, {"value": "wait"})
        assert failed.error_code == "MCP_TIMEOUT" and failed.retryable
        assert (await reg.call("mcp__ok__read", {"value": "ok"})).ok
    assert len(spawned) == 3 and all(p.returncode is not None for p in spawned)


async def test_discovery_timeout_and_schema_failures_do_not_block_valid_sibling(tmp_path, spawned):
    cfg = config(
        tmp_path,
        server(tmp_path, "slow", timeout=0.4),
        server(tmp_path, "schema", tools=["read", "bad", "missing", "external"]),
    )
    async with MCPRegistry(cfg, [tmp_path], str(tmp_path)) as reg:
        assert reg.warnings == ["MCP_DISCOVERY_FAILED:slow", "MCP_TOOLS_FILTERED:schema"]
        assert [x["function"]["name"] for x in reg.tools] == [
            "mcp__schema__missing",
            "mcp__schema__read",
        ]
        invalid = await reg.call("mcp__schema__missing", {"value": "hello"})
        assert invalid.error_code == "MCP_PROTOCOL_ERROR"
        assert (await reg.call("mcp__schema__read", {"value": "hello"})).ok
    assert len(spawned) == 2 and all(p.returncode is not None for p in spawned)


async def test_cancelled_turn_closes_all_sessions(tmp_path, spawned):
    file = config(tmp_path, server(tmp_path), server(tmp_path, "two"))
    started = asyncio.Event()

    async def turn():
        async with MCPRegistry(file, [tmp_path], str(tmp_path)) as reg:
            started.set()
            await reg.call(READ, {"value": "wait"})

    task = asyncio.create_task(turn())
    await asyncio.wait_for(started.wait(), timeout=10)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(spawned) == 2 and all(p.returncode is not None for p in spawned)


async def test_concurrent_turns_never_share_same_named_routes(tmp_path, spawned):
    projects = [tmp_path / name for name in ("first", "second")]
    for project in projects:
        project.mkdir()
    cfg = config(
        tmp_path,
        *(server(p, args=["-I", "-B", PEER, p.name, "{project}"]) for p in projects),
    )
    ready = asyncio.Barrier(2)

    async def turn(project):
        async with MCPRegistry(cfg, [tmp_path], str(project)) as reg:
            await asyncio.wait_for(ready.wait(), timeout=10)
            result = await reg.call(READ, {"value": "hello"})
            assert result.ok and result.data["server"] == project.name

    await asyncio.gather(*(turn(p) for p in projects))
    assert len(spawned) == 2 and all(p.returncode is not None for p in spawned)
