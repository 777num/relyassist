"""Read-only dependency metadata over the official MCP SDK's stdio transport."""

from __future__ import annotations

import json
import os
from pathlib import Path

from mcp.server import MCPServer
from mcp.types import ToolAnnotations

from relyassist.environment import read_project_dependencies
from relyassist.models import ToolResult


def allowed_roots_from_env() -> list[Path]:
    encoded = os.environ.get("RELYASSIST_MCP_ROOTS_JSON")
    if encoded:
        try:
            entries = json.loads(encoded)
            if not isinstance(entries, list) or not all(isinstance(p, str) for p in entries):
                return []
            return [Path(p).resolve() for p in entries]
        except (ValueError, OSError):
            return []
    return [
        Path(p).resolve()
        for p in os.environ.get("RELYASSIST_PROJECT_ROOTS", "").split(";")
        if p.strip()
    ]


def create_server(allowed_roots: list[Path] | None = None) -> MCPServer:
    roots = allowed_roots_from_env() if allowed_roots is None else allowed_roots
    server = MCPServer(
        "RelyAssist Project Evidence",
        instructions="Read dependency manifests only for a user-selected project inside configured roots.",
        log_level="WARNING",
    )

    @server.tool(
        name="read_project_dependencies",
        structured_output=True,
        annotations=ToolAnnotations(
            read_only_hint=True, destructive_hint=False, open_world_hint=False
        ),
    )
    def dependencies(project_path: str) -> ToolResult:
        """Read Python dependency declarations and lock resolutions; never execute code."""
        return read_project_dependencies(project_path, roots)

    return server


def main() -> None:
    # Do not print to stdout: it is reserved for MCP JSON-RPC messages.
    create_server().run(transport="stdio")


if __name__ == "__main__":
    main()
