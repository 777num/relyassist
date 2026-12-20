"""Compare index coverage, global vs eligible IDF, and bilingual context on the same labels."""

import argparse
import asyncio
import json
import math
import re
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

from relyassist.benchmark import ranks, summarize
from relyassist.config import ROOT
from relyassist.excerpts import make_citation
from relyassist.ingestion import sha256
from relyassist.retrieval import Retriever, applicable

DATA = ROOT / "data"
REFERENCE = ROOT / "docs/evidence/rag-ablation.json"
OLD_SNAPSHOTS = {"langchain-docs-ba020fb8", "langgraph-0.2.0", "langgraph-0.6.6"}
NEW = "langgraph-docs-ba020fb8"
POLICIES = ("original", "expanded_global", "expanded_scoped", "expanded_context")


def rows(path):
    return [json.loads(s) for s in path.read_text(encoding="utf-8").splitlines() if s.strip()]


def gold(case):
    if "evidence" in case:
        return case["evidence"]
    return [{"path": case["path"], "snapshot_id": NEW, "quote": case["quote"]}]


def metrics(records, method):
    # Binary gains, first hit per unique required evidence only.
    def ndcg(r):
        targets = r["ranks"][method]
        dcg = sum(1 / math.log2(1 + k) for k in targets if k)
        ideal = sum(1 / math.log2(2 + j) for j in range(min(5, len(targets))))
        return dcg / ideal

    return {
        **summarize(records, method),
        "ndcg_at_5": round(mean(map(ndcg, records)), 4),
        "excerpt_recall_at_5": round(mean(r["excerpt_recall"][method] for r in records), 4),
        "uncovered": sum(not r["eligible"][method] for r in records),
        "incompatible_returned": sum(r["wrong_scope"][method] for r in records),
    }


def old_index(directory):
    # Keep the original order and serialized bytes. The full corpus was verified at startup.
    content = "".join(
        line
        for line in (DATA / "corpus/chunks.jsonl")
        .read_text(encoding="utf-8")
        .splitlines(keepends=True)
        if json.loads(line)["snapshot_id"] in OLD_SNAPSHOTS
    )
    (directory / "chunks.jsonl").write_text(content, encoding="utf-8")
    return directory


async def compare():
    sets = {}
    for label, file in (
        ("legacy", "evidence_cases.jsonl"),
        ("holdout", "langgraph1_holdout.jsonl"),
    ):
        path = DATA / "eval" / file
        cases = rows(path)
        assert len({case["id"] for case in cases}) == len(cases)
        sets[label] = {
            "file": file,
            "sha256": sha256(path.read_text(encoding="utf-8")),
            "cases": [
                {
                    "id": c["id"],
                    "language": "zh" if re.search("[一-龥]", c["query"]) else "en",
                    "ranks": {},
                    "excerpt_recall": {},
                    "eligible": {},
                    "top5": {},
                    "wrong_scope": {},
                }
                for c in cases
            ],
        }

    hashes = {}
    with TemporaryDirectory() as tmp:
        old = old_index(Path(tmp))
        for method in POLICIES:
            r = Retriever(
                old if method == "original" else DATA / "corpus",
                Path(tmp),
                ranking="global" if method == "original" else method.split("_")[-1],
            )
            hashes[method] = r.stats()["fingerprint"]
            for group in sets.values():
                for case, row in zip(
                    rows(DATA / "eval" / group["file"]), group["cases"], strict=True
                ):
                    targets = gold(case)
                    package, version = case.get("package", "langgraph"), case["version"]
                    exists = all(
                        any(
                            c.path == t["path"]
                            and t["snapshot_id"] == c.snapshot_id
                            and t["quote"] in c.text
                            and applicable(c, package, version)
                            for c in r.chunks
                        )
                        for t in targets
                    )
                    if not exists and method != "original":
                        raise ValueError(f"Missing label or invalid version scope: {case['id']}")
                    hits = await r.search(case["query"], package, version)
                    row["eligible"][method] = exists
                    row["wrong_scope"][method] = sum(
                        not applicable(h.chunk, package, version) for h in hits
                    )
                    row["ranks"][method] = found = ranks(hits, targets)
                    row["top5"][method] = [h.chunk.id for h in hits]
                    row["excerpt_recall"][method] = sum(
                        bool(
                            k
                            and target["quote"]
                            in make_citation(
                                hits[k - 1].chunk.model_dump(), k, case["query"]
                            ).excerpt
                        )
                        for k, target in zip(found, targets, strict=True)
                    ) / len(targets)

    for name, group in sets.items():
        cases = group["cases"]
        group["metrics"] = {
            split: {p: metrics(selected, p) for p in POLICIES}
            for split in ("all", "zh", "en")
            if (selected := [r for r in cases if split in ("all", r["language"])])
        }
        for method, score in group["metrics"]["all"].items():
            print(name, method, score)
    return {
        "corpus_sha256": hashes,
        "review": "AI-authored. No model answer accuracy inferred.",
        "target": "snapshot + path + exact substring; first rank per anchor. Binary nDCG.",
        "sets": sets,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = asyncio.run(compare())
    if args.check and json.loads(REFERENCE.read_text(encoding="utf-8")) != report:
        raise SystemExit(
            "Review changes to per-question ranks, scope, excerpts and dataset hashes."
        )
    if args.output:
        args.output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
