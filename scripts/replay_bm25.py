"""Offline counterfactuals for two LangGraph 0.6.6 questions. Run without -I."""

import asyncio
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from rag_ablation import DATA, old_index, rows

from relyassist.retrieval import Retriever, applicable, tokenize


def candidates(r):
    return {
        c.id: terms
        for c, terms in zip(r.chunks, r._terms, strict=True)
        if applicable(c, "langgraph", "0.6.6")
    }


def parts(tf, length, avg, count, df):
    return math.log((count + 1) / (df + 0.5)) * 2.2 * tf / (tf + 1.2 * (0.25 + 0.75 * length / avg))


async def compare(tmp):
    old = Retriever(old_index(tmp), tmp, ranking="global")
    new = Retriever(DATA / "corpus", tmp, ranking="global")
    local = Retriever(DATA / "corpus", tmp, ranking="scoped")
    pool = candidates(old)
    assert pool == candidates(new) == candidates(local)
    populations = {"old": old._terms, "new": new._terms, "local": list(pool.values())}
    avg = {k: sum(sum(x.values()) for x in docs) / len(docs) for k, docs in populations.items()}
    checks = {"old": old, "new": new, "local": local}
    for code, filename in [("E16", "evidence_cases"), ("F06", "cases")]:
        case = next(r for r in rows(DATA / "eval" / (filename + ".jsonl")) if r["id"] == code)
        q, package, v = case["query"], case["package"], case["version"]
        assert v == "0.6.6" and package == "langgraph"
        terms = sorted(set(tokenize(q, expand=True)))
        start = await old.search(q, package, v, mode="bm25", top_k=2)
        ids = [h.chunk.id for h in start]
        results = {"id": code, "query": q, "candidates": len(pool), "pair": ids, "runs": []}
        for weights, lengths in [
            ("old", "old"),
            ("new", "old"),
            ("old", "new"),
            ("new", "new"),
            ("local", "local"),
        ]:
            group = populations[weights]
            df = {t: sum(t in x for x in group) for t in terms}
            contrib = {}
            for name, doc in pool.items():
                width = sum(doc.values())
                contrib[name] = {
                    t: parts(doc[t], width, avg[lengths], len(group), df[t])
                    for t in terms
                    if doc[t]
                }
            scores = {key: sum(vals.values()) for key, vals in contrib.items()}
            winners = sorted(scores, key=lambda k: (-scores[k], k))[:2]
            assert set(ids) == set(winners)
            info = {
                "idf_scope": weights,
                "avg_scope": lengths,
                "N": len(group),
                "avg": avg[lengths],
                "df": df,
                "scores": [scores[i] for i in ids],
                "terms": [contrib[i] for i in ids],
            }
            if weights == lengths:
                r = checks[weights]
                actual = await r.search(q, package, v, mode="bm25", top_k=2)
                assert winners == [h.chunk.id for h in actual]
                assert all(math.isclose(h.score, scores[h.chunk.id]) for h in actual)
                info["hybrid_first"] = (await r.search(q, package, v, mode="hybrid", top_k=5))[
                    0
                ].chunk.id
            results["runs"].append(info)
        print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        asyncio.run(compare(Path(directory)))
