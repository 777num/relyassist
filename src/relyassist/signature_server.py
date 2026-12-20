"""Read a single project's LangGraph source signatures without importing project code."""

from __future__ import annotations

import argparse
import ast
import re
from email.parser import BytesHeaderParser
from pathlib import Path
from typing import Literal, get_args

from mcp.server import MCPServer
from mcp.types import ToolAnnotations
from packaging.version import Version
from pydantic import BaseModel, Field

from relyassist.environment import read_project_dependencies

Symbol = Literal[
    "StateGraph",
    "StateGraph.__init__",
    "StateGraph.add_node",
    "StateGraph.add_edge",
    "StateGraph.compile",
    "Pregel.invoke",
    "Pregel.ainvoke",
    "Pregel.stream",
    "Pregel.astream",
    "interrupt",
    "Send.__init__",
    "Command",
]
MODULES = {
    "StateGraph": ("graph/state.py",),
    "Pregel": ("pregel/main.py", "pregel/__init__.py"),
    "interrupt": ("types.py",),
    "Send": ("types.py",),
    "Command": ("types.py",),
}
SOURCE_LIMIT = 512 * 1024
METADATA_LIMIT = 128 * 1024


class SignatureEvidence(BaseModel):
    status: Literal["evidence", "clarification", "error"]
    reason: str
    message: str
    package: Literal["langgraph"] = "langgraph"
    symbol: Symbol
    signature: str | None = None
    parameters: list[str] = Field(default_factory=list)
    source: str | None = None
    line: int | None = None
    installed_version: str | None = None
    locked_version: str | None = None
    declared_pin: str | None = None
    warnings: list[str] = Field(default_factory=list)
    runtime_verified: Literal[False] = False


class InspectionFailure(Exception):
    def __init__(self, reason: str, message: str, *, clarify: bool = False):
        self.reason = reason
        self.message = message
        self.clarify = clarify


def _checked(path: Path) -> Path:
    # Every path below the canonical project root comes from fixed components
    # or a directory name selected by the reader. Reject redirected paths.
    if path.resolve(strict=True) != path:
        raise InspectionFailure("path_denied", "Refusing a redirected environment or source.")
    return path


def _read(path: Path, limit: int) -> bytes:
    path = _checked(path)
    if not path.is_file() or path.stat().st_size > limit:
        raise InspectionFailure("invalid_file", "Expected a bounded regular file.")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise InspectionFailure("invalid_file", "File exceeds the inspection size limit.")
    return raw


def _distribution(root: Path) -> tuple[Path, str]:
    env = _checked(root / ".venv")
    sites = [env / "Lib/site-packages"]
    lib = env / "lib"
    if lib.is_dir():
        sites.extend(
            p / "site-packages"
            for p in _checked(lib).iterdir()
            if re.fullmatch(r"python3\.\d{1,2}t?", p.name)
        )
    candidates = [
        item
        for site in sites
        if site.is_dir()
        for item in _checked(site).iterdir()
        if re.fullmatch(r"langgraph-[a-zA-Z0-9.+_!-]{1,100}\.dist-info", item.name)
    ]
    if len(candidates) != 1:
        raise InspectionFailure(
            "ambiguous_distribution" if candidates else "distribution_not_found",
            "Select a .venv with a single installed LangGraph distribution.",
            clarify=True,
        )
    dist = candidates[0]
    headers = BytesHeaderParser().parsebytes(_read(dist / "METADATA", METADATA_LIMIT))
    names = [str(h) for h in headers.get_all("Name", [])]
    versions = [str(h) for h in headers.get_all("Version", [])]
    dirname_version = dist.name.removeprefix("langgraph-").removesuffix(".dist-info")
    if (
        len(names) != 1
        or names[0].lower() != "langgraph"
        or len(versions) != 1
        or len(versions[0]) > 100
        or Version(versions[0]) != Version(dirname_version)
    ):
        raise InspectionFailure("invalid_metadata", "Inconsistent LangGraph metadata.")
    return dist.parent, str(Version(versions[0]))


def _manifest(root: Path, installed: str) -> dict:
    result = read_project_dependencies(str(root), [root])
    deps = (result.data or {}).get("dependencies", []) if result.ok else []
    row = next((r for r in deps if r["name"] == "langgraph"), {})
    lock, pin = row.get("resolved"), row.get("declared_pin")
    warnings = []
    if not row:
        warnings.append("No readable project manifest evidence for LangGraph.")
    elif row.get("conflict"):
        warnings.append("The lock and dependency declaration conflict.")
    elif len(row.get("resolved_versions", [])) > 1:
        warnings.append("Multiple lock resolutions. Confirm the applicable target.")
    for label, value in [("lock", lock), ("declaration pin", pin)]:
        if value and Version(value) != Version(installed):
            warnings.append(f"Installed distribution differs from the {label}.")
    return {"locked_version": lock, "declared_pin": pin, "warnings": warnings}


def _safe_name(name: str) -> str:
    if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]{0,63}", name):
        raise InspectionFailure("invalid_parameter", "Unsupported parameter name.")
    return name


def _default(expr: ast.expr) -> ast.Constant:
    if isinstance(expr, ast.Constant) and type(expr.value) in (type(None), bool):
        return expr
    return ast.Constant(value=Ellipsis)


def _parameters(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[str, list[str]]:
    # Preserve positional/keyword separators. Never send arbitrary expressions,
    # literal strings, docstrings, annotations or body text to the caller.
    args = fn.args
    ordered = [*args.posonlyargs, *args.args, args.vararg, *args.kwonlyargs, args.kwarg]
    if len(ordered) > 66:
        raise InspectionFailure("invalid_parameter", "Too many parameters.")
    names = []
    for arg in ordered:
        if arg is not None:
            names.append(_safe_name(arg.arg))
            arg.annotation = None
    args.defaults = [_default(value) for value in args.defaults]
    args.kw_defaults = [_default(value) if value else None for value in args.kw_defaults]
    return ast.unparse(args), names


def _definition(tree: ast.Module, symbol: str) -> dict | None:
    owner, _, name = symbol.partition(".")
    scope = tree.body
    if owner != "interrupt":
        classes = [n for n in scope if isinstance(n, ast.ClassDef) and n.name == owner]
        if len(classes) != 1:
            return None
        cls = classes[0]
        scope = cls.body
        if owner == "Command":
            # The constructor is generated by a decorator. Report only known fields.
            fields = [
                n.target.id
                for n in scope
                if isinstance(n, ast.AnnAssign)
                and isinstance(n.target, ast.Name)
                and n.target.id in {"graph", "update", "resume", "goto"}
            ]
            if not fields:
                return None
            return dict(
                reason="declared_fields",
                line=cls.lineno,
                parameters=fields,
                message="Declared Command fields only. Generated constructor not inspected.",
            )
        name = name or "__init__"
    else:
        name = owner
    # Ignore overload stubs, which often omit optional arguments.
    implementations = [
        fn
        for fn in scope
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
        and fn.name == name
        and not any(
            (isinstance(d, ast.Name) and d.id == "overload")
            or (isinstance(d, ast.Attribute) and d.attr == "overload")
            for d in fn.decorator_list
        )
    ]
    if len(implementations) != 1:
        return None
    fn = implementations[0]
    rendered, names = _parameters(fn)
    target = "StateGraph.__init__" if symbol == "StateGraph" else symbol
    return dict(
        reason="ast_signature",
        signature=f"{target}({rendered})",
        parameters=names,
        line=fn.lineno,
        message="Static definition only. Annotations omitted, most defaults redacted. "
        "Decorators, runtime behavior and actual interpreter are unverified.",
    )


def inspect_signature(root: Path, symbol: Symbol) -> SignatureEvidence:
    if symbol not in get_args(Symbol):
        raise ValueError("Unsupported symbol")
    details = {"symbol": symbol}
    try:
        site, installed = _distribution(_checked(root))
        details.update(installed_version=installed, **_manifest(root, installed))
        for relative in MODULES[symbol.partition(".")[0]]:
            source = "langgraph/" + relative
            path = site / source
            if not path.is_file():
                continue
            tree = ast.parse(_read(path, SOURCE_LIMIT).decode("utf-8-sig"))
            definition = _definition(tree, symbol)
            if definition:
                return SignatureEvidence(status="evidence", source=source, **details, **definition)
        raise InspectionFailure(
            "symbol_not_found", "No unique supported source definition found.", clarify=True
        )
    except InspectionFailure as exc:
        return SignatureEvidence(
            status="clarification" if exc.clarify else "error",
            reason=exc.reason,
            message=exc.message,
            **details,
        )
    except FileNotFoundError:
        return SignatureEvidence(
            status="clarification",
            reason="environment_missing",
            message="The selected project needs a readable .venv and distribution metadata.",
            **details,
        )
    except (OSError, ValueError, SyntaxError, RuntimeError):
        return SignatureEvidence(
            status="error",
            reason="inspection_failed",
            message="Cannot safely read local Python source or package metadata.",
            **details,
        )


def create_signature_server(project: Path) -> MCPServer:
    if not project.is_absolute() or not project.is_dir():
        raise ValueError("--project must be an existing absolute project directory")
    root = project.resolve(strict=True)
    server = MCPServer("RelyAssist API Signatures", log_level="WARNING")

    @server.tool(
        name="inspect_api_signature",
        structured_output=True,
        annotations=ToolAnnotations(
            read_only_hint=True, destructive_hint=False, open_world_hint=False
        ),
    )
    def inspect_api_signature(
        symbol: Symbol, package: Literal["langgraph"] = "langgraph"
    ) -> SignatureEvidence:
        """Check a LangGraph API's accepted parameter names using static .venv source.
        Prefer StateGraph.__init__ for constructor questions. Command reports fields only.
        Compare installed_version with the requested target before using this evidence.
        No target code is executed. This cannot establish API behavior or runtime version.
        """
        return inspect_signature(root, symbol)

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--project", type=Path, required=True)
    args = parser.parse_args()
    try:
        server = create_signature_server(args.project)
    except (OSError, RuntimeError, ValueError):
        parser.error("Select an existing absolute project directory.")
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
