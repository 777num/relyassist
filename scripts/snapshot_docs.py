"""Download the explicitly selected, pinned official documentation snapshots.

Run from the project root: python scripts/snapshot_docs.py
No model calls. Raw source and upstream licenses are retained. Rebuilding verifies
hashes; it does not silently update these pins to whatever main means today.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from relyassist.ingestion import build_chunks, verify_corpus  # noqa: E402

OLD = "172b4af6ed088c74f9a53346e9b8017270cc85c0"
NEW = "a692e24a58cd120c27ae3f741f1c2c32efa4d4d2"
DOCS = "ba020fb8603ab6480628cad12ef7605a36f89f21"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--refresh", action="store_true", help="Download the same pinned files again"
    )
    args = parser.parse_args()
    target = ROOT / "data" / "corpus"
    if (target / "manifest.json").exists() and not args.refresh:
        summary = verify_corpus(target)
        chunks = build_chunks(target / "manifest.json")
        print(
            f"Verified {summary['sources']} pinned source files; rebuilt {len(chunks)} chunks (offline)."
        )
        return
    sources = []
    specs = [
        (
            "langchain-ai/langgraph",
            OLD,
            "0.2.0",
            "langgraph",
            [
                ("docs/docs/concepts/low_level.md", "LangGraph low-level concepts"),
                ("docs/docs/reference/checkpoints.md", "Checkpoint reference"),
                ("libs/checkpoint/README.md", "Checkpoint protocol"),
                ("libs/checkpoint-sqlite/README.md", "SQLite checkpoint saver"),
                ("libs/checkpoint-postgres/README.md", "Postgres checkpoint saver"),
                ("libs/langgraph/README.md", "LangGraph overview"),
            ],
        ),
        (
            "langchain-ai/langgraph",
            NEW,
            "0.6.6",
            "langgraph",
            [
                ("docs/docs/concepts/low_level.md", "LangGraph low-level concepts"),
                ("docs/docs/concepts/persistence.md", "LangGraph persistence"),
                ("docs/docs/concepts/memory.md", "LangGraph memory"),
                ("docs/docs/concepts/streaming.md", "LangGraph streaming"),
                ("docs/docs/concepts/human_in_the_loop.md", "Human in the loop"),
                ("docs/docs/how-tos/memory/add-memory.md", "Add and manage memory"),
                ("docs/docs/how-tos/streaming.md", "Streaming how-to"),
                ("libs/checkpoint/README.md", "Checkpoint protocol"),
                ("libs/checkpoint-sqlite/README.md", "SQLite checkpoint saver"),
                ("libs/checkpoint-postgres/README.md", "Postgres checkpoint saver"),
            ],
        ),
        (
            "langchain-ai/docs",
            DOCS,
            "",
            "langchain",
            [
                ("src/oss/langchain/overview.mdx", "LangChain overview"),
                ("src/oss/langchain/agents.mdx", "LangChain agents"),
                ("src/oss/langchain/short-term-memory.mdx", "LangChain short-term memory"),
                ("src/oss/langchain/tools.mdx", "LangChain tools"),
            ],
        ),
    ]
    for repo, commit, version, package, docs in specs:
        snapshot = f"{package}-{version or 'docs-' + commit[:8]}"
        for path, title in docs:
            raw = f"https://raw.githubusercontent.com/{repo}/{commit}/{path}"
            with urllib.request.urlopen(raw, timeout=40) as response:
                text = response.read().decode("utf-8").replace("\r\n", "\n")
            local = Path("raw") / snapshot / path
            (target / local).parent.mkdir(parents=True, exist_ok=True)
            (target / local).write_text(text, encoding="utf-8")
            sources.append(
                {
                    "repo": repo,
                    "commit": commit,
                    "release_tag": version or None,
                    "path": path,
                    "title": title,
                    "package": package,
                    "version_scope": f"=={version}" if version else "",
                    "snapshot_id": snapshot,
                    "local_path": local.as_posix(),
                    "sha256": hashlib.sha256(text.encode()).hexdigest(),
                    "source_url": f"https://github.com/{repo}/blob/{commit}/{path}",
                    "scope_basis": (
                        "Documentation shipped in this exact core release tree; does not assert "
                        "the separately versioned checkpoint package has this version."
                        if version
                        else "Current documentation snapshot; package applicability unknown."
                    ),
                }
            )
        license_path = "LICENSE" if repo.endswith("langgraph") else "LICENSE"
        try:
            with urllib.request.urlopen(
                f"https://raw.githubusercontent.com/{repo}/{commit}/{license_path}", timeout=30
            ) as response:
                license_text = response.read().decode()
            destination = target / "licenses" / f"{repo.split('/')[-1]}-{commit[:8]}.txt"
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(license_text, encoding="utf-8")
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"Cannot preserve upstream license for {repo}: {exc}") from exc
    # Preserve any independently collected sources, including the Python 1.x
    # guides. The legacy refresh used to silently replace the entire manifest.
    manifest_path = target / "manifest.json"
    if manifest_path.exists():
        existing = json.loads(manifest_path.read_text(encoding="utf-8"))["sources"]
        by_key = {(s["snapshot_id"], s["path"]): s for s in sources}
        for entry in existing:
            key = (entry["snapshot_id"], entry["path"])
            if key in by_key:
                if by_key[key]["sha256"] != entry["sha256"]:
                    raise ValueError(f"Original source pin changed: {entry['path']}")
                by_key[key].update(entry)
            else:
                sources.append(entry)
    manifest_path.write_text(
        json.dumps({"schema_version": "1.0", "sources": sources}, ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )
    from snapshot_langgraph import collect

    collect(online=True)
    chunks = build_chunks(target / "manifest.json")
    sources = json.loads(manifest_path.read_text(encoding="utf-8"))["sources"]
    print(f"Pinned {len(sources)} source files; built {len(chunks)} chunks.")


if __name__ == "__main__":
    main()
