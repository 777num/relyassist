"""Replay the pre-change implementation offline, without touching the user's databases."""

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "docs/evidence"
ARCHIVE_SHA256 = "15c62dd167d83060287ad5815d7d3690c7ee227c40e6719430c40272e61c5c61"


def prepare(folder: Path):
    archive = EVIDENCE / "baseline-20261217.zip"
    if hashlib.sha256(archive.read_bytes()).hexdigest() != ARCHIVE_SHA256:
        raise ValueError("Unexpected baseline archive")
    source = folder / "src/relyassist"
    source.mkdir(parents=True)
    for module in ("__init__", "config", "ingestion", "mcp_server", "models", "providers"):
        shutil.copyfile(ROOT / f"src/relyassist/{module}.py", source / f"{module}.py")
    with ZipFile(archive) as baseline:
        for module in ("environment", "mcp_client", "retrieval", "runtime", "storage", "tracing"):
            (source / f"{module}.py").write_bytes(baseline.read(f"src/relyassist/{module}.py"))
    shutil.copyfile(ROOT / "tests/test_version_binding.py", folder / "src/test_version_binding.py")
    shutil.copyfile(ROOT / "scripts/recovery_matrix.py", folder / "src/recovery_matrix.py")
    (folder / "data/corpus").mkdir(parents=True)
    shutil.copyfile(ROOT / "data/corpus/chunks.jsonl", folder / "data/corpus/chunks.jsonl")


def require_equal(actual, expected, what):
    if actual != expected:
        raise ValueError(f"Baseline mismatch: {what}")


async def replay():
    # These imports must resolve to the isolated copy, including the stdio subprocess.
    import recovery_matrix
    import test_version_binding

    from relyassist.config import ROOT as sandbox
    from relyassist.retrieval import Retriever

    require_equal(sandbox, Path.cwd().parent, "module location")

    def read(name):
        return json.loads((EVIDENCE / name).read_text(encoding="utf-8"))

    version = await test_version_binding.evaluate(sandbox)
    old = read("version-routing-before.json")
    # The test runner may normalize line endings on a different OS.
    for key in ("corpus_sha256", "cases", "results", "passed"):
        require_equal(version[key], old[key], f"version {key}")
    print(f"Version routing: {version['passed']}/{version['cases']}")
    recovery = await recovery_matrix.run_matrix(sandbox / "recovery")
    for case in recovery["cases"]:
        if case.get("diagnosis") is None:
            case.pop("diagnosis", None)
    require_equal(recovery, read("recovery-before.json"), "recovery")
    print(f"Context recovery: {recovery['context_recovered']}/{recovery['scenarios']}")
    retriever = Retriever(sandbox / "data/corpus", sandbox / "cache")
    reference = read("retrieval-comparison.json")
    require_equal(retriever.stats()["fingerprint"], reference["corpus"], "corpus")
    for group in ("development", "evidence"):
        target = reference[group]
        raw = (ROOT / "data/eval" / target["dataset"]).read_text(encoding="utf-8")
        require_equal(hashlib.sha256(raw.encode()).hexdigest(), target["sha256"], "dataset")
        queries = {c["id"]: c for c in map(json.loads, raw.splitlines())}
        for row in target["cases"]:
            q = queries[row["id"]]
            hits = await retriever.search(q["query"], q["package"], q["version"], 5, "hybrid")
            require_equal([h.chunk.id for h in hits], row["top5"]["rrf"], q["id"])
        print(f"Original hybrid matches RRF on all {len(target['cases'])} {group} queries.")


if __name__ == "__main__":
    if sys.argv[1:] == ["--isolated"]:
        sys.path.insert(0, str(Path.cwd()))
        asyncio.run(replay())
    else:
        with TemporaryDirectory(prefix="relyassist-baseline-") as tmp:
            prepare(Path(tmp))
            env = {k: v for k, v in os.environ.items() if not k.upper().startswith("RELYASSIST_")}
            env["PYTHONPATH"] = str(Path(tmp) / "src")
            subprocess.run(
                [sys.executable, str(Path(__file__).resolve()), "--isolated"],
                cwd=env["PYTHONPATH"],
                env=env,
                check=True,
            )
