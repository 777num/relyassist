"""A managed official-SDK MCP subprocess with typed business/transport results."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from mcp import Client, MCPError
from mcp.client.stdio import StdioServerParameters
from mcp.types import REQUEST_TIMEOUT

from relyassist.models import ToolResult


class ProjectMCPClient:
    """Use in one async context; exiting closes pipes and the server subprocess."""

    def __init__(self, allowed_roots: list[Path], timeout: float = 15):
        self.allowed_roots = [Path(p).resolve() for p in allowed_roots]
        self.timeout = timeout
        self._client: Client | None = None

    async def __aenter__(self) -> ProjectMCPClient:
        if self._client is not None:
            raise RuntimeError("MCP client is already connected")
        # Never forward model/API credentials to this file-reading subprocess.
        inherited = {
            key: value
            for key, value in os.environ.items()
            if key.upper()
            in {
                "PATH",
                "SYSTEMROOT",
                "WINDIR",
                "USERPROFILE",
                "TEMP",
                "TMP",
                "PATHEXT",
                "VIRTUAL_ENV",
            }
        }
        inherited.update(
            {
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
                "RELYASSIST_MCP_ROOTS_JSON": json.dumps([str(p) for p in self.allowed_roots]),
            }
        )
        client = Client(
            StdioServerParameters(
                command=sys.executable,
                args=["-m", "relyassist.mcp_server"],
                env=inherited,
            ),
            read_timeout_seconds=self.timeout,
        )
        await client.__aenter__()
        self._client = client
        return self

    async def __aexit__(self, exc_type, exc, traceback) -> None:
        client, self._client = self._client, None
        if client is not None:
            await client.__aexit__(exc_type, exc, traceback)

    async def list_tools(self) -> list[str]:
        if self._client is None:
            raise RuntimeError("MCP client is not connected")
        result = await self._client.list_tools()
        return [tool.name for tool in result.tools]

    async def read_dependencies(self, project_path: str) -> ToolResult:
        if self._client is None:
            return ToolResult(
                ok=False, error_code="MCP_NOT_CONNECTED", error="MCP client is not connected."
            )
        try:
            result = await self._client.call_tool(
                "read_project_dependencies",
                {"project_path": project_path},
                read_timeout_seconds=self.timeout,
            )
            if result.is_error:
                return ToolResult(
                    ok=False,
                    error_code="MCP_TOOL_ERROR",
                    error="The MCP server rejected the tool call.",
                )
            payload = result.structured_content
            if payload is None:
                texts = [item.text for item in result.content if item.type == "text"]
                payload = json.loads("\n".join(texts))
            envelope = ToolResult.model_validate(payload)
            if envelope.ok:
                data = envelope.data or {}
                deps = data.get("dependencies")
                if not isinstance(deps, list) or not all(
                    isinstance(row, dict) and isinstance(row.get("name"), str) for row in deps
                ):
                    raise ValueError("Missing dependency list")
            return envelope
        except (ValueError, TypeError, AttributeError):
            return ToolResult(
                ok=False,
                error_code="MCP_PROTOCOL_ERROR",
                error="MCP returned an invalid result envelope.",
            )
        except Exception as exc:
            # Business failures use the server's typed envelope above. Exceptions
            # mean this client did not obtain a usable response; no project content
            # or provider credentials are echoed in the error message.
            if isinstance(exc, TimeoutError) or (
                isinstance(exc, MCPError) and exc.code == REQUEST_TIMEOUT
            ):
                return ToolResult(
                    ok=False,
                    error_code="MCP_TIMEOUT",
                    error="MCP dependency read timed out.",
                    retryable=True,
                )
            return ToolResult(
                ok=False,
                error_code="MCP_TRANSPORT_ERROR",
                error=f"MCP transport failed ({type(exc).__name__}).",
                retryable=True,
            )
