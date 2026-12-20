"""Tiny two-page stdio peer with controlled edge cases for test_mcp_registry."""

import json
import os
import sys
import time


def definition(name, field="value", readonly=True):
    return {
        "name": name,
        "annotations": {"readOnlyHint": readonly},
        "inputSchema": {
            "type": "object",
            "properties": {field: {"type": "string", "minLength": 1}},
            "required": [field],
        },
    }


def handle(method, params):
    if method == "initialize":
        return {
            "protocolVersion": "2025-11-25",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "test", "version": "1"},
        }
    if method == "tools/list":
        if params.get("cursor") == "second":
            if sys.argv[1] == "repeat":
                return {"tools": [], "nextCursor": "second"}
            if sys.argv[1] == "slow":
                time.sleep(1.0)
            if sys.argv[1] == "schema":
                bad = definition("bad")
                bad["inputSchema"]["properties"]["value"] = {"type": "no-such-type"}
                external = definition("external")
                external["inputSchema"]["properties"]["value"] = {"$ref": "https://invalid/"}
                missing = definition("missing")
                missing["inputSchema"]["properties"]["value"] = {"$ref": "#/$defs/oops"}
                return {"tools": [bad, external, missing, definition("read")]}
            return {"tools": [definition("read")]}
        return {
            "tools": [
                definition("write", readonly=False),
                definition("redirect", "project_path"),
                definition("other"),
            ],
            "nextCursor": "second",
        }
    if method == "tools/call":
        value = params["arguments"]["value"]
        if value == "wait":
            time.sleep(1.0)
        if value == "exit":
            sys.exit(0)
        if value == "business":
            return {"isError": True, "content": [{"type": "text", "text": "hidden detail"}]}
        if value == "unstructured":
            return {"content": []}
        return {
            "content": [],
            "structuredContent": {
                "server": sys.argv[1],
                "tool": params["name"],
                "secret_inherited": "RELYASSIST_API_KEY" in os.environ,
                "inside_project": os.path.samefile(os.getcwd(), sys.argv[2]),
                "value": "x" * 9000 if value == "big" else value,
            },
        }
    raise NotImplementedError


for line in sys.stdin:
    req = json.loads(line)
    if "id" not in req:
        continue
    reply = {"jsonrpc": "2.0", "id": req["id"]}
    try:
        reply["result"] = handle(req["method"], req.get("params", {}))
    except NotImplementedError:
        reply["error"] = {"code": -32601, "message": "Method not found"}
    print(json.dumps(reply), flush=True)
