"""Collect immutable Python LangGraph guides from the existing MIT docs pin.

The checked-in snapshots are sufficient for offline rebuilds. For an independent
upstream recheck, run this command with --fetch. No upstream code is executed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from relyassist.ingestion import build_chunks, sha256, verify_corpus  # noqa: E402
from relyassist.langgraph_docs import example_contexts, imports  # noqa: E402

PIN = "ba020fb8603ab6480628cad12ef7605a36f89f21"
REPO = "langchain-ai/docs"
SNAPSHOT = "langgraph-docs-" + PIN[:8]
URL = "https://github.com/" + REPO
TREE = ROOT / ".cache/docs1x/tree.git"
CORPUS = ROOT / "data/corpus"
PREFIX = "src/oss/langgraph/"
CHANGELOG = "src/oss/python/releases/changelog.mdx"
NAV = "src/docs.json"
EXTRAS = {
    "src/oss/python/migrate/langgraph-v1.mdx",
    "src/oss/python/migrate/langgraph-supervisor.mdx",
    "src/oss/python/releases/langgraph-v1.mdx",
}


def dump(path: Path, data):
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


def git(*args, data=None):
    return subprocess.check_output(
        ["git", "--git-dir=" + str(TREE), *args],
        env=dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0"),
        input=data,
        timeout=150,
    )


def fetch(ids):
    git(
        "-c",
        "protocol.version=2",
        "fetch",
        "--no-tags",
        "--depth=1",
        "--filter=blob:none",
        "--no-write-fetch-head",
        "--stdin",
        URL + ".git",
        data="".join(h + "\n" for h in ids).encode("ascii"),
    )


def blobs(tree, paths, online):
    ids = [tree[p] for p in sorted(paths)]
    if online:
        fetch(ids)
    out = git("cat-file", "--batch", data="".join(v + "\n" for v in ids).encode())
    result = {}
    for p in sorted(paths):
        head, out = out.split(b"\n", 1)
        if head.endswith(b"missing"):
            raise ValueError(f"Missing Git blob for {p}. Use --fetch.")
        digest, kind, size = head.split()
        value, out = out[: int(size)], out[int(size) + 1 :]
        actual = hashlib.sha1(b"blob " + size + b"\0" + value, usedforsecurity=False).hexdigest()
        if actual != tree[p] or digest.decode() != actual or kind != b"blob":
            raise ValueError(f"Unexpected Git object for {p}")
        result[p] = value.decode("utf-8").replace("\r\n", "\n")
    return result


def title(text):
    return re.search(r"^title: *(.+)$", text, re.M)[1].strip().strip('"').strip("'")


def collect(online):
    if online:
        if not TREE.exists():
            TREE.parent.mkdir(exist_ok=True, parents=True)
            subprocess.run(["git", "init", "--bare", str(TREE)], check=True)
        fetch([PIN])
    tree = {
        line.split("\t")[1]: line.split()[2]
        for line in git("ls-tree", "-r", PIN).decode().splitlines()
    }
    branch = sorted(p for p in tree if p.startswith(PREFIX) and p.endswith((".mdx", ".md")))
    skip = {PREFIX + "changelog-js.mdx", PREFIX + "changelog-py.mdx"}
    guides = set(branch) - skip
    raw = blobs(tree, guides | EXTRAS | {NAV, CHANGELOG, "LICENSE"}, online)
    if (
        raw.pop("LICENSE").strip()
        != (CORPUS / "licenses/docs-ba020fb8.txt").read_text("utf8").strip()
    ):
        raise ValueError("License differs from preserved upstream license")
    nav = json.loads(raw.pop(NAV))["navigation"]
    nav_pages = sorted(set(re.findall(r'"oss/python/langgraph/([^"]+)"', json.dumps(nav))))
    resolved = {Path(p).with_suffix("").as_posix().removeprefix(PREFIX) for p in guides}
    if set(nav_pages) - {"changelog-py"} - resolved:
        raise ValueError("Unresolved Python navigation entry")
    parents = defaultdict(list)
    contexts = {}
    referenced = set()
    for path, text in raw.items():
        for sample in imports(text).values():
            if not sample.endswith(("-js.mdx", "-prompt.mdx")):
                referenced.add(sample)
        for sample, heading in example_contexts(text).items():
            if not sample.endswith(("-js.mdx", "-prompt.mdx")):
                parents[sample].append(path)
                contexts.setdefault(sample, heading)
    raw.update(blobs(tree, parents.keys(), online))
    sources = []
    for path, text in sorted(raw.items()):
        if path in parents:
            parent = parents[path][0]
            readable = Path(path).stem.removeprefix("langgraph-").removesuffix("-py")
            name = title(raw[parent]) + " | " + readable.replace("-", " ")
            meta = {"parent_paths": parents[path], "parent_heading": contexts[path]}
        else:
            name = title(text)
            meta = {}
        local = f"raw/{SNAPSHOT}/{path}"
        dest = CORPUS / local
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8", newline="\n")
        sources.append(
            {
                "repo": REPO,
                "commit": PIN,
                "release_tag": None,
                "path": path,
                "title": name,
                "package": "langgraph",
                "version_scope": ">=1.0,<2",
                "snapshot_id": SNAPSHOT,
                "local_path": local,
                "sha256": sha256(text),
                "git_blob": tree[path],
                "source_url": f"{URL}/blob/{PIN}/{path}",
                "format": "langgraph-python-mdx-v1",
                "scope_basis": (
                    "Python 1.x guide, not an exact release. Narrowed at chunk level "
                    "for known feature requirements. Check the installed API before use."
                ),
                **meta,
            }
        )
    manifest_path = CORPUS / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    keep = [s for s in manifest["sources"] if s["snapshot_id"] != SNAPSHOT]
    manifest["sources"] = keep + sources
    dump(manifest_path, manifest)
    dump(
        CORPUS / "langgraph-inventory.json",
        {
            "commit": PIN,
            "tree": f"{URL}/tree/{PIN}/{PREFIX}",
            "navigation_blob": tree[NAV],
            "navigation": nav_pages,
            "directory": {p: tree[p] for p in branch},
            "guide_paths": sorted(guides),
            "extra_pages": sorted(EXTRAS),
            "redirects": {PREFIX + "changelog-py.mdx": CHANGELOG},
            "excluded": {PREFIX + "changelog-js.mdx": "JavaScript changelog redirect"},
            "not_rendered_imports": sorted(referenced - parents.keys()),
            "python_examples": sum(s.endswith("-py.mdx") for s in parents),
            "shared_components": sorted(s for s in parents if not s.endswith("-py.mdx")),
        },
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--fetch", action="store_true", help="Download the pinned official Git tree"
    )
    source.add_argument(
        "--cache", action="store_true", help="Read from previously fetched Git objects"
    )
    args = parser.parse_args()
    if args.fetch or args.cache:
        collect(args.fetch)
    chunks = build_chunks(CORPUS / "manifest.json")
    inventory = json.loads((CORPUS / "langgraph-inventory.json").read_text(encoding="utf-8"))
    indexed = {c.path for c in chunks if c.snapshot_id == SNAPSHOT}
    if set(inventory["guide_paths"]) - indexed:
        raise ValueError("At least one guide is missing from the index")
    print(verify_corpus(CORPUS), "LangGraph 1.x documents and samples:", len(indexed))


if __name__ == "__main__":
    main()
