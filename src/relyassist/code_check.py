"""Conservative keyword-only evidence from fenced examples. Never run the code."""

import ast
import re
from collections import Counter
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Call:
    symbol: str
    line: int
    keywords: tuple[str, ...]


@dataclass
class Scan:
    calls: list[Call] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    has_code: bool = False


_TARGETS = {
    "langgraph.graph.StateGraph": "StateGraph.__init__",
    "langgraph.graph.state.StateGraph": "StateGraph.__init__",
    "langgraph.types.Send": "Send.__init__",
    "langgraph.types.interrupt": "interrupt",
}
_FENCE = re.compile(r"^ {0,3}(\x60{3,}|~{3,})([^\n]*)$")


def _name(node: ast.expr) -> str:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else ""


def _bindings(tree: ast.Module) -> dict[str, tuple[str, int]]:
    # Only unconditional, top-level imports are trusted. A binding anywhere else
    # (even in a sibling scope) makes the name ambiguous for the whole block.
    counts = Counter()
    imports = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if alias.name == "*":
                    return {}
                key = alias.asname or alias.name.split(".")[0]
                counts[key] += 1
                if node not in tree.body:
                    continue
                if isinstance(node, ast.ImportFrom):
                    if node.level:
                        continue
                    path = f"{node.module}.{alias.name}"
                else:
                    path = alias.name if alias.asname else key
                if path == "langgraph" or path.startswith("langgraph."):
                    imports[key] = path, node.lineno
        elif isinstance(node, (ast.Name, ast.Attribute)) and isinstance(
            node.ctx, (ast.Store, ast.Del)
        ):
            counts[_name(node).partition(".")[0]] += 1
        elif isinstance(node, ast.arg):
            counts[node.arg] += 1
        elif isinstance(
            node,
            (
                ast.FunctionDef,
                ast.AsyncFunctionDef,
                ast.ClassDef,
                ast.ExceptHandler,
                ast.MatchAs,
                ast.MatchStar,
            ),
        ):
            counts[node.name] += 1
        elif isinstance(node, ast.MatchMapping):
            counts[node.rest] += 1
        elif isinstance(node, ast.Call) and _name(node.func) in ("exec", "setattr", "delattr"):
            return {}
    return {k: v for k, v in imports.items() if counts[k] == 1}


def _scan_block(scan: Scan, source: str, offset: int) -> None:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        scan.skipped.append("parse_error")
        return
    imports = _bindings(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.keywords:
            continue
        key, dot, attr = _name(node.func).partition(".")
        module, lineno = imports.get(key, ("", 0))
        symbol = _TARGETS.get(module + dot + attr)
        if symbol is None or lineno >= node.lineno:
            scan.skipped.append("unresolved")
            continue
        keys = tuple(k.arg for k in node.keywords if k.arg is not None)
        if (
            len(keys) != len(node.keywords)
            or len(keys) != len(set(keys))
            or any(isinstance(a, ast.Starred) for a in node.args)
        ):
            scan.skipped.append("dynamic_arguments")
            continue
        scan.calls.append(Call(symbol, offset + node.lineno, keys))


def inspect_answer(answer: str) -> Scan:
    """Use answer-relative line numbers. No imports carry over between examples."""
    scan = Scan()
    if len(answer) > 128_000:
        return Scan(skipped=["size_limit"])
    lines = answer.splitlines()
    i = 0
    while i < len(lines):
        match = _FENCE.fullmatch(lines[i])
        i += 1
        if not match:
            continue
        marker, info = match.groups()
        python = (info.strip().lower().split() or [""])[0] in {"py", "python", "python3", ""}
        start = i
        while i < len(lines):
            close = lines[i].strip()
            if len(close) >= len(marker) and not close.strip(marker[0]):
                break
            i += 1
        if python:
            scan.has_code = True
            if i == len(lines):
                scan.skipped.append("unclosed_fence")
            else:
                _scan_block(scan, "\n".join(lines[start:i]), start)
        i += 1
    scan.calls.sort(key=lambda call: call.line)
    return scan


def incompatible_keywords(call: Call, signature: str) -> tuple[str, ...] | None:
    """Compare names only. Never infer a rejection through a catch-all keyword."""
    if (
        not isinstance(signature, str)
        or len(signature) > 8192
        or not signature.startswith(call.symbol + "(")
        or not signature.endswith(")")
        or "\n" in signature
        or "\r" in signature
    ):
        return None
    try:
        tree = ast.parse("def probe" + signature[len(call.symbol) :] + ": pass")
    except (SyntaxError, ValueError, RecursionError):
        return None
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef):
        return None
    fn = tree.body[0]
    if fn.returns or len(fn.body) != 1 or not isinstance(fn.body[0], ast.Pass):
        return None
    args = fn.args
    # The service emits unannotated argument lists with redacted defaults.
    if any(
        not isinstance(v, ast.Constant) or type(v.value) not in (bool, type(None), type(Ellipsis))
        for v in [*args.defaults, *args.kw_defaults]
        if v is not None
    ):
        return None
    params = [*args.posonlyargs, *args.args, *args.kwonlyargs]
    params.extend(a for a in (args.vararg, args.kwarg) if a is not None)
    if any(a.annotation for a in params) or len({a.arg for a in params}) != len(params):
        return None
    allowed = {a.arg for a in (*args.args, *args.kwonlyargs)}
    if call.symbol.endswith(".__init__"):
        positional = args.posonlyargs + args.args
        if not positional or positional[0].arg != "self":
            return None
        allowed.discard("self")
    unknown = tuple(name for name in call.keywords if name not in allowed)
    return None if unknown and args.kwarg else unknown
