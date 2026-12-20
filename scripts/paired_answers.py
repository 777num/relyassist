"""Paired live evidence-window experiment. Only public, fixed questions and excerpts leave the host."""

import argparse
import asyncio
import hashlib
import json
import re
import statistics
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from relyassist.config import ROOT, Settings
from relyassist.excerpts import model_evidence
from relyassist.models import ChatRequest, SearchHit
from relyassist.retrieval import applicable
from relyassist.runtime import Runtime

DATA = ROOT / "data/eval/langgraph1_holdout.jsonl"
MODES = ["full", "compact"]
SUFFIX = "\n请用中文回答。核心结论和最小用法即可，控制在 150 字以内，引用实际支持结论的 [S编号]。证据不足请直说。"
CASES = [json.loads(v) for v in DATA.read_text(encoding="utf8").splitlines() if v.strip()]
DESTINATION = ROOT / ".cache/context-study"
BUDGET = 24000


def digest(data):
    return hashlib.sha256(data.encode()).hexdigest()


def summarize(rows):
    summary = {}
    for mode in [*MODES, "fusion"]:
        group = [r for r in rows if r["mode"] == mode]
        if not group:
            continue
        metrics = {"n": len(group)}
        for key in (
            "input_tokens",
            "output_tokens",
            "ttft_ms",
            "duration_ms",
            "retrieval_ms",
            "context_chars",
            "cached_tokens",
        ):
            values = [r[key] for r in group if r[key] is not None]
            metrics[key] = (
                {
                    "n": len(values),
                    "median": round(statistics.median(values), 1),
                    "mean": round(statistics.mean(values), 1),
                }
                if values
                else None
            )
        for key in ("reference_in_context", "uses_reference_citation", "ids_valid"):
            metrics[key] = sum(r[key] for r in group)
        summary[mode] = metrics
    return summary


def replay(retriever):
    """Read already-timed RRF ranks. Do not count replay time as dense retrieval time."""
    probe = json.loads((ROOT / "docs/evidence/semantic-probe.json").read_text("utf8"))
    assert probe["index"] == retriever.stats()["fingerprint"]
    assert probe["input_sha256"] == hashlib.sha256(DATA.read_bytes()).hexdigest()
    by_question = {(c["query"], c["version"]): c["id"] for c in CASES}
    ranked = {r["id"]: r["top5"]["rrf"] for r in probe["cases"]}
    chunks = {c.id: c for c in retriever.chunks}

    async def search(query, *, package, version, top_k, mode):
        ids = ranked[by_question[query, version]]
        assert mode == "hybrid" and len(ids) == top_k
        assert all(applicable(chunks[i], package, version) for i in ids)
        return [
            SearchHit(chunk=chunks[key], score=0, rank=k, method="replay")
            for k, key in enumerate(ids, 1)
        ]

    return search


async def collect(output, limit, fusion=False):
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        conf = Settings(
            _env_file=ROOT / ".env",
            project_roots="",
            mcp_config=None,
            enable_mcp=False,
            model_provider="api",
            embedding_provider="tfidf",
            corpus_dir=ROOT / "data/corpus",
            data_dir=Path(tmp),
            tracerca_url="",
            request_timeout=50,
            max_output_tokens=480,
            max_model_calls=1,
            context_char_budget=BUDGET,
            deepseek_thinking=False,
        )
        if (
            not conf.api_key
            or conf.base_url.rstrip("/")
            not in {"https://api.deepseek.com", "https://api.deepseek.com/v1"}
            or conf.model != "deepseek-flash"
        ):
            raise SystemExit("Paired live check requires the previously configured DeepSeek Flash.")
        rt = Runtime(conf)
        try:
            await rt.start()
            if fusion:
                rt.retriever.search = replay(rt.retriever)
            for idx, case in enumerate(CASES[:limit]):
                ids = None
                for mode in ["fusion"] if fusion else MODES[:: 1 if idx % 2 == 0 else -1]:
                    filename = output / (case["id"] + "-" + mode + ".json")
                    if filename.exists():
                        old = json.loads(filename.read_text(encoding="utf-8"))
                        if (
                            old["corpus"] != rt.retriever.stats()["fingerprint"]
                            or old["query"] != case["query"] + SUFFIX
                        ):
                            raise ValueError("Cannot combine different versions")
                        ids = old["chunk_ids"]
                        continue
                    rt.settings.evidence_mode = "full" if fusion else mode
                    request = ChatRequest(
                        message=case["query"],
                        package="langgraph",
                        version=case["version"],
                        project_id="context-" + case["id"],
                    )
                    # Give the frozen retriever exactly the original task, without the answer instruction.
                    # The extra instruction goes only to generation.
                    original = rt.provider.complete
                    sent = []

                    async def with_format(messages, sent=sent, original=original, **kwargs):
                        inputs = [m.copy() for m in messages]
                        for m in inputs:
                            if m["role"] == "user":
                                m["content"] += SUFFIX
                        sent.append(inputs[0]["content"])
                        return await original(inputs, **kwargs)

                    rt.provider.complete = with_format
                    t = perf_counter()
                    arrivals = []

                    async def record(event, payload, t=t, arrivals=arrivals):
                        if event == "token" and payload["text"].strip() and not arrivals:
                            arrivals.append(round((perf_counter() - t) * 1000, 1))

                    try:
                        r = await rt.chat(request, record)
                    finally:
                        rt.provider.complete = original
                    elapsed = round((perf_counter() - t) * 1000, 1)
                    if (
                        not r.model_calls
                        or r.model_calls != 1
                        or not r.usage.get("prompt_tokens")
                        or not arrivals
                    ):
                        raise RuntimeError(
                            f"Unusable model response {case['id']} {mode} {r.status} {r.answer[:70]}"
                        )
                    trace = rt.store.run(r.run_id, request.project_id)
                    cites = [c.model_dump() for c in r.citations]
                    view, visible = model_evidence(
                        cites, case["query"], rt.settings.evidence_mode, BUDGET
                    )
                    assert len(sent) == 1 and sent[0].endswith(view)
                    chunks = [c["chunk_id"] for c in cites]
                    if ids is not None and chunks != ids:
                        raise RuntimeError("Different retrieval in a pair")
                    ids = chunks
                    expected = {
                        c["id"]
                        for c in cites
                        if ":" + case["path"] + ":" in c["chunk_id"]
                        and case["quote"] in visible.get(c["id"], "")
                    }
                    cited = set(re.findall(r"\[(S\d+)\]", r.answer))
                    row = {
                        "id": case["id"],
                        "version": case["version"],
                        "mode": mode,
                        "model": conf.model,
                        "query": case["query"] + SUFFIX,
                        "answer": r.answer,
                        "status": r.status,
                        "ids_valid": bool(cited) and cited <= set(visible),
                        "reference_in_context": bool(expected),
                        "uses_reference_citation": bool(expected & cited),
                        "observed_ids": sorted(cited),
                        "chunk_ids": chunks,
                        "visible": visible,
                        "context_sha256": digest(view),
                        "context_chars": len(view),
                        "input_tokens": r.usage["prompt_tokens"],
                        "cached_tokens": r.usage.get("prompt_cache_hit_tokens"),
                        "output_tokens": r.usage.get("completion_tokens"),
                        "ttft_ms": arrivals[0],
                        "duration_ms": elapsed,
                        "retrieval_ms": None
                        if fusion
                        else next(
                            e["data"]["duration_ms"]
                            for e in trace["events"]
                            if e["name"] == "initial_search"
                        ),
                        "corpus": rt.retriever.stats()["fingerprint"],
                    }
                    raw = json.dumps(row, ensure_ascii=False, indent=2)
                    if conf.api_key in raw:
                        raise RuntimeError("Unsafe output")
                    filename.write_text(raw + "\n", encoding="utf8")
                    print(
                        case["id"],
                        mode,
                        r.status,
                        row["input_tokens"],
                        row["duration_ms"],
                        flush=True,
                    )
        finally:
            await rt.close()


def report(output, limit, fusion=False):
    res = []
    for c in CASES[:limit]:
        pair = []
        for mode in ["fusion"] if fusion else MODES:
            path = output / (c["id"] + "-" + mode + ".json")
            row = json.loads(path.read_text(encoding="utf8"))
            assert row["id"] == c["id"] and row["mode"] == mode
            row.pop("visible")
            pair.append(row)
        if not fusion:
            assert pair[0]["chunk_ids"] == pair[1]["chunk_ids"]
        res.extend(pair)
    assert len({r["corpus"] for r in res}) == 1
    payload = {
        "summary": summarize(res),
        "dataset_sha256": digest(DATA.read_text(encoding="utf8")),
        "controls": (
            "Separate later batch. Precomputed RRF top 5 replay, full context. Retrieval timing excluded."
            if fusion
            else "One fresh thread and one model call each, fixed original hybrid top 5, no planner, no tools. Alternating order. 600 chars per document + no URLs vs full."
        ),
        "rows": res,
    }
    (output / ("fusion.json" if fusion else "paired.json")).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    print(json.dumps(payload["summary"], indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--live", action="store_true", help="Paid. At most two live calls per question.")
    p.add_argument("--output", type=Path, default=DESTINATION)
    p.add_argument(
        "--fusion",
        action="store_true",
        help="Replay semantic fusion only, 1 call per item with --live",
    )
    p.add_argument("--limit", type=int, choices=range(1, 15), default=14)
    args = p.parse_args()
    if args.live:
        asyncio.run(collect(args.output, args.limit, args.fusion))
    report(args.output, args.limit, args.fusion)
