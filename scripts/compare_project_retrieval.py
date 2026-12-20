"""Paired retrieval checks via Runtime.chat; explicit local projects, no model calls."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from rag_ablation import DATA, gold, rows

from relyassist.benchmark import ranks, summarize
from relyassist.config import ROOT, Settings
from relyassist.models import ChatRequest, SearchHit
from relyassist.retrieval import applicable
from relyassist.runtime import Runtime

REPORT = ROOT / "docs/evidence/project-retrieval.json"
FILES = ("evidence_cases.jsonl", "langgraph1_holdout.jsonl")
# All "lock" conditions share the same project and bound version on a given question.
ARMS = {"no_project": "hybrid", "lock_bm25": "bm25", "lock_rrf": "rrf", "lock_hybrid": "hybrid"}


def digest(path):
    return hashlib.sha256(path.read_text(encoding="utf8").encode()).hexdigest()


def summary(group):
    return {
        arm: {
            **summarize(group, arm),
            "wrong_scope_top5": sum(row["conditions"][arm]["outside"] for row in group),
            "questions_with_wrong_scope": sum(
                row["conditions"][arm]["outside"] > 0 for row in group
            ),
        }
        for arm in ARMS
    }


async def ignore(*_):
    pass


async def run_case(runtime, case, root, chunks):
    expected = case["version"]
    targets = gold(case)
    result = {
        "id": case["id"],
        "query": case["query"],
        "target": expected,
        "ranks": {},
        "conditions": {},
    }
    for arm, mode in ARMS.items():
        use_project = arm != "no_project"
        # Version labels select a project for evaluation only. No version in the request.
        req = ChatRequest(
            package="langgraph",
            message=case["query"],
            project_id=case["id"] + "-" + arm,
            project_path=str(root) if use_project else None,
            retrieval_mode=mode,
        )
        resp = await runtime.chat(req, ignore)
        env = resp.environment
        if (
            resp.model_calls
            or resp.status != "answered"
            or len(resp.citations) != 5
            or env.get("version") != (expected if use_project else None)
            or env.get("version_source") != ("lockfile" if use_project else "unknown")
        ):
            raise ValueError(f"Unexpected routing for {case['id']} in {arm}: {resp.status}")
        ids = [c.chunk_id for c in resp.citations]
        trace = runtime.store.run(resp.run_id, req.project_id)
        search = [e["data"] for e in trace["events"] if e["name"] == "initial_search"]
        if len(search) != 1 or search[0]["chunk_ids"] != ids or search[0]["query"] != case["query"]:
            raise ValueError("Query or candidate order changed")
        hits = [
            SearchHit(chunk=chunks[k], rank=i, method=mode, score=0) for i, k in enumerate(ids, 1)
        ]
        found = ranks(hits, targets)
        if any(
            rank and target["quote"] not in resp.citations[rank - 1].excerpt
            for rank, target in zip(found, targets, strict=True)
        ):
            raise ValueError("A matched anchor did not survive citation extraction")
        result["ranks"][arm] = found
        result["conditions"][arm] = {
            "source": env["version_source"],
            "version": env.get("version"),
            "top5": ids,
            "outside": sum(not applicable(chunks[i], "langgraph", expected) for i in ids),
        }
    return result


async def collect(projects, tmp):
    cases = [
        c
        for name in FILES
        for c in rows(DATA / "eval" / name)
        if c.get("version") and c.get("package", "langgraph") == "langgraph"
    ]
    if len(cases) != 30 or len({c["id"] for c in cases}) != 30:
        raise ValueError("Review updated evaluation set before running.")
    settings = Settings(
        _env_file=None,
        project_roots=";".join(str(p) for p in projects.values()),
        corpus_dir=DATA / "corpus",
        enable_mcp=True,
        mcp_config=None,
        embedding_provider="tfidf",
        model_provider="extractive",
        tracerca_url="",
        dependency_transport="local",
        data_dir=tmp,
    )
    runtime = Runtime(settings)
    try:
        await runtime.start()
        chunks = {c.id: c for c in runtime.retriever.chunks}
        report = {
            "mode": "Offline Runtime.chat, fresh thread per request. No LLM, no version in messages or request fields.",
            "controls": ARMS,
            "corpus": runtime.retriever.stats()["fingerprint"],
            "dataset_sha256": {f: digest(DATA / "eval" / f) for f in FILES},
            "uv_lock_sha256": {v: digest(p / "uv.lock") for v, p in projects.items()},
            "gold": "snapshot + path + quote, including the visible citation. Independent per-target ranks within five. AI-assisted labels.",
            "unit": "30 questions (16 legacy, 14 1.x). Comparisons are separate, not additive.",
        }
        results = [await run_case(runtime, c, projects[c["version"]], chunks) for c in cases]
        report["metrics"] = {
            "all": summary(results),
            "legacy": summary([r for r in results if r["id"].startswith("E")]),
            "1.x": summary([r for r in results if r["id"].startswith("h")]),
        }
        report["cases"] = results
        return report
    finally:
        await runtime.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--projects", required=True, nargs=4, type=Path, metavar=("V020", "V066", "V105", "V1224")
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="Save evidence. Otherwise compare against the checked-in record.",
    )
    args = parser.parse_args()
    roots = dict(
        zip(
            ("0.2.0", "0.6.6", "1.0.5", "1.2.24"),
            [p.resolve(strict=True) for p in args.projects],
            strict=True,
        )
    )
    with TemporaryDirectory() as t:
        report = asyncio.run(collect(roots, Path(t)))
    print(json.dumps(report["metrics"], indent=2))
    if args.write:
        REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", "utf8")
    elif report != json.loads(REPORT.read_text("utf8")):
        raise SystemExit(
            "Evidence has changed. Compare the corpora, projects and per-question ranks."
        )
