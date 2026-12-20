"""Audit exact quotes in stored citations and extractive text, without an LLM."""

import asyncio
import json
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

from relyassist.config import ROOT, Settings
from relyassist.excerpts import previews
from relyassist.models import ChatRequest
from relyassist.runtime import Runtime


async def discard(event, payload):
    pass


def coverage(targets, parts):
    return [
        any(
            chunk.snapshot_id == t["snapshot_id"] and chunk.path == t["path"] and t["quote"] in text
            for chunk, text in parts
        )
        for t in targets
    ]


async def audit(folder):
    runtime = Runtime(
        Settings(
            _env_file=None,
            data_dir=folder,
            corpus_dir=ROOT / "data/corpus",
            model_provider="extractive",
            embedding_provider="tfidf",
            api_key="",
            embedding_api_key="",
            enable_mcp=False,
            tracerca_url="",
        )
    )
    raw = (ROOT / "data/eval/evidence_cases.jsonl").read_text(encoding="utf-8")
    rows = []
    try:
        await runtime.start()
        chunks = {c.id: c for c in runtime.retriever.chunks}
        for line in raw.splitlines():
            case = json.loads(line)
            response = await runtime.chat(
                ChatRequest(
                    message=case["query"],
                    package=case["package"],
                    version=case["version"],
                ),
                discard,
            )
            citations = [c.model_dump() for c in response.citations]
            view = list(previews(citations, case["query"]))
            for c, text in view:
                if f"[{c['id']}]\n\n{text}" not in response.answer:
                    raise ValueError(f"Preview mismatch: {case['id']}")
            docs = [chunks[c["chunk_id"]] for c in citations]
            targets = case["evidence"]
            rows.append(
                {
                    "id": case["id"],
                    "status": response.status,
                    "retrieved": coverage(targets, [(d, d.text) for d in docs]),
                    "citations": coverage(
                        targets, [(chunks[c["chunk_id"]], c["excerpt"]) for c in citations]
                    ),
                    "old_prefix": coverage(targets, [(d, d.text[:1100]) for d in docs[:3]]),
                    "answer_preview": coverage(
                        targets, [(chunks[c["chunk_id"]], text) for c, text in view]
                    ),
                }
            )
    finally:
        await runtime.close()
    return {
        "n": len(rows),
        "mode": "hybrid / extractive",
        "macro_quote_recall": {
            key: round(mean(mean(row[key]) for row in rows), 4)
            for key in ("retrieved", "citations", "old_prefix", "answer_preview")
        },
        "cases": rows,
    }


if __name__ == "__main__":
    with TemporaryDirectory(prefix="relyassist-delivery-") as directory:
        print(json.dumps(asyncio.run(audit(Path(directory))), indent=2))
