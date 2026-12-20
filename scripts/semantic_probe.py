"""Offline language probe. See docs/semantic-probe.md. No model downloads or project dependencies."""

import asyncio
import hashlib
import json
import re
import sys
from pathlib import Path
from statistics import mean
from time import perf_counter

from relyassist.retrieval import Retriever, applicable

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".cache/semantic-probe"
sys.path.insert(0, str(CACHE / "packages"))
import numpy as np  # noqa: E402
import onnxruntime as ort  # noqa: E402
from tokenizers import Tokenizer  # noqa: E402

MODEL = "Xenova/paraphrase-multilingual-MiniLM-L12-v2"
PIN = "2c4055b12046f11709e9df2c122e59ffbdc2f900"
CE = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
CE_PIN = "1427fd652930e4ba29e8149678df786c240d8825"
HASHES = {
    "ce-model_quint8_avx2.onnx": "6c2513767fb63d008a4377bef7a7a3555433d9436342bb53e35a3a72ffc52d4b",
    "ce-tokenizer.json": "62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626",
    "model_int8.onnx": "d6ea442ff6a891daefed7c83b2f596fc5dc66bf697e4d006236f64f34bbcf4c8",
    "tokenizer.json": "b60b6b43406a48bf3638526314f3d232d97058bc93472ff2de930d43686fa441",
}
TARGET = ROOT / "docs/evidence/semantic-probe.json"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def encode(session, batches):
    embeddings = []
    for start in range(0, len(batches), 16):
        batch = batches[start : start + 16]
        width = max(map(len, batch))
        ids = np.array([row + [1] * (width - len(row)) for row in batch], dtype=np.int64)
        mask = (ids != 1).astype(np.int64)
        hidden = session.run(
            None, {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
        )[0]
        pooled = (hidden * mask[:, :, None].astype(np.float32)).sum(axis=1)
        embeddings.append(pooled / np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-9))
    return np.concatenate(embeddings)


def summary(rows, mode):
    ranks = [row["ranks"][mode] for row in rows]
    return {
        "n": len(rows),
        "hits_at_1": ranks.count(1),
        "hits_at_5": sum(bool(r and r <= 5) for r in ranks),
        "hits_at_20": sum(bool(r) for r in ranks),
        "mrr_at_5": round(mean(1 / r if r and r <= 5 else 0 for r in ranks), 4),
    }


def cross_encode(session, tokenizer, docs, query, indices):
    scores = {}
    for start in range(0, len(indices), 8):
        batch = indices[start : start + 8]
        encoded = tokenizer.encode_batch(
            [(query, docs[i].title + "\n" + docs[i].heading + "\n" + docs[i].text) for i in batch]
        )
        scores.update(
            zip(
                batch,
                session.run(
                    None,
                    {
                        "input_ids": np.array([t.ids for t in encoded], dtype=np.int64),
                        "attention_mask": np.array(
                            [t.attention_mask for t in encoded], dtype=np.int64
                        ),
                    },
                )[0].reshape(-1),
                strict=True,
            )
        )
    return sorted(indices, key=lambda i: (-scores[i], docs[i].id))


async def main():
    for file, expected in HASHES.items():
        if digest(CACHE / file) != expected:
            raise ValueError(f"Artifact mismatch: {file}")
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    session = ort.InferenceSession(
        str(CACHE / "model_int8.onnx"), opts, providers=["CPUExecutionProvider"]
    )
    ce = ort.InferenceSession(
        str(CACHE / "ce-model_quint8_avx2.onnx"), opts, providers=["CPUExecutionProvider"]
    )
    tokenizer = Tokenizer.from_file(str(CACHE / "ce-tokenizer.json"))
    tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
    tokenizer.enable_truncation(max_length=256, strategy="only_second")
    tok = Tokenizer.from_file(str(CACHE / "tokenizer.json"))
    tok.no_padding()
    tok.no_truncation()

    def tokens(s):
        return tok.encode(s, add_special_tokens=False).ids

    cases = ROOT / "data/eval/langgraph1_holdout.jsonl"
    questions = [json.loads(line) for line in cases.read_text("utf8").splitlines() if line.strip()]
    retriever = Retriever(ROOT / "data/corpus", CACHE)
    versions = {q["version"] for q in questions}
    docs = [c for c in retriever.chunks if any(applicable(c, "langgraph", v) for v in versions)]
    id_index = {c.id: i for i, c in enumerate(docs)}
    t = perf_counter()
    slices, owners = [], []
    for i, c in enumerate(docs):
        prefix = tokens(c.title + "\n" + c.heading + "\n")[:30]
        body = tokens(c.text)
        width = 126 - len(prefix)
        for start in range(0, len(body), width):
            slices.append([0, *prefix, *body[start : start + width], 2])
            owners.append(i)
    print(f"{len(docs)} docs, {len(slices)} windows", flush=True)
    matrix = encode(session, slices)
    build_seconds = round(perf_counter() - t, 3)
    records = []
    for q in questions:
        query, version = q["query"], q["version"]
        t = perf_counter()
        lex = [
            id_index[h.chunk.id]
            for h in await retriever.search(query, "langgraph", version, top_k=20)
        ]
        lexical_ms = (perf_counter() - t) * 1000
        eligible = [i for i, c in enumerate(docs) if applicable(c, "langgraph", version)]
        t = perf_counter()
        query_vec = encode(session, [[0, *tokens(query)[:126], 2]])[0]
        score = np.full(len(docs), -np.inf, dtype=np.float32)
        np.maximum.at(score, owners, matrix @ query_vec)
        dense = sorted(eligible, key=lambda i: (-score[i], docs[i].id))[:20]
        dense_ms = (perf_counter() - t) * 1000
        fused = {}
        for arm in (lex, dense):
            for r, i in enumerate(arm, 1):
                fused[i] = fused.get(i, 0) + 1 / (60 + r)
        rrf = sorted(fused, key=lambda i: (-fused[i], docs[i].id))[:20]
        arms = {"lexical": lex, "semantic": dense, "rrf": rrf}
        ce_ms = {}
        for label, indices in (("lexical_ce", lex), ("rrf_ce", rrf)):
            t = perf_counter()
            arms[label] = cross_encode(ce, tokenizer, docs, query, indices)
            ce_ms[label] = round((perf_counter() - t) * 1000, 2)
        gold = {
            i
            for i in eligible
            if docs[i].path == q["path"]
            and docs[i].snapshot_id == "langgraph-docs-ba020fb8"
            and q["quote"] in docs[i].text
        }
        if not gold or any(set(idx) - set(eligible) for idx in arms.values()):
            raise ValueError(q["id"])
        records.append(
            {
                "id": q["id"],
                "lang": "zh" if re.search("[一-龥]", query) else "en",
                "version": version,
                "eligible": len(eligible),
                "ms": {"lexical": round(lexical_ms, 2), "semantic": round(dense_ms, 2), **ce_ms},
                "ranks": {
                    name: next((k for k, i in enumerate(idx, 1) if i in gold), None)
                    for name, idx in arms.items()
                },
                "top5": {name: [docs[i].id for i in idx[:5]] for name, idx in arms.items()},
            }
        )
    metrics = {}
    for lang in ("all", "zh", "en"):
        rows = [r for r in records if lang in ("all", r["lang"])]
        metrics[lang] = {m: summary(rows, m) for m in records[0]["ranks"]}
    result = {
        "model": MODEL,
        "commit": PIN,
        "ce": CE,
        "ce_commit": CE_PIN,
        "sha256": HASHES,
        "input_sha256": digest(cases),
        "index": retriever.stats()["fingerprint"],
        "windows": len(slices),
        "docs": len(docs),
        "build_seconds": build_seconds,
        "incompatible_results": 0,
        "metrics": metrics,
        "cases": records,
    }
    print(json.dumps(metrics), flush=True)
    TARGET.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
