"""Offline interoperability check. Run outside the project venv per docs/mcp-choice.md."""

import asyncio
import json
import os
import subprocess
import sys
from contextlib import asynccontextmanager, chdir, contextmanager
from importlib.metadata import requires, version
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
SIGNATURE = "inspect_api_signature"
VALID = {"symbol": "StateGraph.__init__"}
EXTRA = {**VALID, "project_path": "ignored-alternate-project"}
PACKAGES = ("langgraph", "langgraph-prebuilt", "langchain-core", "mcp")


def spec(name, *, peer=False, registry=False):
    project = "{project}" if registry else str(ROOT)
    if peer:
        args = [str(ROOT / "tests/registry_stdio_peer.py"), name, project]
    else:
        args = ["-m", "relyassist.signature_server", "--project", project]
    common = dict(command=str(PYTHON), args=["-I", "-B", *args])
    if registry:
        return dict(common, project=str(ROOT), name=name, tools=["read" if peer else SIGNATURE])
    return dict(common, transport="stdio", cwd=str(PYTHON.parent))


@contextmanager
def launches():
    # Test instrumentation counts real child launches. No requests are substituted.
    import mcp.client.stdio as stdio

    original = stdio._create_platform_compatible_process
    children = []

    async def observed(*args, **kwargs):
        proc = await original(*args, **kwargs)
        children.append(proc)
        return proc

    with patch.object(stdio, "_create_platform_compatible_process", observed):
        yield children
    if not children or any(proc.returncode is None for proc in children):
        raise RuntimeError("Unexpected stdio process lifecycle")


async def registry_case():
    from relyassist.mcp_registry import MCPRegistry

    with TemporaryDirectory() as temp:
        config = Path(temp) / "servers.json"

        def registry(*rows):
            config.write_text(json.dumps({"servers": rows}), encoding="utf-8")
            return MCPRegistry(config, [ROOT], str(ROOT))

        name = "mcp__local__" + SIGNATURE
        with launches() as children:
            async with registry(spec("local", registry=True)) as tools:
                data = [(await tools.call(name, VALID)).data for _ in range(2)]
                if data[0] != data[1] or data[0]["status"] != "evidence":
                    raise RuntimeError("Inconsistent direct signature result")
        async with registry(spec("local", registry=True)) as tools:
            bad = await tools.call(name, EXTRA)
        async with registry(*(spec(n, peer=True, registry=True) for n in ["a", "b"])) as tools:
            names = [fn["function"]["name"] for fn in tools.tools]
        return {
            "versions": {k: version(k) for k in PACKAGES},
            "discovery_plus_two_calls": len(children),
            "extra_field": bad.error_code,
            "visible_fixture_tools": names,
            "result": data[0],
        }


def graph_for(tools):
    from langgraph.graph import END, START, MessagesState, StateGraph
    from langgraph.prebuilt import ToolNode

    graph = StateGraph(MessagesState)
    node = ToolNode(tools)
    graph.add_node("tools", node)
    graph.add_edge(START, "tools")
    graph.add_edge("tools", END)
    return graph.compile(), sorted(node.tools_by_name)


async def invoke(graph, call_id, args):
    from langchain_core.messages import AIMessage

    call = {"id": call_id, "name": SIGNATURE, "args": args, "type": "tool_call"}
    reply = await graph.ainvoke({"messages": [AIMessage("", tool_calls=[call])]})
    result = reply["messages"][-1]
    if result.tool_call_id != call_id:
        raise RuntimeError("Tool call correlation failed")
    return result.status, (result.artifact or {}).get("structured_content")


async def adapter_case():
    from langchain_mcp_adapters.client import MultiServerMCPClient
    from langchain_mcp_adapters.tools import load_mcp_tools

    client = MultiServerMCPClient({"local": spec("local")})
    results = []
    with launches() as default:
        graph, _ = graph_for(await client.get_tools())
        for j in range(2):
            results.append(await invoke(graph, f"default-{j}", VALID))
    with launches() as kept:
        async with client.session("local") as session:
            shared, _ = graph_for(await load_mcp_tools(session))
            for j in range(2):
                results.append(await invoke(shared, f"shared-{j}", VALID))
    status, evidence = results[0]
    if status != "success" or not evidence or any(r != results[0] for r in results[1:]):
        raise RuntimeError("Expected consistent signature responses across sessions")
    extra_status, extra_data = await invoke(graph, "extra", EXTRA)
    fixtures = {n: spec(n, peer=True) for n in ("a", "b")}
    names = {}
    for prefix in (False, True):
        fixture_client = MultiServerMCPClient(fixtures, tool_name_prefix=prefix)
        listing = await fixture_client.get_tools()
        _, routes = graph_for(listing)
        names["prefix" if prefix else "default"] = {
            "all": sorted(t.name for t in listing),
            "node_routes": routes,
            "keep_read_only_named_read": sorted(
                t.name
                for t in listing
                if (t.metadata or {}).get("readOnlyHint") and t.name in {"read", "a_read", "b_read"}
            ),
        }
    return {
        "versions": {k: version(k) for k in (*PACKAGES, "langchain-mcp-adapters")},
        "requires": requires("langchain-mcp-adapters"),
        "get_tools_discovery_plus_two_calls": len(default),
        "session_discovery_plus_two_calls": len(kept),
        "extra_field": {"tool_status": extra_status, "same_signature": extra_data == evidence},
        "fixture": names,
        "result": evidence,
    }


@asynccontextmanager
async def modern_client():
    from langchain.mcp import MCPAdapter

    adapter = MCPAdapter({"mcpServers": {"local": spec("local")}})
    try:
        async with adapter:
            yield adapter
    finally:
        await adapter.client.close()


async def current_case():
    with launches() as kept:
        async with modern_client() as client:
            graph, routes = graph_for(await client.list_tools())
            first = await invoke(graph, "current-1", VALID)
            second = await invoke(graph, "current-2", VALID)
    if first != second or first[0] != "success":
        raise RuntimeError("Current adapter invocation failed")
    async with modern_client() as client:
        graph, _ = graph_for(await client.list_tools())
        status, data = await invoke(graph, "current-extra", EXTRA)
    return {
        "versions": {k: version(k) for k in (*PACKAGES, "langchain", "fastmcp")},
        "session_discovery_plus_two_calls": len(kept),
        "routes": routes,
        "extra_field": {"tool_status": status, "same_signature": data == first[1]},
        "result": first[1],
    }


def main():
    # No .env, external tracing, LLM, network tools or corpus downloads.
    if sys.argv[1:] == ["--registry"]:
        print(json.dumps(asyncio.run(registry_case())))
        return
    if sys.argv[1:] not in ([], ["--current"]):
        raise SystemExit("See docs/mcp-choice.md for the isolated invocation")
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "PATH",
            "SYSTEMROOT",
            "WINDIR",
            "TEMP",
            "TMP",
            "TMPDIR",
            "PATHEXT",
            "USERPROFILE",
            "HOME",
        }
    }
    local = subprocess.run(
        [str(PYTHON), "-I", "-B", str(Path(__file__).resolve()), "--registry"],
        stdout=subprocess.PIPE,
        text=True,
        check=True,
        env=env,
        timeout=90,
    )
    registry = json.loads(local.stdout)
    with TemporaryDirectory() as temp, chdir(temp):
        os.environ.update(
            FASTMCP_HOME=temp, FASTMCP_CHECK_FOR_UPDATES="off", FASTMCP_ENABLE_TELEMETRY="false"
        )
        adapter = asyncio.run(current_case() if sys.argv[1:] else adapter_case())
    if adapter["result"] != registry["result"]:
        raise RuntimeError("Different successful results")
    output = {
        "scope": "Scripted tool calls only. No model. Child process counts, not timings.",
        "same_signature_result": True,
        "signature": adapter.pop("result"),
        "adapter": adapter,
        "registry": registry,
    }
    registry.pop("result")
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    for key in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING"):
        os.environ[key] = "false"
    main()
