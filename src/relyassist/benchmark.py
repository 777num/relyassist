"""Compare a fixed lexical pipeline on path labels and verbatim evidence anchors."""

from __future__ import annotations

import json
from pathlib import Path
from statistics import mean

from relyassist.config import ROOT
from relyassist.ingestion import sha256, verify_corpus
from relyassist.models import SearchHit
from relyassist.retrieval import Retriever, applicable

MODES = ("bm25", "vector", "rrf", "rerank", "hybrid")
REFERENCE = ROOT / "docs/evidence/retrieval-expanded.json"


def ranks(hits: list[SearchHit], targets: list[dict]) -> list[int | None]:
    """One rank per required source. A wrong release is always a miss."""
    return [
        next(
            (
                rank
                for rank, h in enumerate(hits[:5], 1)
                if h.chunk.snapshot_id == t["snapshot_id"]
                and h.chunk.path == t["path"]
                and t.get("quote", "") in h.chunk.text
            ),
            None,
        )
        for t in targets
    ]


def summarize(rows: list[dict], mode: str) -> dict:
    positions = [row["ranks"][mode] for row in rows]
    first = [min((r for r in group if r), default=None) for group in positions]
    return {
        "n": len(rows),
        "recall_at_5": round(mean(sum(bool(r) for r in g) / len(g) for g in positions), 4),
        "mrr_at_5": round(mean(1 / rank if rank else 0 for rank in first), 4),
        "top1_hits": first.count(1),
        "complete_at_5": sum(all(group) for group in positions),
    }


async def compare(retriever: Retriever, path: Path, *, exact: bool) -> dict:
    raw = path.read_text(encoding="utf-8")
    rows, ids = [], set()
    for line in raw.splitlines():
        if not line.strip():
            continue
        case = json.loads(line)
        if case["id"] in ids:
            raise ValueError(f"Duplicate case {case['id']}")
        ids.add(case["id"])
        if not exact and (case.get("turns") or not case.get("gold_paths")):
            continue
        targets = (
            case["evidence"]
            if exact
            else [{"snapshot_id": case["snapshot_id"], "path": p} for p in case["gold_paths"]]
        )
        if not targets or len({(t["snapshot_id"], t["path"]) for t in targets}) != len(targets):
            raise ValueError(f"Expected distinct target documents: {case['id']}")
        for t in targets:
            matches = [
                c
                for c in retriever.chunks
                if c.snapshot_id == t["snapshot_id"]
                and c.path == t["path"]
                and applicable(c, case["package"], case["version"])
                and (not exact or (t["quote"].strip() and t["quote"] in c.text))
            ]
            if not matches or (exact and len(matches) != 1):
                raise ValueError(f"Missing or ambiguous evidence in {case['id']}: {t['path']}")
        row = {
            "id": case["id"],
            "language": case.get("language", "en"),
            "snapshot": targets[0]["snapshot_id"],
            "ranks": {},
            "top5": {},
        }
        for mode in MODES:
            hits = await retriever.search(
                case["query"], package=case["package"], version=case["version"], top_k=5, mode=mode
            )
            if any(not applicable(h.chunk, case["package"], case["version"]) for h in hits):
                raise ValueError(f"Version violation in {case['id']} ({mode})")
            row["ranks"][mode] = ranks(hits, targets)
            if mode in {"rrf", "hybrid"}:
                row["top5"][mode] = [h.chunk.id for h in hits]
        rows.append(row)
    groups = {"all": rows, "multi_document": [r for r in rows if len(r["ranks"]["rrf"]) > 1]}
    for key in ("language", "snapshot"):
        for tag in sorted({r[key] for r in rows}):
            groups[tag] = [r for r in rows if r[key] == tag]
    return {
        "dataset": path.name,
        "sha256": sha256(raw),
        "target": "snapshot + path + exact quote in chunk" if exact else "snapshot + path",
        "metrics": {
            group: {mode: summarize(items, mode) for mode in MODES}
            for group, items in groups.items()
            if items
        },
        "cases": rows,
    }


async def benchmark(*, check: bool = False) -> dict:
    """Ignore model settings, user conversations and remote APIs, even with a live .env."""
    data = ROOT / "data"
    cache = ROOT / ".relyassist/evaluation"
    corpus = data / "corpus"
    verify_corpus(corpus)
    retriever = Retriever(corpus, cache)
    report = {
        "corpus": retriever.stats()["fingerprint"],
        "embedding_provider": "tfidf",
        "review": "AI-assisted, pending independent human review. Retrieval only.",
        "development": await compare(retriever, data / "eval/cases.jsonl", exact=False),
        "evidence": await compare(retriever, data / "eval/evidence_cases.jsonl", exact=True),
    }
    cache.mkdir(parents=True, exist_ok=True)
    output = cache / REFERENCE.name
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for group in ("development", "evidence"):
        print(group, json.dumps(report[group]["metrics"]["all"], indent=2))
    print(output)
    if check and json.loads(REFERENCE.read_text(encoding="utf-8")) != report:
        raise SystemExit(
            "Retrieval results changed. Compare per-case ranks before updating the reference."
        )
    return report
