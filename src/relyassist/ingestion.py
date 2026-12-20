"""Reproducible Markdown ingestion with immutable source identities."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from relyassist.langgraph_docs import changelog_lines, python_lines, scope
from relyassist.models import Chunk


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def split_markdown(text: str, max_chars: int = 2400) -> list[tuple[str, str]]:
    return [(heading, body) for heading, body, _, _ in _sections(text, max_chars)]


def _sections(
    text: str, max_chars: int = 2400, *, mdx: bool = False
) -> list[tuple[str, str, int, int]]:
    """Split on paragraphs/headings; keep fenced examples intact, even when long.

    Heading context is stored separately. No byte slicing through code fences and no
    duplicated overlap that can falsely increase document-level recall.
    """
    if max_chars < 100:
        raise ValueError("max_chars must be at least 100")
    text = text.replace("\r\n", "\n")
    front = re.match(r"\A---\n.*?\n---\n", text, flags=re.S)
    offset = front[0].count("\n") if front else 0
    heading = "Introduction"
    headings: list[str] = []
    levels: dict[int, str] = {}
    result: list[tuple[str, str, int, int]] = []
    buffer: list[str] = []
    lines: list[int] = []
    paragraph: list[str] = []
    positions: list[int] = []
    fence: str | None = None

    def flush_buffer() -> None:
        if buffer:
            value = "\n\n".join(buffer).strip()
            if value:
                result.append((heading, value, lines[0], lines[-1]))
            buffer.clear()
            lines.clear()

    def flush_paragraph() -> None:
        if paragraph:
            value = "\n".join(paragraph).strip()
            paragraph.clear()
            if buffer and sum(len(x) for x in buffer) + len(value) > max_chars:
                flush_buffer()
            if value:
                buffer.append(value)
                lines.extend(positions)
            positions.clear()

    for number, line in enumerate(text.splitlines()[offset:], offset + 1):
        stripped = line.lstrip()
        marker = re.match(r"(`{3,}|~{3,})", stripped)
        if marker:
            if fence is None:
                flush_paragraph()
                fence = marker.group(1)[0]
            elif marker.group(1)[0] == fence:
                paragraph.append(line)
                positions.append(number)
                fence = None
                flush_paragraph()
                continue
        match = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line) if fence is None else None
        if match:
            flush_paragraph()
            flush_buffer()
            level = len(match.group(1))
            if mdx:
                levels = {k: v for k, v in levels.items() if k < level}
                levels[level] = match.group(2)
                headings = list(levels.values())
            else:
                headings = headings[: level - 1] + [match.group(2)]
            heading = " > ".join(headings)
        elif not line.strip() and fence is None:
            flush_paragraph()
        else:
            paragraph.append(line)
            positions.append(number)
    flush_paragraph()
    flush_buffer()
    return result


def _source_sections(source: dict, text: str):
    mdx = source.get("format") == "langgraph-python-mdx-v1"
    if mdx and source["path"] == "src/oss/python/releases/changelog.mdx":
        text = changelog_lines(text)
    for heading, body, start, end in _sections(python_lines(text) if mdx else text, mdx=mdx):
        yield source.get("parent_heading") or heading, body, start, end


def anchor_sources(corpus_dir: Path, chunks: list[Chunk]) -> None:
    """Bind immutable chunks to GitHub line ranges without changing stored IDs or text."""
    root = corpus_dir.resolve()
    manifest = root / "manifest.json"
    if not manifest.exists():  # Custom indexes can have just chunks.jsonl.
        return
    indexed = {chunk.id: chunk for chunk in chunks}
    for source in json.loads(manifest.read_text(encoding="utf-8"))["sources"]:
        path = (root / source["local_path"]).resolve()
        if not path.is_relative_to(root):
            raise ValueError("Source file is outside the corpus directory")
        text = path.read_text(encoding="utf-8")
        if sha256(text) != source["sha256"]:
            raise ValueError(f"Source checksum mismatch: {source['local_path']}")
        for ordinal, (heading, body, start, end) in enumerate(_source_sections(source, text)):
            key = f"{source['snapshot_id']}:{source['path']}:{ordinal}:{sha256(body)[:12]}"
            chunk = indexed.pop(key, None)
            if not chunk:
                continue
            if (
                chunk.text != body
                or chunk.heading != heading
                or chunk.version_scope != scope(source, heading, body)
                or any(
                    getattr(chunk, field) != source.get(field, "")
                    for field in (
                        "snapshot_id",
                        "commit",
                        "repo",
                        "path",
                        "source_url",
                        "package",
                    )
                )
            ):
                raise ValueError(f"Chunk does not match the source: {key}")
            if chunk.source_url.startswith("https://github.com/"):
                chunk.source_url += f"?plain=1#L{start}-L{end}"
    if indexed:
        raise ValueError(f"Unverified source for chunk: {next(iter(indexed))}")


def build_chunks(manifest_path: Path, output: Path | None = None) -> list[Chunk]:
    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    chunks: list[Chunk] = []
    seen: set[str] = set()
    for source in manifest["sources"]:
        relative = Path(source["local_path"])
        root = manifest_path.parent.resolve()
        path = (root / relative).resolve()
        if not path.is_relative_to(root):
            raise ValueError("Source file is outside the corpus directory")
        text = path.read_text(encoding="utf-8")
        if sha256(text) != source["sha256"]:
            raise ValueError(f"Source checksum mismatch: {relative}")
        for ordinal, (heading, body, _, _) in enumerate(_source_sections(source, text)):
            identity = f"{source['snapshot_id']}:{source['path']}:{ordinal}:{sha256(body)[:12]}"
            chunk = Chunk(
                id=identity,
                title=source["title"],
                heading=heading,
                text=body,
                source_url=source["source_url"],
                repo=source["repo"],
                commit=source["commit"],
                path=source["path"],
                package=source["package"],
                version_scope=scope(source, heading, body),
                snapshot_id=source["snapshot_id"],
                content_sha256=sha256(body),
            )
            if chunk.id in seen:
                raise ValueError("Duplicate source/chunk identity")
            seen.add(chunk.id)
            chunks.append(chunk)
    output = output or manifest_path.parent / "chunks.jsonl"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("".join(chunk.model_dump_json() + "\n" for chunk in chunks), encoding="utf-8")
    return chunks


def verify_corpus(corpus_dir: Path) -> dict[str, Any]:
    """Verify raw snapshots and chunk content without reaching the network."""
    root = Path(corpus_dir).resolve()
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    for source in manifest["sources"]:
        path = (root / source["local_path"]).resolve()
        if (
            not path.is_relative_to(root)
            or sha256(path.read_text(encoding="utf-8")) != source["sha256"]
        ):
            raise ValueError(f"Source checksum mismatch: {source['local_path']}")
    chunks = [
        Chunk.model_validate_json(line)
        for line in (root / "chunks.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if len({chunk.id for chunk in chunks}) != len(chunks):
        raise ValueError("Duplicate chunk IDs")
    for chunk in chunks:
        if chunk.content_sha256 and sha256(chunk.text) != chunk.content_sha256:
            raise ValueError(f"Chunk checksum mismatch: {chunk.id}")
    return {"sources": len(manifest["sources"]), "chunks": len(chunks)}
