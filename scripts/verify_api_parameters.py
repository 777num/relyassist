"""Offline audit. Only run against the four trusted, preinstalled environments below."""

import asyncio
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from relyassist.mcp_registry import MCPRegistry

ROOT = Path(__file__).resolve().parents[1]
CASE = ROOT.parent / "output/relyassist-version-case"
PROJECTS = [
    (CASE / "lg020", "0.2.0"),
    (CASE / "lg066", "0.6.6"),
    (ROOT.parent / "relyquery-agent", "1.0.5"),
    (ROOT, "1.2.24"),
]
# Independent reference. -S bypasses editable installs, .pth scripts and sitecustomize.
# Only the target environment's third-party site-packages directory is added.
PROBE = """
import sys, inspect, json
from importlib.metadata import version
sys.path.append(sys.argv[1])
from langgraph.graph import StateGraph
from langgraph.pregel import Pregel
targets = {
    "StateGraph.__init__": StateGraph.__init__,
    "StateGraph.add_node": StateGraph.add_node,
    "StateGraph.add_edge": StateGraph.add_edge,
    "StateGraph.compile": StateGraph.compile,
    "Pregel.invoke": Pregel.invoke,
    "Pregel.ainvoke": Pregel.ainvoke,
    "Pregel.stream": Pregel.stream,
    "Pregel.astream": Pregel.astream,
}
try:
    from langgraph.types import interrupt, Send, Command
except ModuleNotFoundError as exc:
    if exc.name != "langgraph.types" or version("langgraph") != "0.2.0":
        raise
    targets.update({"interrupt": None, "Send.__init__": None, "Command": None})
else:
    targets.update({"interrupt": interrupt, "Send.__init__": Send.__init__, "Command": Command})
print(json.dumps({
    "python": sys.version.split()[0],
    "version": version("langgraph"),
    "parameters": {k: list(inspect.signature(v).parameters) if v is not None else None
                   for k, v in targets.items()}
}))
"""


def reference(project: Path, temp: Path) -> dict:
    venv = project / ".venv"
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if os.name == "nt":
        site = venv / "Lib/site-packages"
    else:
        (site,) = (venv / "lib").glob("python3.*/site-packages")
    if site.resolve(strict=True) != site or not python.is_file():
        raise ValueError("Expected local trusted virtual environment")
    result = subprocess.run(
        [str(python), "-I", "-B", "-S", "-c", PROBE, str(site)],
        check=True,
        cwd=temp,
        capture_output=True,
        encoding="utf8",
        timeout=45,
        env={
            k: v
            for k, v in os.environ.items()
            if k.upper() in {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR"}
        },
    )
    return json.loads(result.stdout)


async def audit():
    records = []
    with TemporaryDirectory() as scratch:
        temp = Path(scratch)
        config = temp / "mcp.json"
        for project, expected in PROJECTS:
            oracle = await asyncio.to_thread(reference, project, temp)
            if oracle["version"] != expected:
                raise RuntimeError(f"Unexpected distribution in {project.name}")
            server = {
                "name": "sig",
                "command": sys.executable,
                "project": str(project),
                "args": ["-I", "-B", "-m", "relyassist.signature_server", "--project", "{project}"],
                "tools": ["inspect_api_signature"],
            }
            config.write_text(json.dumps({"servers": [server]}), encoding="utf8")
            async with MCPRegistry(config, [project], str(project)) as registry:
                (tool,) = registry.tools
                for symbol, names in oracle["parameters"].items():
                    result = await registry.call(tool["function"]["name"], {"symbol": symbol})
                    data = result.data or {}
                    fields = symbol == "Command"
                    outcome = "mismatch"
                    if names is None:
                        if (data.get("status"), data.get("reason")) == (
                            "clarification",
                            "symbol_not_found",
                        ):
                            outcome = "unavailable"
                    elif (
                        result.ok
                        and data.get("status") == "evidence"
                        and data.get("reason") == ("declared_fields" if fields else "ast_signature")
                        and data.get("runtime_verified") is False
                        and data.get("installed_version") == data.get("locked_version") == expected
                        and data.get("parameters") == names
                    ):
                        outcome = "match"
                    records.append(
                        {
                            "project": project.name,
                            "python": oracle["python"],
                            "version": expected,
                            "symbol": symbol,
                            "kind": "fields" if fields else "signature",
                            "reference": names,
                            "ast": data.get("parameters"),
                            "lock": data.get("locked_version"),
                            "installed": data.get("installed_version"),
                            "source": data.get("source"),
                            "line": data.get("line"),
                            "status": data.get("status"),
                            "reason": data.get("reason", result.error_code),
                            "outcome": outcome,
                        }
                    )

    counts = {}
    for kind in ("signature", "fields"):
        group = [r for r in records if r["kind"] == kind]
        counts[kind] = {
            "attempts": len(group),
            "applicable": sum(r["reference"] is not None for r in group),
            "matches": sum(r["outcome"] == "match" for r in group),
            "missing_with_clarification": sum(r["outcome"] == "unavailable" for r in group),
            "mismatches": sum(r["outcome"] == "mismatch" for r in group),
        }
    print(json.dumps(counts))
    paths = [
        Path(__file__),
        ROOT / "src/relyassist/signature_server.py",
        ROOT / "src/relyassist/mcp_registry.py",
    ]
    output = {
        "reference": "inspect.signature parameter names in order, including self, *args, **kwargs",
        "candidate": "MCPRegistry stdio discovery + inspect_api_signature",
        "excluded": "StateGraph aliases StateGraph.__init__. Generated Command fields reported separately.",
        "scope": "four fixed trusted installations; no LLM or target graph execution",
        "sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
        "summary": counts,
        "rows": records,
    }
    target = ROOT / "docs/evidence/api-parameters.json"
    target.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    if any(row["outcome"] == "mismatch" for row in records):
        raise SystemExit("Parameter mismatch, see docs/evidence/api-parameters.json")


if __name__ == "__main__":
    asyncio.run(audit())
