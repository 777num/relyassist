"""One-turn, project-bound MCP discovery. Only trusted operator config can start processes."""

from __future__ import annotations

import asyncio
import json
import re
from collections import Counter
from contextlib import AsyncExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self

from jsonschema import Draft202012Validator, SchemaError
from mcp import Client, MCPError
from mcp.client.stdio import StdioServerParameters
from mcp.types import REQUEST_TIMEOUT, Tool
from pydantic import BaseModel, ConfigDict, Field

from relyassist.models import ToolResult

MAX_PAGES = 8
MAX_TOOLS = 16
MAX_RESULT_BYTES = 8192
# Deployment and execution parameters are never routed from the model.
_RESERVED = {
    "path",
    "filepath",
    "workdir",
    "project",
    "projectpath",
    "projectroot",
    "projectdir",
    "directory",
    "root",
    "command",
    "cmd",
    "args",
    "argv",
    "executable",
    "cwd",
    "env",
    "interpreter",
    "python",
    "venv",
    "server",
    "corpus",
}


class _Server(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    name: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,19}$")
    project: str
    command: str
    args: list[str] = Field(max_length=40)
    tools: list[str] = Field(min_length=1, max_length=MAX_TOOLS)
    timeout: float = Field(default=10, ge=0.1, le=30)


@dataclass
class _Binding:
    client: Client
    name: str
    timeout: float
    validator: Draft202012Validator


def _size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8"))


def _safe_contract(node: Any) -> bool:
    """Allow local definitions, never remote resolution or process-control fields."""
    if isinstance(node, list):
        return all(_safe_contract(item) for item in node)
    if not isinstance(node, dict):
        return True
    for key, value in node.items():
        if key in {"$id", "$dynamicRef", "$recursiveRef"}:
            return False
        if key == "$ref" and (not isinstance(value, str) or not value.startswith("#")):
            return False
        if re.sub(r"[^a-z]", "", key.lower()) in _RESERVED or not _safe_contract(value):
            return False
    return True


def _function(server: _Server, tool: Tool) -> dict | None:
    name = f"mcp__{server.name}__{tool.name}"
    hints = tool.annotations
    schema = tool.input_schema
    if (
        not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name)
        or not hints
        or hints.read_only_hint is not True
        or hints.destructive_hint is True
        or schema.get("type") != "object"
        or _size(schema) > 4096
        or not _safe_contract(schema)
    ):
        return None
    # MCP often leaves extra properties open. Unknown model arguments must be rejected
    # before dispatch, even if the remote SDK would silently ignore them.
    parameters = {**schema, "additionalProperties": False}
    try:
        Draft202012Validator.check_schema(parameters)
    except SchemaError:
        return None
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": (tool.description or tool.name)[:768],
            "parameters": parameters,
        },
    }


async def _discover(client: Client, server: _Server) -> dict[str, Tool]:
    found = {}
    cursors = set()
    cursor = None
    for _ in range(MAX_PAGES):
        page = await client.list_tools(cursor=cursor)
        for tool in page.tools:
            if tool.name in server.tools:
                if tool.name in found:
                    raise ValueError("Ambiguous tool name")
                found[tool.name] = tool
        cursor = page.next_cursor
        if cursor is None:
            return found
        if cursor in cursors:
            raise ValueError("Repeated discovery cursor")
        cursors.add(cursor)
    raise ValueError("Tool list exceeded discovery budget")


def _failure(code: str, retryable: bool = False) -> ToolResult:
    return ToolResult(
        ok=False, error_code=code, error="MCP tool unavailable or invalid.", retryable=retryable
    )


class MCPRegistry:
    """Use a fresh async context each turn. Discovery is stable until context exit."""

    def __init__(
        self, config_path: Path | None, allowed_roots: list[Path], project_path: str | None
    ):
        self._config = Path(config_path) if config_path else None
        self._roots = allowed_roots
        self._project = project_path
        self._stack = AsyncExitStack()
        self._bindings: dict[str, _Binding] = {}
        self.tools: list[dict] = []
        self.warnings: list[str] = []

    def _selected_servers(self) -> list[_Server]:
        if not self._config or not self._project:
            return []
        project = Path(self._project).resolve(strict=True)
        if not project.is_dir() or not any(
            project.is_relative_to(r.resolve()) for r in self._roots
        ):
            raise ValueError("Unapproved project")
        if not self._config.is_absolute() or not self._config.is_file():
            raise ValueError("Invalid deployment config")
        with self._config.open("rb") as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            raise ValueError("Oversized config")
        rows = json.loads(raw)["servers"]
        if not isinstance(rows, list) or len(rows) > 32:
            raise ValueError("Invalid server list")
        active = []
        for row in rows:
            try:
                server = _Server.model_validate(row)
                path = Path(server.project)
                # A trailing "_" plus a tool with a leading "_" could otherwise
                # collide with a differently split namespace/tool pair.
                if not path.is_absolute() or "__" in server.name or server.name.endswith("_"):
                    raise ValueError("Invalid project or namespace")
                if path.resolve(strict=True) == project:
                    server.project = str(project)
                    active.append(server)
            except (OSError, RuntimeError, ValueError):
                self.warnings.append("MCP_INVALID_SERVER")
        counts = Counter(s.name for s in active)
        if any(count > 1 for count in counts.values()):
            self.warnings.append("MCP_DUPLICATE_NAMESPACE")
        return [s for s in active if counts[s.name] == 1]

    async def __aenter__(self) -> Self:
        self.tools.clear()
        self.warnings.clear()
        try:
            servers = self._selected_servers()
        except (KeyError, ValueError, TypeError, OSError, RuntimeError):
            self.warnings.append("MCP_CONFIG_UNAVAILABLE")
            return self
        try:
            for index, server in enumerate(servers):
                if index >= 4 or len(self.tools) >= MAX_TOOLS:
                    self.warnings.append("MCP_DISCOVERY_LIMIT")
                    break
                try:
                    await self._connect(server)
                except Exception:
                    # Config paths, adapter errors and server stderr do not belong in model input.
                    self.warnings.append(f"MCP_DISCOVERY_FAILED:{server.name}")
            return self
        except BaseException:
            await self._close()
            raise

    async def _connect(self, server: _Server):
        command = Path(server.command)
        if (
            not command.is_absolute()
            or not command.is_file()
            or server.args.count("{project}") != 1
        ):
            raise ValueError("Require an absolute executable and one project argument")
        params = StdioServerParameters(
            command=str(command),
            args=[server.project if a == "{project}" else a for a in server.args],
            cwd=command.parent,
            # SDK adds a short list of platform defaults. Never copy os.environ or .env.
            env={"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        )
        # The SDK uses AnyIO cancel scopes. Enter and leave each in the same task,
        # in reverse order. Don't use wait_for(client.__aenter__()).
        async with AsyncExitStack() as attempt:
            pending = []
            async with asyncio.timeout(server.timeout):
                client = await attempt.enter_async_context(
                    Client(params, read_timeout_seconds=server.timeout)
                )
                found = await _discover(client, server)
                for key, tool in found.items():
                    function = _function(server, tool)
                    if function and len(pending) + len(self.tools) < MAX_TOOLS:
                        validator = Draft202012Validator(function["function"]["parameters"])
                        pending.append((function, _Binding(client, key, server.timeout, validator)))
            if len(pending) != len(server.tools):
                self.warnings.append(f"MCP_TOOLS_FILTERED:{server.name}")
            if pending:
                self._stack.push_async_callback(attempt.pop_all().aclose)
                for function, binding in pending:
                    self.tools.append(function)
                    self._bindings[function["function"]["name"]] = binding

    async def _close(self):
        self._bindings.clear()
        self.tools.clear()
        await self._stack.aclose()

    async def __aexit__(self, *exc):
        await self._close()

    async def call(self, name: str, arguments: dict) -> ToolResult:
        binding = self._bindings.get(name) if isinstance(name, str) else None
        if binding is None:
            return _failure("MCP_TOOL_NOT_ALLOWED")
        try:
            if (
                not isinstance(arguments, dict)
                or _size(arguments) > 4096
                or not _safe_contract(arguments)
                or not binding.validator.is_valid(arguments)
            ):
                return _failure("INVALID_TOOL_ARGUMENTS")
        except (TypeError, ValueError, RecursionError):
            return _failure("INVALID_TOOL_ARGUMENTS")
        except Exception:
            # E.g. a syntactically valid local $ref with a missing definition.
            return _failure("MCP_PROTOCOL_ERROR")
        try:
            async with asyncio.timeout(binding.timeout):
                result = await binding.client.call_tool(binding.name, arguments)
            if result.is_error:
                return _failure("MCP_TOOL_ERROR")
            data = result.structured_content
            if not isinstance(data, dict):
                return _failure("MCP_PROTOCOL_ERROR")
            if _size(data) > MAX_RESULT_BYTES:
                return _failure("MCP_RESULT_TOO_LARGE")
            return ToolResult(ok=True, data=data)
        except (TypeError, ValueError, RecursionError):
            return _failure("MCP_PROTOCOL_ERROR")
        except Exception as exc:
            if isinstance(exc, TimeoutError) or (
                isinstance(exc, MCPError) and exc.code == REQUEST_TIMEOUT
            ):
                return _failure("MCP_TIMEOUT", retryable=True)
            return _failure("MCP_TRANSPORT_ERROR", retryable=True)
