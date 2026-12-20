"""The selected project's code and default expressions must stay inert."""

import sys
from pathlib import Path

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters

from relyassist.signature_server import (
    METADATA_LIMIT,
    SOURCE_LIMIT,
    create_signature_server,
    inspect_signature,
)


def fake_project(root: Path, layout="Lib") -> tuple[Path, Path]:
    site = root / ".venv" / layout / "site-packages"
    meta = site / "langgraph-1.0.5.dist-info/METADATA"
    meta.parent.mkdir(parents=True)
    meta.write_text("Name: langgraph\nVersion: 1.0.5\n\nprivate text", encoding="utf-8")
    target = site / "langgraph/graph/state.py"
    target.parent.mkdir(parents=True)
    flag = str(root / "flag")
    target.write_text(
        f"open({flag!r}, 'w').close()\n"
        "class StateGraph:\n"
        "    @typing.overload\n"
        "    def __init__(self, old): ...\n"
        "    def __init__(self, state, /, context_schema: 'private' = None, *, "
        "token='private', debug=False, **kwargs):\n"
        "        raise Exception('private')\n",
        encoding="utf-8",
    )
    (root / "uv.lock").write_text(
        '[[package]]\nname="langgraph"\nversion="0.2.0"\n', encoding="utf-8"
    )
    return target, meta


@pytest.mark.asyncio
async def test_stdio_bound_project_safe_static_signature(tmp_path):
    target, _ = fake_project(tmp_path)
    (tmp_path / "requirements.txt").write_text("langgraph==0.2.0\n", encoding="utf-8")
    params = StdioServerParameters(
        command=sys.executable,
        args=["-I", "-B", "-m", "relyassist.signature_server", "--project", str(tmp_path)],
    )
    async with Client(params) as client:
        (tool,) = (await client.list_tools()).tools
        assert tool.name == "inspect_api_signature" and tool.annotations.read_only_hint
        assert set(tool.input_schema["properties"]) == {"package", "symbol"}
        args = {"symbol": "StateGraph.__init__"}
        result = await client.call_tool(tool.name, args)
        assert not result.is_error
        data = result.structured_content
        assert data["status"] == "evidence" and data["reason"] == "ast_signature"
        assert data["signature"] == (
            "StateGraph.__init__(self, state, /, context_schema=None, *, "
            "token=..., debug=False, **kwargs)"
        )
        assert data["parameters"] == ["self", "state", "context_schema", "token", "debug", "kwargs"]
        assert data["line"] == 5 and data["source"] == "langgraph/graph/state.py"
        assert data["runtime_verified"] is False
        assert data["installed_version"] == "1.0.5"
        assert data["declared_pin"] == data["locked_version"] == "0.2.0"
        assert any("differs from the lock" in w for w in data["warnings"])
        assert not (tmp_path / "flag").exists()
        assert "private" not in str(result.content) and tmp_path.name not in str(data)
        override = await client.call_tool(tool.name, {**args, "project": str(tmp_path.parent)})
        assert override.is_error or override.structured_content == data
        for bad in [{"symbol": "../unknown"}, {**args, "package": "other"}]:
            assert (await client.call_tool(tool.name, bad)).is_error
        # A long-lived MCP session must observe the next project state.
        target.write_text(
            "class StateGraph:\n    def __init__(self, new): pass\n", encoding="utf-8"
        )
        (tmp_path / "uv.lock").unlink()
        second = (await client.call_tool(tool.name, args)).structured_content
        assert second["parameters"] == ["self", "new"]
        assert second["locked_version"] is None and second["declared_pin"] == "0.2.0"


def test_posix_layout_declared_fields_and_older_pregel_path(tmp_path):
    target, _ = fake_project(tmp_path, "lib/python3.12")
    package = target.parents[1]
    (package / "types.py").write_text(
        "class Command:\n    resume: str\n    goto: str\n    private: str\n"
        "@overload\ndef interrupt(flag: bool): ...\ndef interrupt(value): pass\n",
        encoding="utf-8",
    )
    (package / "pregel").mkdir()
    (package / "pregel/__init__.py").write_text(
        "class Pregel:\n    async def ainvoke(self, value, *args): pass\n", encoding="utf-8"
    )
    result = inspect_signature(tmp_path, "Command")
    assert result.reason == "declared_fields" and result.signature is None
    assert result.parameters == ["resume", "goto"]
    assert inspect_signature(tmp_path, "interrupt").signature == "interrupt(value)"
    assert inspect_signature(tmp_path, "Pregel.ainvoke").parameters == ["self", "value", "args"]
    assert inspect_signature(tmp_path, "StateGraph.compile").reason == "symbol_not_found"


def test_missing_or_ambiguous_installation(tmp_path):
    with pytest.raises(ValueError, match="absolute"):
        create_signature_server(Path("."))
    assert inspect_signature(tmp_path, "StateGraph").reason == "environment_missing"
    _, meta = fake_project(tmp_path)
    (meta.parents[1] / "langgraph-0.6.6.dist-info").mkdir()
    assert inspect_signature(tmp_path, "StateGraph").reason == "ambiguous_distribution"


@pytest.mark.parametrize(
    ("kind", "content"),
    [
        ("source", b"def private("),
        ("source", b"a" * (SOURCE_LIMIT + 1)),
        ("metadata", b"Name: langgraph\nVersion: 1.2.24\n\nprivate"),
        ("metadata", b"Name: other\nVersion: 1.0.5\n"),
        ("metadata", b"a" * (METADATA_LIMIT + 1)),
    ],
)
def test_invalid_source_or_metadata_never_echoed(tmp_path, kind, content):
    target, meta = fake_project(tmp_path)
    (target if kind == "source" else meta).write_bytes(content)
    result = inspect_signature(tmp_path, "StateGraph")
    assert result.status == "error" and result.signature is None
    assert "private" not in result.model_dump_json()


def test_redirected_source_rejected(tmp_path, monkeypatch):
    # The account running tests may not have permission to create Windows links.
    target, _ = fake_project(tmp_path)
    original = Path.resolve

    def redirect(p, *args, **kwargs):
        return tmp_path / "elsewhere.py" if p == target else original(p, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", redirect)
    assert inspect_signature(tmp_path, "StateGraph").reason == "path_denied"
