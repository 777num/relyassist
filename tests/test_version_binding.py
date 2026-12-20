"""Offline, executable version-routing regression set. No model calls or real projects."""

import asyncio
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from relyassist.config import ROOT, Settings
from relyassist.mcp_client import ProjectMCPClient
from relyassist.models import ChatRequest, ToolResult
from relyassist.runtime import Runtime


@dataclass(frozen=True)
class Case:
    name: str
    expected: str | None
    requirement: str = "langgraph"
    locks: tuple[str, ...] = ()
    start: str | None = None  # first turn uses a valid 0.6.6 lock, with optional explicit target
    explicit: str | None = None
    fault: str | None = None
    switch: bool = False


OLD, NEW = "0.2.0", "0.6.6"
CASES = (
    Case("single-lock", NEW, "langgraph>=0.6", (NEW,)),
    Case("changed-lock", OLD, locks=(OLD,), start="lock"),
    Case("explicit-over-lock", OLD, locks=(NEW,), explicit=OLD),
    Case("keep-explicit", OLD, locks=(NEW,), start=OLD),
    Case("exact-declaration", OLD, "langgraph==0.2.0"),
    Case("range-only", None, "langgraph>=0.2"),
    Case("wildcard", None, "langgraph==0.6.*"),
    Case("conditional-pin", None, "langgraph==0.2.0; python_version < '3.11'"),
    Case("stale-lock", None, "langgraph>=1", (NEW,)),
    Case("multi-resolution", None, locks=(OLD, NEW), start="lock"),
    Case("lock-removed", None, start="lock"),
    Case("package-removed", None, "httpx", start="lock"),
    Case("directory-changed", NEW, locks=(NEW,), start=OLD, switch=True),
    Case("invalid-manifest", None, start="lock", fault="MANIFEST_PARSE_ERROR"),
    Case("timeout", None, start="lock", fault="MCP_TIMEOUT"),
    Case("explicit-after-timeout", OLD, start="lock", explicit=OLD, fault="MCP_TIMEOUT"),
)


def write_project(project, requirement, versions):
    project.mkdir(exist_ok=True)
    (project / "pyproject.toml").write_text(
        f"[project]\ndependencies={json.dumps([requirement])}\n", encoding="utf-8"
    )
    lock = project / "uv.lock"
    if versions:
        lock.write_text(
            "".join(f'[[package]]\nname="langgraph"\nversion="{v}"\n' for v in versions),
            encoding="utf-8",
        )
    elif lock.exists():
        lock.unlink()


async def discard(event, payload):
    pass


async def run_case(rt, client, root, case):
    project = root / case.name
    rt.read_dependencies = client.read_dependencies
    thread_id = None
    if case.start:
        write_project(project, "langgraph", [NEW])
        first = await rt.chat(
            ChatRequest(
                message="checkpoint persistence",
                project_path=str(project),
                version=None if case.start == "lock" else case.start,
            ),
            discard,
        )
        assert first.status == "answered" and first.environment.get("locked_version") == NEW
        thread_id = first.thread_id
    if case.switch:
        project = root / (case.name + "-other")
    write_project(project, case.requirement, case.locks)
    if case.fault == "MANIFEST_PARSE_ERROR":
        (project / "pyproject.toml").write_text("[broken", encoding="utf-8")
    elif case.fault == "MCP_TIMEOUT":

        async def timeout(path):
            return ToolResult(ok=False, error_code="MCP_TIMEOUT", error="Timed out", retryable=True)

        rt.read_dependencies = timeout
    response = await rt.chat(
        ChatRequest(
            message="checkpoint persistence",
            thread_id=thread_id,
            project_path=str(project),
            version=case.explicit,
        ),
        discard,
    )
    env = response.environment
    scopes = sorted({c.version_scope for c in response.citations})
    lock = env.get("locked_version")
    expected_lock = case.locks[0] if len(case.locks) == 1 else None
    if case.expected:
        correct = response.status == "answered" and scopes == [f"=={case.expected}"]
    else:
        correct = response.status == "clarification" and not scopes
    correct &= env.get("version") == case.expected and lock == expected_lock
    if case.fault:
        correct &= not env.get("dependencies") and bool(response.warnings)
    return {
        "case": case.name,
        "expected_target": case.expected,
        "target": env.get("version"),
        "locked": lock,
        "reason": env.get("version_reason"),
        "status": response.status,
        "scopes": scopes,
        "pass": correct,
    }


async def evaluate(root):
    rt = Runtime(
        Settings(
            data_dir=root / "state",
            model_provider="extractive",
            embedding_provider="tfidf",
            tracerca_url="",
            api_key="",
            embedding_api_key="",
            _env_file=None,
        )
    )
    try:
        await rt.start()
        async with ProjectMCPClient([root]) as client:
            rows = [await run_case(rt, client, root, case) for case in CASES]
        return {
            "mode": "offline / real stdio MCP except two injected timeout results",
            "corpus_sha256": rt.retriever.stats()["fingerprint"],
            "code_sha256": {
                p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in [
                    Path(__file__),
                    *(
                        ROOT / "src" / "relyassist" / f"{name}.py"
                        for name in ("runtime", "environment", "mcp_client", "version_binding")
                    ),
                ]
                if p.exists()
            },
            "passed": sum(row["pass"] for row in rows),
            "cases": len(rows),
            "results": rows,
        }
    finally:
        await rt.close()


async def test_version_routing(tmp_path):
    report = await evaluate(tmp_path)
    assert report["passed"] == report["cases"], [r for r in report["results"] if not r["pass"]]


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        print(json.dumps(asyncio.run(evaluate(Path(directory))), indent=2))
