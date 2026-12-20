"""Internal manifest reader or a single-project evidence tool for other hosts."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from mcp.server import MCPServer
from mcp.types import ToolAnnotations

from relyassist.environment import read_project_dependencies
from relyassist.models import ToolResult


def allowed_roots_from_env() -> list[Path]:
    encoded = os.environ.get("RELYASSIST_MCP_ROOTS_JSON")
    if encoded is not None:
        try:
            entries = json.loads(encoded)
            if not isinstance(entries, list) or not all(
                isinstance(p, str) and p.strip() and Path(p).is_absolute() for p in entries
            ):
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
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--project", type=Path, help="Bind the external docs tool to one absolute project directory."
    )
    parser.add_argument("--corpus", type=Path, help="Trusted RelyAssist corpus for --project.")
    args = parser.parse_args()
    if args.project is None:
        if args.corpus is not None:
            parser.error("--corpus requires --project")
        server = create_server()
    else:
        from relyassist.project_docs import create_docs_server

        try:
            server = create_docs_server(args.project, args.corpus)
        except (OSError, ValueError, RuntimeError) as exc:
            parser.error(str(exc))
    # Do not print to stdout: it is reserved for MCP JSON-RPC messages.
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
