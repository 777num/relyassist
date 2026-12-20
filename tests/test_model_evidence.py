"""The model may only cite sources that fit in its evidence window."""

import pytest
from pydantic import ValidationError

from relyassist.config import Settings
from relyassist.excerpts import model_evidence


def item(n, text, kind="doc"):
    return {
        "id": f"S{n}",
        "title": "API reference",
        "package": "langgraph",
        "version_scope": "1.x",
        "source_url": f"https://example.org/{n}",
        "chunk_id": f"{kind}:{n}",
        "excerpt": text,
    }


def test_compact_window_keeps_the_matching_line_and_local_signature():
    text = "Other instructions.\n" * 60 + "Use get_stream_writer for progress.\n" + "Next.\n" * 80
    docs = [item(1, text), item(2, "signature " * 100, "mcp")]
    compact, visible = model_evidence(docs, "get_stream_writer", "compact", 24000)
    assert "get_stream_writer" in visible["S1"] and len(visible["S1"]) <= 600
    assert visible["S1"] in text and visible["S2"] == docs[1]["excerpt"]
    assert "https://" not in compact
    full, unchanged = model_evidence(docs, "get_stream_writer", "full", 24000)
    assert unchanged["S1"] == text and docs[0]["source_url"] in full


@pytest.mark.parametrize("mode", ["compact", "full"])
def test_budget_includes_metadata_and_separators(mode):
    docs = [item(1, "abc"), item(2, "defg"), item(3, "xyz")]
    pair, _ = model_evidence(docs[:2], "", mode, 500)
    text, visible = model_evidence(docs, "", mode, len(pair) - 2)
    assert text == pair[:-2]
    assert visible == {"S1": "abc", "S2": "de"}
    assert model_evidence(docs, "", mode, 1) == ("", {})
    assert model_evidence([item(1, "   ")], "", mode, 500) == ("", {})


def test_mode_is_explicit(monkeypatch):
    monkeypatch.delenv("RELYASSIST_EVIDENCE_MODE", raising=False)
    assert Settings(_env_file=None).evidence_mode == "full"
    monkeypatch.setenv("RELYASSIST_EVIDENCE_MODE", "compact")
    assert Settings(_env_file=None).evidence_mode == "compact"
    with pytest.raises(ValidationError):
        Settings(_env_file=None, evidence_mode="unknown")
    with pytest.raises(ValueError):
        model_evidence([], "", "full", 0)
