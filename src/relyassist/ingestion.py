"""Reproducible Markdown ingestion with immutable source identities."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from relyassist.models import Chunk


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def split_markdown(text: str, max_chars: int = 2400) -> list[tuple[str, str]]:
    """Split on paragraphs/headings; keep fenced examples intact, even when long.

    Heading context is stored separately. No byte slicing through code fences and no
    duplicated overlap that can falsely increase document-level recall.
    """
    if max_chars < 100:
        raise ValueError("max_chars must be at least 100")
    text = text.replace("\r\n", "\n")
    text = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)
    heading = "Introduction"
    headings: list[str] = []
    result: list[tuple[str, str]] = []
    buffer: list[str] = []
    paragraph: list[str] = []
    fence: str | None = None

    def flush_buffer() -> None:
        if buffer:
            value = "\n\n".join(buffer).strip()
            if value:
                result.append((heading, value))
            buffer.clear()

    def flush_paragraph() -> None:
        if paragraph:
            value = "\n".join(paragraph).strip()
            paragraph.clear()
            if buffer and sum(len(x) for x in buffer) + len(value) > max_chars:
                flush_buffer()
            if value:
                buffer.append(value)

    for line in text.splitlines():
        stripped = line.lstrip()
        marker = re.match(r"(`{3,}|~{3,})", stripped)
        if marker:
            if fence is None:
                flush_paragraph()
                fence = marker.group(1)[0]
            elif marker.group(1)[0] == fence:
                paragraph.append(line)
                fence = None
                flush_paragraph()
                continue
        match = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line) if fence is None else None
        if match:
            flush_paragraph()
            flush_buffer()
            level = len(match.group(1))
            headings = headings[: level - 1] + [match.group(2)]
            heading = " > ".join(headings)
        elif not line.strip() and fence is None:
            flush_paragraph()
        else:
            paragraph.append(line)
    flush_paragraph()
    flush_buffer()
    return result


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
        for ordinal, (heading, body) in enumerate(split_markdown(text)):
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
                version_scope=source.get("version_scope", ""),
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
