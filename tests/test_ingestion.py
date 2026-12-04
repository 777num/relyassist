import json
from pathlib import Path

import pytest

from relyassist.ingestion import build_chunks, sha256, split_markdown, verify_corpus

ROOT = Path(__file__).resolve().parents[1]


def test_split_preserves_fenced_code_and_heading():
    code = "```python\n" + "print('example')\n" * 30 + "```"
    parts = split_markdown("# Topic\n\nFirst paragraph.\n\n## Code\n\n" + code, max_chars=120)
    assert any(body == code for _, body in parts)
    assert parts[-1][0] == "Topic > Code"
    assert all(body.count("```") % 2 == 0 for _, body in parts)


def test_pinned_sources_and_chunk_checksums():
    result = verify_corpus(ROOT / "data" / "corpus")
    assert result["sources"] >= 15
    assert result["chunks"] >= 100


def test_source_tampering_stops_ingestion(tmp_path):
    (tmp_path / "source.md").write_text("# Changed\n\nTampered", encoding="utf8")
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "sources": [
                    {
                        "local_path": "source.md",
                        "sha256": sha256("original"),
                    }
                ]
            }
        ),
        encoding="utf8",
    )
    with pytest.raises(ValueError, match="checksum"):
        build_chunks(tmp_path / "manifest.json")


def test_manifest_cannot_escape_corpus(tmp_path):
    root = tmp_path / "corpus"
    root.mkdir()
    (root / "manifest.json").write_text(
        json.dumps(
            {
                "sources": [
                    {
                        "local_path": "../outside.md",
                        "sha256": "wrong",
                    }
                ]
            }
        ),
        encoding="utf8",
    )
    with pytest.raises(ValueError, match="outside"):
        build_chunks(root / "manifest.json")


def test_dataset_evidence_and_community_provenance():
    chunks = [
        json.loads(line)
        for line in (ROOT / "data/corpus/chunks.jsonl").read_text(encoding="utf8").splitlines()
    ]
    identities = {(c["snapshot_id"], c["path"]) for c in chunks}
    cases = [
        json.loads(line)
        for line in (ROOT / "data/eval/cases.jsonl").read_text(encoding="utf8").splitlines()
    ]
    assert 30 <= len(cases) <= 50
    assert len({case["id"] for case in cases}) == len(cases)
    for case in cases:
        for path in case["gold_paths"]:
            assert (case["snapshot_id"], path) in identities, case["id"]
        assert case["reference"]
        assert case["review_status"] == "needs_human_review"
    community = [case for case in cases if case["source_type"] == "community_adapted"]
    assert len({case["source_url"] for case in community}) >= 3
    assert all(
        "stackoverflow.com/questions/" in c["source_url"] or "/issues/" in c["source_url"]
        for c in community
    )
