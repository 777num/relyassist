"""The offline router only fills one enum argument. Other MCP tools need a model decision."""

import json
import re
from hashlib import sha256

from packaging.version import InvalidVersion, Version

from relyassist.models import Citation, ToolResult


def symbol_call(query: str, tools: list[dict], package: str) -> dict | None:
    """Resolve explicit symbol questions against discovered schemas, never invent a target."""
    if not re.search(r"参数|签名|构造|入参|keyword argument|signature|parameters?", query, re.I):
        return None
    candidates = []
    for entry in tools:
        function = entry["function"]
        schema = function["parameters"]
        props = schema.get("properties", {})
        if set(schema.get("required", [])) != {"symbol"}:
            continue
        if props.get("package", {}).get("const", package) != package:
            continue
        options = props.get("symbol", {}).get("enum", [])
        matches = [
            s
            for s in options
            if isinstance(s, str)
            and re.search(r"(?<![a-zA-Z_0-9.])" + re.escape(s) + r"(?![a-zA-Z_0-9.])", query)
        ]
        if len(matches) == 1:
            candidates.append((function["name"], matches[0]))
    if len(candidates) != 1:
        return None
    name, symbol = candidates[0]
    return {
        "id": "offline-symbol",
        "type": "function",
        "function": {"name": name, "arguments": json.dumps({"symbol": symbol})},
    }


def check_result(result: ToolResult, env: dict) -> ToolResult:
    """Treat mismatched local observations as warnings, never evidence for another target."""
    data = result.data or {}
    if not result.ok or data.get("status") != "evidence":
        return result
    target = env.get("version")
    observed = data.get("installed_version") or data.get("version")
    compatible = data.get("package", env["package"]) == env["package"]
    if target and observed is not None:
        try:
            compatible = compatible and Version(str(observed)) == Version(str(target))
        except InvalidVersion:
            compatible = False
    if not compatible:
        return ToolResult(
            ok=False,
            error_code="MCP_TARGET_MISMATCH",
            error="工具返回的包或版本与本轮目标不一致。请核对虚拟环境和锁文件。",
        )
    return result


def source_citation(name: str, result: ToolResult, number: int) -> Citation | None:
    """Only promote bounded, location-bearing local signatures. Never fabricate a web URL."""
    data = result.data or {}
    if not result.ok or data.get("status") != "evidence":
        return None
    fields = ("source", "symbol", "signature", "installed_version", "package")
    if any(not isinstance(data.get(k), str) or not data[k] for k in fields):
        return None
    if not isinstance(data.get("line"), int) or data["line"] < 1:
        return None
    if not re.fullmatch(r"[\w/]+\.py", data["source"]) or data["source"].startswith("/"):
        return None
    ref = f"{data['source']}:{data['line']}"
    version = data["installed_version"]
    excerpt = (
        f"{data['signature']}\n.venv · {data['package']} {version} · {ref}\n"
        "仅静态读取安装包源码，未执行项目，无法据此确认运行时行为。"
    )
    digest = sha256((name + excerpt).encode()).hexdigest()[:16]
    return Citation(
        id=f"S{number}",
        chunk_id=f"mcp:{digest}",
        title=f"本地签名 · {data['symbol']}",
        source_url="",
        excerpt=excerpt[:1600],
        package=data["package"],
        version_scope=f"=={version}",
        snapshot_id=name,
    )
