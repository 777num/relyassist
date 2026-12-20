"""Version-scoped BM25, lexical TF-IDF or API vectors, RRF and passage reranking.

TF-IDF is an explicitly offline *lexical* baseline. It does not masquerade as a
semantic embedding model. No gold answers enter query expansion or retrieval.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import Counter, OrderedDict
from contextvars import ContextVar
from pathlib import Path
from typing import Any

import httpx
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version

from relyassist.ingestion import anchor_sources, sha256
from relyassist.lexical import LexicalIndex
from relyassist.models import Chunk, SearchHit
from relyassist.reranking import Passage, features, identifiers, rerank

STOP = set(
    "a an the is are was were to of for from on in and or with how what why do does can i it this that please me use using when as be at by my we you your".split()
)
# Transparent bilingual terminology expansion for the offline English corpus.
ALIASES = {
    "会话": "thread session conversation",
    "持久化": "persistence checkpoint",
    "检查点": "checkpoint checkpointer",
    "记忆": "memory",
    "异步": "async asynchronous",
    "流式": "stream streaming",
    "状态": "state",
    "工具": "tool tools",
    "线程": "thread",
    "恢复": "resume",
    "中断": "interrupt",
    "短期": "short term",
    "长期": "long term",
    "摘要": "summary summarize",
    "消息": "message messages",
    "删除": "delete remove",
    "存储": "store storage",
    "重试": "retry",
    "检索": "retrieval retrieve",
    "向量": "vector embedding",
    "节点": "node",
    "边": "edge",
    "并行": "parallel",
    "调用": "invoke",
    "配置": "config configurable",
    "数据库": "database",
    "重启": "restart persistence",
    "构建": "build compile",
    "循环": "cycle loop",
    "模式": "mode",
    "追加": "append add",
    "覆盖": "overwrite replace",
    "函数": "function",
    "保存": "save persist",
    "连接": "connection",
    "序列化": "serialization serializer",
    "输入": "input",
    "输出": "output",
    "上限": "limit recursion",
    "递归": "recursion",
    "人工": "human",
    "引用": "source reference",
}


# Extra *query-side* vocabulary for technical questions in Chinese. Source, path
# and heading remain separate from the verbatim text shown as evidence.
DEVELOPER_TERMS = {
    "子图": "subgraph subgraphs",
    "父图": "parent graph",
    "分支": "branch fork",
    "回放": "replay",
    "回溯": "time travel",
    "时间旅行": "time travel",
    "快照": "snapshot",
    "上下文": "context runtime",
    "并发": "concurrent parallel",
    "合并": "merge reducer",
    "条件": "conditional",
    "路由": "routing route",
    "批量": "batch",
    "可视化": "visualize visualization",
    "画图": "draw diagram",
    "超时": "timeout",
    "容错": "fault tolerance",
    "调试": "debug",
    "测试": "test testing",
    "部署": "deploy deployment",
    "环境变量": "environment variable",
    "项目结构": "application structure",
    "本地服务": "local server",
    "恢复执行": "resume interrupt",
    "断点": "breakpoints",
    "暂停": "pause interrupt",
    "审批": "approval",
    "跨会话": "cross thread long term",
    "工具调用": "tool calls",
    "模型": "model llm",
    "节点返回": "node return",
    "更新": "update",
    "命名空间": "namespace",
    "持久执行": "durable execution",
    "令牌": "tokens",
    "增量": "updates delta",
    "追踪": "trace tracing",
    "迁移": "migration migrate",
    "报错": "error",
}


def tokenize(text: str, *, expand: bool = False) -> list[str]:
    if expand:
        text += " " + " ".join(value for key, value in ALIASES.items() if key in text)
    tokens = []
    for term in re.findall(r"[A-Za-z][A-Za-z0-9_]*|[\u4e00-\u9fff]{2,}", text):
        lowered = term.lower()
        if lowered not in STOP:
            tokens.append(lowered)
        for part in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?=[A-Z]|$)", term.replace("_", " ")):
            if part.lower() not in STOP and part.lower() != lowered:
                tokens.append(part.lower())
    return tokens


def _canonical(package: str) -> str:
    return package.strip().lower().replace("_", "-")


def applicable(chunk: Chunk, package: str | None, version: str | None) -> bool:
    if package and _canonical(chunk.package) != _canonical(package):
        return False
    if version:
        # A package name is required to interpret a package version safely.
        if not package or not chunk.version_scope:
            return False
        try:
            return Version(version) in SpecifierSet(chunk.version_scope)
        except (InvalidVersion, InvalidSpecifier):
            return False
    return True


class Retriever:
    def __init__(
        self,
        corpus_dir: Path,
        cache_dir: Path,
        embedding_provider: str = "tfidf",
        embedding_model: str = "",
        embedding_base_url: str = "",
        embedding_api_key: str = "",
        *,
        ranking: str = "context",
    ):
        if embedding_provider not in {"tfidf", "api"}:
            raise ValueError("embedding_provider must be tfidf or api")
        if ranking not in {"global", "scoped", "context"}:
            raise ValueError("Unknown lexical ranking policy")
        self.ranking = ranking
        self._stamp = None
        self.corpus_dir = Path(corpus_dir)
        self.cache_dir = Path(cache_dir)
        self.embedding_provider = embedding_provider
        self.embedding_model = embedding_model
        self.embedding_base_url = embedding_base_url.rstrip("/")
        self._api_key = embedding_api_key
        self._usage: ContextVar[dict[str, Any] | None] = ContextVar("embedding_usage", default=None)
        self.chunks: list[Chunk] = []
        self._fingerprint = ""
        self._load()

    @property
    def last_usage(self) -> dict[str, Any]:
        """Per-task usage; simultaneous conversations must not overwrite each other."""
        return self._usage.get() or {}

    @last_usage.setter
    def last_usage(self, value: dict[str, Any]) -> None:
        self._usage.set(value)

    def _load(self) -> None:
        path = self.corpus_dir / "chunks.jsonl"
        try:
            stat = path.stat()
            stamp = stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns
        except FileNotFoundError:
            stamp = ()
        if stamp == self._stamp:
            return
        contents = path.read_text(encoding="utf-8") if stamp else ""
        fingerprint = sha256(contents)
        if fingerprint == self._fingerprint:
            self._stamp = stamp
            return
        chunks = [Chunk.model_validate_json(line) for line in contents.splitlines() if line.strip()]
        if len({chunk.id for chunk in chunks}) != len(chunks):
            raise ValueError("Duplicate chunk identity in corpus")
        for chunk in chunks:
            if chunk.content_sha256 and sha256(chunk.text) != chunk.content_sha256:
                raise ValueError(f"Corrupted chunk: {chunk.id}")
        anchor_sources(self.corpus_dir, chunks)
        self.chunks = chunks
        self._fingerprint = fingerprint
        self._stamp = stamp
        self._partitions: OrderedDict[tuple, LexicalIndex] = OrderedDict()
        self._terms, self._passages = [], []
        for c in chunks:
            label = c.heading
            if self.ranking == "context":
                # Page and section stay attached to fragments, especially standalone code examples.
                label = f"{c.title} {label} {Path(c.path).stem.replace('-', ' ')}"
            terms = Counter(tokenize(f"{c.title} {c.heading} {c.text}"))
            self._terms.append(terms)
            self._passages.append(
                Passage(features(terms), features(tokenize(label)), identifiers(c.text))
            )

    def _lexical(self, terms, indices, mode):
        # Do not key by arbitrary user version strings. Versions sharing the same
        # eligible population also share postings, including ranges with floors.
        key = tuple(indices) if self.ranking != "global" else tuple(range(len(self.chunks)))
        if key not in self._partitions:
            if len(self._partitions) >= 8:
                self._partitions.popitem(last=False)
            self._partitions[key] = LexicalIndex(self._terms, list(key))
        self._partitions.move_to_end(key)
        bm, vector = self._partitions[key].score(
            terms,
            bm25=mode != "vector",
            vector=mode != "bm25" and self.embedding_provider == "tfidf",
        )
        if self.ranking == "global":
            allowed = set(indices)
            bm = {i: v for i, v in bm.items() if i in allowed}
            vector = {i: v for i, v in vector.items() if i in allowed}
        return bm, vector

    def stats(self) -> dict[str, Any]:
        self._load()
        return {
            "chunks": len(self.chunks),
            "sources": len({(c.snapshot_id, c.path) for c in self.chunks}),
            "fingerprint": self._fingerprint,
            "embedding_provider": self.embedding_provider,
            "vector_description": (
                "Offline lexical TF-IDF (not semantic embeddings)"
                if self.embedding_provider == "tfidf"
                else f"API embeddings: {self.embedding_model}"
            ),
            "versions": self.list_versions(),
        }

    def list_versions(self, package: str | None = None) -> list[dict[str, Any]]:
        self._load()
        groups: dict[tuple[str, str, str], int] = Counter()
        for chunk in self.chunks:
            if not package or _canonical(chunk.package) == _canonical(package):
                groups[(chunk.package, chunk.version_scope, chunk.snapshot_id)] += 1
        return [
            {
                "package": p,
                "version_scope": version,
                "snapshot_id": snapshot,
                "chunks": count,
                "applicability_known": bool(version),
            }
            for (p, version, snapshot), count in sorted(groups.items())
        ]

    def _cache_key(self, text: str) -> str:
        return sha256(json.dumps([self.embedding_base_url, self.embedding_model, text]))

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        if not self._api_key or not self.embedding_base_url or not self.embedding_model:
            raise ValueError("API embedding requires endpoint, model and credentials")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.cache_dir / "embeddings.sqlite3") as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            keys = [self._cache_key(text) for text in texts]
            vectors = {}
            missing = []
            for i, key in enumerate(keys):
                row = db.execute("SELECT value FROM vectors WHERE key=?", (key,)).fetchone()
                if row:
                    vectors[i] = json.loads(row[0])
                    self.last_usage["embedding_cache_hits"] += 1
                else:
                    missing.append(i)
            async with httpx.AsyncClient(timeout=60) as client:
                for offset in range(0, len(missing), 24):
                    batch = missing[offset : offset + 24]
                    response = await client.post(
                        self.embedding_base_url + "/embeddings",
                        headers={"Authorization": f"Bearer {self._api_key}"},
                        json={"model": self.embedding_model, "input": [texts[i] for i in batch]},
                    )
                    response.raise_for_status()
                    payload = response.json()
                    self.last_usage["embedding_api_calls"] += 1
                    self.last_usage["embedding_input_tokens"] += payload.get("usage", {}).get(
                        "prompt_tokens", 0
                    )
                    entries = sorted(payload["data"], key=lambda item: item["index"])
                    if len(entries) != len(batch):
                        raise ValueError("Embedding API returned the wrong number of vectors")
                    if [entry["index"] for entry in entries] != list(range(len(batch))):
                        raise ValueError("Embedding API returned invalid vector indices")
                    for i, entry in zip(batch, entries, strict=True):
                        vector = entry["embedding"]
                        if not vector or not all(
                            isinstance(x, (int, float)) and math.isfinite(x) for x in vector
                        ):
                            raise ValueError("Embedding API returned an invalid vector")
                        vectors[i] = vector
                        db.execute(
                            "INSERT OR REPLACE INTO vectors VALUES (?, ?)",
                            (keys[i], json.dumps(vector)),
                        )
                    db.commit()
            ordered = [vectors[i] for i in range(len(texts))]
        if len({len(v) for v in ordered}) > 1:
            raise ValueError("Embedding dimension changed; choose a new model identity/cache")
        return ordered

    async def search(
        self,
        query: str,
        package: str | None = None,
        version: str | None = None,
        top_k: int = 5,
        mode: str = "hybrid",
    ) -> list[SearchHit]:
        if mode not in {"bm25", "vector", "rrf", "rerank", "hybrid"}:
            raise ValueError("Unknown retrieval mode")
        if not 1 <= top_k <= 50:
            raise ValueError("top_k must be between 1 and 50")
        self._load()
        self.last_usage = {
            "embedding_provider": self.embedding_provider,
            "embedding_api_calls": 0,
            "embedding_input_tokens": 0,
            "embedding_cache_hits": 0,
        }
        terms = tokenize(query, expand=True)
        if self.ranking == "context":
            extra = " ".join(v for k, v in DEVELOPER_TERMS.items() if k in query)
            terms.extend(tokenize(extra))
        if not terms:
            return []
        allowed = {}
        indices = []
        for i, chunk in enumerate(self.chunks):
            scope = (chunk.package, chunk.version_scope)
            if scope not in allowed:
                allowed[scope] = applicable(chunk, package, version)
            if allowed[scope]:
                indices.append(i)
        if not indices:
            return []
        lexical, vector = self._lexical(terms, indices, mode)
        if mode != "bm25" and self.embedding_provider == "api":
            fingerprint = self._fingerprint
            embedded = await self._embed([query] + [self.chunks[i].text for i in indices])
            if fingerprint != self._fingerprint:
                raise RuntimeError("Corpus changed during embedding. Retry the search.")
            q, *docs = embedded
            qnorm = math.sqrt(sum(x * x for x in q))
            for i, values in zip(indices, docs, strict=True):
                norm = qnorm * math.sqrt(sum(x * x for x in values))
                score = sum(a * b for a, b in zip(q, values, strict=True)) / norm if norm else 0
                if score > 0:
                    vector[i] = score
        if mode == "bm25":
            scores = lexical
        elif mode == "vector":
            scores = vector
        else:
            scores = Counter()
            ranks = {}
            for name, arm in (("bm25", lexical), ("vector", vector)):
                # Rank fusion: never compare cosine and BM25's incomparable raw scores.
                ordered = sorted(arm, key=lambda i: (-arm[i], self.chunks[i].id))[:50]
                for rank, i in enumerate(ordered, 1):
                    scores[i] += 1 / (60 + rank)
                    ranks.setdefault(i, {})[name] = rank
            fused = sorted(scores, key=lambda i: (-scores[i], self.chunks[i].id))
            if mode == "rrf":
                ranked = [(i, scores[i], {"rrf_rank": n}) for n, i in enumerate(fused[:top_k], 1)]
            else:
                ranked = rerank(
                    query,
                    terms,
                    self.chunks,
                    self._passages,
                    fused,
                    top_k,
                    diversify=mode == "hybrid",
                )
            return [
                SearchHit(
                    chunk=self.chunks[i],
                    score=score,
                    rank=rank,
                    method=mode,
                    explanation={
                        "arm_ranks": ranks[i],
                        "rrf": scores[i],
                        "ranking": self.ranking,
                        **details,
                    },
                )
                for rank, (i, score, details) in enumerate(ranked, 1)
            ]
        ordered = sorted(scores, key=lambda i: (-scores[i], self.chunks[i].id))[:top_k]
        return [
            SearchHit(chunk=self.chunks[i], score=scores[i], rank=rank, method=mode)
            for rank, i in enumerate(ordered, 1)
        ]
