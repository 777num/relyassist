"""Frozen-case retrieval, contract and episode checks; semantic review stays explicit."""

import csv
import hashlib
import json
import re
from datetime import UTC, datetime

from relyassist.config import ROOT, Settings
from relyassist.models import ChatRequest
from relyassist.runtime import Runtime


def retrieval_scores(hits, case):
    gold = {(case.get("snapshot_id"), path) for path in case.get("gold_paths", [])}
    if not gold:
        return None
    found = set()
    reciprocal = 0
    for rank, hit in enumerate(hits, 1):
        item = (hit.chunk.snapshot_id, hit.chunk.path)
        matched = next((g for g in gold if g[1] == item[1] and (not g[0] or g[0] == item[0])), None)
        if matched:
            found.add(matched)
            if not reciprocal:
                reciprocal = 1 / rank
    return {
        "document_recall_in_top5_chunks": len(found) / len(gold),
        "mrr_at5_chunks": reciprocal,
        "gold_documents": len(gold),
    }


def citation_check(response):
    registered = {c.id for c in response.citations}
    used = set(re.findall(r"\[(S\d+)\]", response.answer))
    return bool(used) and used.issubset(registered)


async def evaluate(
    settings: Settings, *, live: bool = False, limit: int | None = None, mode: str = "all"
) -> dict:
    path = ROOT / "data" / "eval" / "cases.jsonl"
    raw = path.read_text(encoding="utf-8")
    cases = [json.loads(line) for line in raw.splitlines() if line.strip()]
    if limit is not None:
        if limit < 1:
            raise ValueError("limit must be positive")
        cases = cases[:limit]
    if live and (settings.model_provider == "extractive" or not settings.api_key):
        raise ValueError("--live requires MODEL_PROVIDER=api and API_KEY in your local environment")
    output = settings.data_dir / "evaluation"
    output.mkdir(parents=True, exist_ok=True)
    effective = settings.model_copy(
        update={
            "data_dir": output / "runtime",
            "tracerca_url": "",
            **({} if live else {"model_provider": "extractive", "embedding_provider": "tfidf"}),
        }
    )
    runtime = Runtime(effective)
    rows, manual = [], []
    modes = ["bm25", "vector", "rrf", "hybrid"] if mode == "all" else [mode]

    async def discard(event, payload):
        pass

    try:
        await runtime.start()
        for case in cases:
            row = {
                "id": case["id"],
                "category": case["category"],
                "source_type": case.get("source_type"),
                "retrieval": {},
            }
            if not case.get("turns") and case.get("gold_paths"):
                for retrieval_mode in modes:
                    hits = await runtime.retriever.search(
                        case["query"],
                        package=case.get("package"),
                        version=case.get("version"),
                        top_k=5,
                        mode=retrieval_mode,
                    )
                    row["retrieval"][retrieval_mode] = {
                        **retrieval_scores(hits, case),
                        "chunk_ids": [h.chunk.id for h in hits],
                    }
            turns = case.get("turns") or [
                {
                    "message": case["query"],
                    "expected_status": case.get("expected_status", "answered"),
                }
            ]
            thread_id = None
            responses = []
            for turn in turns:
                response = await runtime.chat(
                    ChatRequest(
                        message=turn.get("message", turn.get("query", case["query"])),
                        thread_id=thread_id,
                        project_id="eval-" + case["id"],
                        package=turn.get("package", case.get("package")),
                        version=turn.get("version", case.get("version"))
                        if not thread_id
                        else turn.get("version"),
                        retrieval_mode="hybrid" if mode == "all" else mode,
                    ),
                    discard,
                )
                thread_id = response.thread_id
                expected = turn.get("expected_status", case.get("expected_status", "answered"))
                expected_version = turn.get("expected_version", turn.get("version"))
                responses.append(
                    {
                        "request": turn,
                        "response": response.model_dump(),
                        "status_matches": response.status == expected,
                        "version_matches": (response.environment.get("version") == expected_version)
                        if expected_version
                        else None,
                        "citation_ids_exist": citation_check(response)
                        if response.status == "answered"
                        else None,
                    }
                )
            row["turns"] = responses
            row["contract_checks_pass"] = all(
                r["status_matches"]
                and r["version_matches"] is not False
                and r["citation_ids_exist"] is not False
                for r in responses
            )
            rows.append(row)
            last = responses[-1]["response"]
            manual.append(
                {
                    "case_id": case["id"],
                    "query": case["query"],
                    "reference": case.get("reference", ""),
                    "answer": last["answer"],
                    "citations": json.dumps(last["citations"], ensure_ascii=False),
                    "correctness": "pending",
                    "citation_support": "pending",
                    "reviewer": "",
                    "notes": "AI-assisted authored labels; requires human semantic review",
                }
            )
        summary = {}
        for retrieval_mode in modes:
            measured = [
                r["retrieval"][retrieval_mode] for r in rows if retrieval_mode in r["retrieval"]
            ]
            summary[retrieval_mode] = {
                "n": len(measured),
                **{
                    metric: round(sum(r[metric] for r in measured) / len(measured), 4)
                    if measured
                    else None
                    for metric in ("document_recall_in_top5_chunks", "mrr_at5_chunks")
                },
            }
        report = {
            "created_at": datetime.now(UTC).isoformat(),
            "mode": "live" if live else "extractive",
            "model": settings.model if live else "extractive",
            "embedding_provider": effective.embedding_provider,
            "dataset_sha256": hashlib.sha256(raw.encode()).hexdigest(),
            "corpus": runtime.retriever.stats(),
            "n_cases": len(rows),
            "n_episodes": sum(bool(c.get("turns")) for c in cases),
            "contract_checks_passed": sum(r["contract_checks_pass"] for r in rows),
            "retrieval_metrics": summary,
            "semantic_review": "pending_human_review",
            "limitations": [
                "Contract checks are not answer correctness or semantic citation support.",
                "TF-IDF vector mode is lexical, not semantic embeddings.",
                "Self-authored cases are a development/acceptance set, not an unseen public benchmark.",
            ],
            "cases": rows,
        }
        (output / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        with (output / "manual-review.csv").open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=list(manual[0]) if manual else ["case_id"])
            writer.writeheader()
            writer.writerows(manual)
        lines = [
            "# 本地评测结果",
            "",
            f"模式：{report['mode']}；用例：{len(rows)}；"
            f"契约检查通过：{report['contract_checks_passed']}/{len(rows)}。",
            "",
            "契约检查不是答案正确率；语义支持和参考标签仍待人工审阅。",
            "",
            "| 检索模式 | 可答单轮题数 | 文档召回/前5片段 | MRR/前5片段 |",
            "|---|---:|---:|---:|",
        ]
        for name, values in summary.items():
            lines.append(
                f"| {name} | {values['n']} | {values['document_recall_in_top5_chunks']} | {values['mrr_at5_chunks']} |"
            )
        lines += [
            "",
            "逐题结果：report.json；人工审核表：manual-review.csv。",
            "离线 TF-IDF 是词项向量；未将其分数称为语义向量效果。",
        ]
        (output / "report.md").write_text("\n".join(lines), encoding="utf-8")
        print(
            json.dumps(
                {
                    "report": str(output / "report.json"),
                    "n_cases": len(rows),
                    "contract_checks_passed": report["contract_checks_passed"],
                    "retrieval_metrics": summary,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return report
    finally:
        await runtime.close()
