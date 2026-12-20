"""Retrieval regression tests. The full frozen comparison runs via benchmark --check."""

import json
import re

import pytest

from relyassist.benchmark import ranks, summarize
from relyassist.config import ROOT, Settings
from relyassist.ingestion import anchor_sources, build_chunks
from relyassist.langgraph_docs import changelog_lines, python_lines
from relyassist.models import ChatRequest
from relyassist.retrieval import Retriever
from relyassist.runtime import Runtime

CORPUS = ROOT / "data/corpus"


@pytest.fixture(scope="module")
def retriever(tmp_path_factory):
    return Retriever(CORPUS, tmp_path_factory.mktemp("cache"))


@pytest.mark.parametrize("mode", ["rrf", "rerank", "hybrid"])
async def test_fused_ranking_is_explainable_and_prefix_stable(retriever, mode):
    query = "AsyncSqliteSaver import and streaming modes"
    hits = await retriever.search(query, "langgraph", "0.6.6", top_k=5, mode=mode)
    extended = await retriever.search(query, "langgraph", "0.6.6", top_k=20, mode=mode)
    assert hits == extended[:5]
    assert len({h.chunk.id for h in hits}) == 5
    assert all(h.chunk.version_scope == "==0.6.6" for h in hits)
    assert [h.score for h in hits] == sorted([h.score for h in hits], reverse=True)
    for h in hits:
        info = h.explanation
        assert info["rrf"] == pytest.approx(sum(1 / (60 + r) for r in info["arm_ranks"].values()))
        if mode == "rrf":
            assert info["rrf_rank"] == h.rank
        else:
            assert info["rrf_rank"] <= 50
            assert all(name in h.chunk.text.lower() for name in info["exact_names"])
    assert await retriever.search(query, "langgraph", "5.2.9", mode=mode) == []


async def test_multidoc_coverage_and_quote_rules(retriever):
    hits = await retriever.search("AsyncSqliteSaver", "langgraph", "0.6.6")
    first = hits[0].chunk
    label = {"snapshot_id": first.snapshot_id, "path": first.path, "quote": first.text[:100]}
    assert ranks(hits, [label]) == [1]
    assert ranks(hits, [label | {"snapshot_id": "langgraph-0.2.0"}]) == [None]
    assert ranks(hits, [label | {"quote": "nonexistent passage"}]) == [None]
    assert ranks(hits, [label | {"path": "other.md"}]) == [None]
    rows = [{"ranks": {"x": pair}} for pair in ([1, None], [2], [None, None])]
    assert summarize(rows, "x") == {
        "n": 3,
        "recall_at_5": 0.5,
        "mrr_at_5": 0.5,
        "top1_hits": 1,
        "complete_at_5": 1,
    }


def test_line_links_round_trip_even_for_duplicate_paragraphs(retriever, tmp_path):
    rebuilt = build_chunks(CORPUS / "manifest.json", tmp_path / "chunks.jsonl")
    assert [c.id for c in rebuilt] == [c.id for c in retriever.chunks]
    sources = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))["sources"]
    files = {}
    for source in sources:
        raw = (CORPUS / source["local_path"]).read_text(encoding="utf-8")
        projected = raw
        if source.get("format") == "langgraph-python-mdx-v1":
            if source["path"] == "src/oss/python/releases/changelog.mdx":
                projected = changelog_lines(projected)
            projected = python_lines(projected)
            # Filtered lines are placeholders. Release headings may be dedented.
            physical = raw.splitlines()
            for i, line in enumerate(projected.splitlines()):
                if line.strip():
                    assert line.strip() == physical[i].strip()
        files[source["source_url"]] = projected.splitlines()
    ends = {}
    for c in retriever.chunks:
        base, location = c.source_url.split("?plain=1#")
        start, end = map(int, re.fullmatch(r"L(\d+)-L(\d+)", location).groups())
        assert ends.get(base, 0) < start <= end <= len(files[base])
        ends[base] = end
        original = files[base][start - 1 : end]
        assert [s.strip() for s in original if s.strip()] == [
            s.strip() for s in c.text.splitlines() if s.strip()
        ]
    rebuilt[0].version_scope = "==999.0"
    with pytest.raises(ValueError, match="does not match"):
        anchor_sources(CORPUS, rebuilt)


async def test_trace_and_citations_share_the_actual_ranking(tmp_path):
    runtime = Runtime(
        Settings(
            data_dir=tmp_path,
            _env_file=None,
            tracerca_url="",
            model_provider="extractive",
            embedding_provider="tfidf",
            enable_mcp=False,
        )
    )

    async def discard(event, data):
        pass

    try:
        await runtime.start()
        reply = await runtime.chat(
            ChatRequest(message="如何导入AsyncSqliteSaver？", version="0.6.6"), discard
        )
        assert reply.status == "answered" and reply.citations
        trace = runtime.store.run(reply.run_id, reply.project_id)
        search = next(e["data"] for e in trace["events"] if e["name"] == "initial_search")
        assert search["chunk_ids"] == [c.chunk_id for c in reply.citations]
        assert search["explanations"][0]["arm_ranks"] and search["duration_ms"] >= 0
        assert all("?plain=1#L" in c.source_url for c in reply.citations)
        follow = await runtime.chat(
            ChatRequest(message="What if I switch that to async?", thread_id=reply.thread_id),
            discard,
        )
        trace = runtime.store.run(follow.run_id, follow.project_id)
        search = next(e["data"] for e in trace["events"] if e["name"] == "initial_search")
        assert search["query"].count("AsyncSqliteSaver") == 1
    finally:
        await runtime.close()
