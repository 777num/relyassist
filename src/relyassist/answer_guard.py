"""Check the generated examples against the selected project's read-only MCP tool."""

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from relyassist.code_check import incompatible_keywords, inspect_answer


def signature_tool(tools: list[dict], env: dict) -> str | None:
    """Never choose between competing servers or infer project access from the answer."""
    if env.get("package") != "langgraph" or not env.get("project_path") or not env.get("version"):
        return None
    names = []
    for entry in tools:
        function = entry["function"]
        parts = function["name"].split("__", 2)
        if (
            len(parts) == 3
            and parts[0] == "mcp"
            and parts[2] == "inspect_api_signature"
            and function["parameters"].get("required") == ["symbol"]
        ):
            names.append(function["name"])
    return names[0] if len(names) == 1 else None


@dataclass
class Verdict:
    checked: set[str] = field(default_factory=set)
    unknown: set[str] = field(default_factory=set)
    conflicts: list[dict] = field(default_factory=list)
    incomplete: bool = False

    def feedback(self) -> str:
        # No draft, third-party descriptions, absolute paths, or arbitrary tool output.
        return (
            "上次草稿的关键字参数与当前项目的静态签名冲突。请重新给出完整答案，"
            "仅展示目标版本可用的写法，保留显式 import 和所涉接口调用。"
            "同步检查构造、调用和取值，标注本轮有效引用。下列 JSON 仅为诊断数据：\n"
            + json.dumps(self.conflicts[:6], ensure_ascii=False)
        )


async def evaluate_draft(text: str, lookup: Callable[[str], Awaitable[str | None]]) -> Verdict:
    scan = inspect_answer(text)
    verdict = Verdict(incomplete=bool(scan.skipped))
    for call in scan.calls:
        signature = await lookup(call.symbol)
        if not signature:
            verdict.unknown.add(call.symbol)
            continue
        bad = incompatible_keywords(call, signature)
        if bad is None:
            verdict.incomplete = True
        elif bad:
            verdict.conflicts.append(
                {
                    "line": call.line,
                    "symbol": call.symbol,
                    "unsupported": list(bad),
                    "signature": signature,
                }
            )
        else:
            verdict.checked.add(call.symbol)
    return verdict
