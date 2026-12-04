import json
from pathlib import Path

import httpx
import pytest

from relyassist.ingestion import sha256
from relyassist.models import Chunk
from relyassist.retrieval import Retriever

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("mode", ["bm25", "vector", "hybrid"])
async def test_precise_identifier_and_version_isolation(tmp_path, mode):
    r = Retriever(ROOT / "data/corpus", tmp_path)
    hits = await r.search("AsyncSqliteSaver import async SQLite", "langgraph", "0.2.0", mode=mode)
    assert hits
    assert all(hit.chunk.version_scope == "==0.2.0" for hit in hits)
    assert any(hit.chunk.path == "libs/checkpoint-sqlite/README.md" for hit in hits)


async def test_unknown_versions_and_unversioned_docs_are_not_certified(tmp_path):
    r = Retriever(ROOT / "data/corpus", tmp_path)
    assert await r.search("SqliteSaver", "langgraph", "9.9.9") == []
    assert await r.search("tools", "langchain", "0.0.1") == []
    assert await r.search("SqliteSaver", None, "0.6.6") == []
    assert await r.search("SqliteSaver", "langgraph", ">=0.6") == []
    assert any(not row["applicability_known"] for row in r.list_versions("langchain"))


async def test_no_lexical_evidence_does_not_manufacture_results(tmp_path):
    r = Retriever(ROOT / "data/corpus", tmp_path)
    assert await r.search("量子蜜蜂火星天气预报", "langgraph", "0.6.6") == []
    assert await r.search("zxqvnonexistentidentifier987", "langgraph", "0.6.6") == []


async def test_chinese_terminology_is_transparent_lexical_expansion(tmp_path):
    r = Retriever(ROOT / "data/corpus", tmp_path)
    hits = await r.search("异步持久化检查点", "langgraph", "0.6.6")
    assert hits
    assert "not semantic" in r.stats()["vector_description"]


def save_chunk(root, text):
    root.mkdir(exist_ok=True)
    chunk = Chunk(
        id="one",
        title="Test",
        text=text,
        source_url="https://example.test/source",
        repo="test/repo",
        commit="a" * 40,
        path="test.md",
        package="test",
        version_scope="==1.0",
        snapshot_id="test-1",
        content_sha256=sha256(text),
    )
    (root / "chunks.jsonl").write_text(chunk.model_dump_json() + "\n", encoding="utf8")


async def test_corpus_reload_invalidates_lexical_index(tmp_path):
    corpus = tmp_path / "corpus"
    save_chunk(corpus, "frobnicator alpha")
    r = Retriever(corpus, tmp_path / "cache")
    assert await r.search("frobnicator")
    before = r.stats()["fingerprint"]
    save_chunk(corpus, "quux beta")
    assert await r.search("frobnicator") == []
    assert await r.search("quux")
    assert r.stats()["fingerprint"] != before


async def test_embedding_cache_includes_model_and_content(tmp_path, monkeypatch):
    corpus = tmp_path / "corpus"
    save_chunk(corpus, "frobnicator alpha")
    requests = []

    def respond(request):
        payload = json.loads(request.content)
        requests.append(payload)
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": i, "embedding": [1.0, float(len(text) % 3 + 1)]}
                    for i, text in enumerate(payload["input"])
                ]
            },
        )

    original = httpx.AsyncClient
    monkeypatch.setattr(
        "relyassist.retrieval.httpx.AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs),
    )
    r = Retriever(corpus, tmp_path / "cache", "api", "model-a", "https://embed.test/v1", "test-key")
    assert await r.search("frobnicator", mode="vector")
    count = len(requests)
    await r.search("frobnicator", mode="vector")
    assert len(requests) == count
    r.embedding_model = "model-b"
    await r.search("frobnicator", mode="vector")
    assert len(requests) > count
    count = len(requests)
    save_chunk(corpus, "frobnicator changed content")
    await r.search("frobnicator", mode="vector")
    assert len(requests) > count


async def test_api_failure_does_not_silently_change_embedding_backend(tmp_path, monkeypatch):
    corpus = tmp_path / "corpus"
    save_chunk(corpus, "frobnicator alpha")
    original = httpx.AsyncClient
    monkeypatch.setattr(
        "relyassist.retrieval.httpx.AsyncClient",
        lambda **kwargs: original(
            transport=httpx.MockTransport(lambda request: httpx.Response(503)), **kwargs
        ),
    )
    r = Retriever(corpus, tmp_path / "cache", "api", "model-a", "https://embed.test/v1", "test-key")
    with pytest.raises(httpx.HTTPStatusError):
        await r.search("frobnicator", mode="vector")
