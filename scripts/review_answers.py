"""Verify the frozen evidence windows and join the blind ratings without model calls."""

import argparse
import hashlib
import json
import random
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from paired_answers import BUDGET, CASES, DATA, SUFFIX, digest, summarize

from relyassist.config import ROOT
from relyassist.excerpts import make_citation, model_evidence
from relyassist.retrieval import Retriever

EVIDENCE = ROOT / "docs/evidence"
MODES = {"full": "完整", "compact": "精简", "fusion": "融合"}
DEST = ROOT / "docs/answer-cases.md"


def read(name):
    return json.loads((EVIDENCE / (name + ".json")).read_text("utf8"))


def blind_key():
    rng = random.Random(12017)
    result = {}
    for question in CASES:
        order = list(MODES)
        rng.shuffle(order)
        for letter, mode in zip("ABC", order, strict=True):
            result[question["id"] + letter] = mode
    return result


def verify_row(case, row, rank, chunks):
    query, mode = case["query"], row["mode"]
    variant = "rrf" if mode == "fusion" else "lexical"
    assert row["query"] == query + SUFFIX and row["version"] == case["version"]
    assert row["model"] == "deepseek-flash" and row["chunk_ids"] == rank["top5"][variant]
    cites = [
        make_citation(chunks[k].model_dump(), n, query).model_dump()
        for n, k in enumerate(row["chunk_ids"], 1)
    ]
    view, visible = model_evidence(cites, query, "compact" if mode == "compact" else "full", BUDGET)
    assert digest(view) == row["context_sha256"] and len(view) == row["context_chars"]
    wanted = {
        c["id"]
        for c in cites
        if ":" + case["path"] + ":" in c["chunk_id"] and case["quote"] in visible.get(c["id"], "")
    }
    cited = set(re.findall(r"\[(S\d+)\]", row["answer"]))
    assert sorted(cited) == row["observed_ids"]
    assert (bool(cited) and cited <= visible.keys()) == row["ids_valid"]
    assert bool(wanted) == row["reference_in_context"]
    assert bool(cited & wanted) == row["uses_reference_citation"]
    pos = rank["ranks"][variant]
    return {
        **row,
        "top5": pos is not None and pos <= 5,
        "refs": " · ".join(f"[{c['id']}]({c['source_url']})" for c in cites if c["id"] in cited)
        or "未引用",
    }


def verify():
    probe = read("semantic-probe")
    assert hashlib.sha256(DATA.read_bytes()).hexdigest() == probe["input_sha256"]
    ranks = {c["id"]: c for c in probe["cases"]}
    with TemporaryDirectory() as tmp:
        retriever = Retriever(ROOT / "data/corpus", Path(tmp))
        assert retriever.stats()["fingerprint"] == probe["index"]
        chunks = {c.id: c for c in retriever.chunks}
    rows = {}
    for group in ["answers-paired", "answers-fusion"]:
        d = read(group)
        assert digest(DATA.read_text("utf8")) == d["dataset_sha256"]
        assert summarize(d["rows"]) == d["summary"]
        for r in d["rows"]:
            assert r["corpus"] == probe["index"]
            k = (r["id"], r["mode"])
            assert k not in rows
            rows[k] = r
    mapping = blind_key()
    reviews = read("answers-review")
    ratings = {(r["key"][:-1], mapping[r["key"]]): r for r in reviews}
    assert len(ratings) == len(reviews) == len(rows) == len(mapping) == 42
    out = []
    for case in CASES:
        for mode in MODES:
            pair = case["id"], mode
            item = verify_row(case, rows[pair], ranks[case["id"]], chunks)
            out.append({**item, **ratings[pair]})
    return out


def generate(items):
    doc = [
        "# 逐题核查模型回答",
        "",
        "[实验设计与结论](answer-evaluation.md) · [盲评记录](evidence/answers-review.json) · [分组对照](evidence/answers-key.json)",
        "",
        "每题显示三次独立生成的原回答。S 编号只在该条回答中有效。点击编号可看固定快照，评审依据是当轮送入模型的摘录。表中前三列按指定原文计数，后两列由 AI 盲评，只核对核心方法。",
        "",
        "| 组别 | 前五命中 | 进入上下文 | 引用了目标片段 | 核心方法可用 | 引用直接支持核心方法 | 平均输入 tokens | 首字中位 ms | 整轮中位 ms |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for mode, name in MODES.items():
        group = [x for x in items if x["mode"] == mode]
        summary = summarize(group)[mode]
        counts = [
            str(sum(r[k] for r in group)) + "/" + str(len(group))
            for k in (
                "top5",
                "reference_in_context",
                "uses_reference_citation",
                "correct",
                "supported",
            )
        ]
        timings = [
            str(summary[k]["median"]) if mode != "fusion" else "回放"
            for k in ("ttft_ms", "duration_ms")
        ]
        doc.append(
            "| "
            + " | ".join([name, *counts, str(summary["input_tokens"]["mean"]), *timings])
            + " |"
        )
    for case in CASES:
        doc.extend(["", f"## {case['id']}　LangGraph {case['version']}", "", case["query"], ""])
        for row in items:
            if row["id"] != case["id"]:
                continue
            label = "引用支持" if row["supported"] else "缺直接引用" if row["correct"] else "未解决"
            timing = (
                "预计算排序回放"
                if row["mode"] == "fusion"
                else f"首字 {row['ttft_ms']} ms · 整轮 {row['duration_ms']} ms"
            )
            doc.extend(
                [
                    f"### {MODES[row['mode']]} · {row['key']} · {label}",
                    "",
                    f"输入 {row['input_tokens']} tokens · {timing}",
                    "",
                    *["> " + line for line in row["answer"].splitlines()],
                    "",
                    f"**评审**　{row['note']}",
                    "",
                    f"**引用原文**　{row['refs']}",
                    "",
                ]
            )
    return "\n".join(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write", action="store_true", help="Regenerate the reviewed cases and key."
    )
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("Verification requires Python assertions.")
    report = generate(verify())
    keyfile = EVIDENCE / "answers-key.json"
    if args.write:
        keyfile.write_text(json.dumps(blind_key(), indent=2) + "\n", "utf8")
        DEST.write_text(report, "utf8")
    assert read("answers-key") == blind_key()
    assert DEST.read_text("utf8") == report
    print("\n".join(report.splitlines()[6:11]))
