"""Pin, inventory, line provenance, section compatibility and rebuild checks."""

import json
import re
from collections import Counter
from pathlib import Path

from relyassist.ingestion import anchor_sources, build_chunks, split_markdown
from relyassist.langgraph_docs import example_contexts, python_lines

ROOT = Path(__file__).resolve().parents[1] / "data/corpus"
PIN = "ba020fb8603ab6480628cad12ef7605a36f89f21"
SNAPSHOT = "langgraph-docs-ba020fb8"


def test_python_branch_balances_fences_and_keeps_original_line_offsets():
    text = "\n".join(
        [
            "import Example from '/snippets/foo-py.mdx';",
            "## Parent",
            ":::js",
            "~~~ts",
            "skip",
            "~~~",
            ":::",
            ":::python",
            "<Example />",
            "~~~python",
            "# a code comment",
            "kept",
            "~~~",
            ":::",
            "\x60\x60\x60typescript",
            "skip",
            "\x60\x60\x60",
            "next",
        ]
    )
    assert example_contexts(text) == {"src/snippets/foo-py.mdx": "Parent"}
    lines = python_lines(text).splitlines()
    assert len(text.splitlines()) == len(lines)
    assert "skip" not in lines
    assert lines[11] == "kept" and lines[17] == "next"


def test_offline_python_guide_coverage_and_reproducibility(tmp_path):
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    inventory = json.loads((ROOT / "langgraph-inventory.json").read_text(encoding="utf-8"))
    assert inventory["commit"] == PIN
    assert len(inventory["navigation"]) == 38
    paths = {s["path"]: s for s in manifest["sources"] if s["snapshot_id"] == SNAPSHOT}
    assert len(paths) == 214
    directory = inventory["directory"]
    assert len(directory) == 45
    guides = set(inventory["guide_paths"])
    assert guides == set(directory) - set(inventory["redirects"]) - set(inventory["excluded"])
    assert guides <= paths.keys()
    for item in inventory["navigation"]:
        base = f"src/oss/langgraph/{item}"
        assert any(
            inventory["redirects"].get(base + ext, base + ext) in paths for ext in (".md", ".mdx")
        )
    for path in guides:
        assert paths[path]["git_blob"] == directory[path]
    assert len([s for s in paths if s.endswith("-py.mdx")]) == inventory["python_examples"] == 163
    for source in paths.values():
        assert source["release_tag"] is None
        assert source["commit"] == PIN
        for parent in source.get("parent_paths", []):
            assert parent in paths
            raw = (ROOT / paths[parent]["local_path"]).read_text(encoding="utf-8")
            assert source["path"] in example_contexts(raw)
    output = tmp_path / "rebuilt.jsonl"
    chunks = build_chunks(ROOT / "manifest.json", output)
    assert output.read_text(encoding="utf-8") == (ROOT / "chunks.jsonl").read_text(encoding="utf-8")
    assert len([c for c in chunks if c.snapshot_id != SNAPSHOT]) == 371
    anchor_sources(ROOT, chunks)
    blocks = [c for c in chunks if c.snapshot_id == SNAPSHOT]
    assert Counter(c.path for c in blocks).keys() == paths.keys()
    assert len(blocks) == 771
    # Compare the same set of entry pages, with and without Python projection
    # and their imported samples. These are structural counts, not recall.
    plain = [
        body
        for path, source in paths.items()
        if not path.startswith("src/snippets/")
        for _, body in split_markdown((ROOT / source["local_path"]).read_text(encoding="utf-8"))
    ]

    def audit(bodies):
        return (
            len(bodies),
            sum(
                bool(
                    re.search(
                        r"^\s*\x60{3,}(?:js|javascript|typescript|ts|jsx|tsx|vue|svelte)\b",
                        b,
                        re.M | re.I,
                    )
                )
                for b in bodies
            ),
            sum("/snippets/" in b for b in bodies),
            sum(
                bool(re.search(r"^\s*\x60{3,}(?:python|py|pycon)\b", b, re.M | re.I))
                for b in bodies
            ),
        )

    assert audit(plain) == (757, 222, 26, 233)
    assert audit([c.text for c in blocks]) == (771, 0, 0, 382)
    raw_lines = {
        p: (ROOT / s["local_path"]).read_text(encoding="utf-8").splitlines()
        for p, s in paths.items()
    }
    for chunk in blocks:
        first, last = map(int, re.search(r"#L(\d+)-L(\d+)$", chunk.source_url).groups())
        raw = "\n".join(raw_lines[chunk.path][first - 1 : last])
        assert first > 0 and last >= first
        assert all(line in raw for line in chunk.text.splitlines() if line.strip())
        assert chunk.text.count("\x60\x60\x60") % 2 == 0
        assert not re.search(
            r"^\s*\x60{3,}(?:js|javascript|typescript|ts|jsx|tsx|vue|svelte)\b", chunk.text, re.M
        )
        assert "/snippets/" not in chunk.text
    scopes = {c.heading: c.version_scope for c in blocks}
    assert scopes["Set node timeouts"] == ">=1.2,<2"
    assert scopes["Define an interrupt response schema"] == ">=1.2.12,<2"
    assert scopes["Access server info inside a node"] == ">=1.1.5,<2"
    assert scopes["Add runtime configuration"] == ">=1.0,<2"
    assert any(
        c.heading == "Add runtime configuration"
        and "context_schema" in c.text
        and c.path.startswith("src/snippets/")
        for c in blocks
    )
