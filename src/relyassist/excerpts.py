"""Bounded verbatim views of the retrieved text, never synthesized answers."""

import re

from relyassist.models import Citation
from relyassist.reranking import features, identifiers
from relyassist.retrieval import tokenize

# Keep the old three 1,100-character payload budget, shared across all five results.
TEXT_BUDGET = 3300
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
_FENCES = re.compile(r"(?m)^\s*\x60{3,}")


def make_citation(chunk: dict, number: int, query: str) -> Citation:
    """The chat UI and external tools use identical citation keys and excerpt windows."""
    return Citation(
        id=f"S{number}",
        chunk_id=chunk["id"],
        title=chunk["heading"] or chunk["title"],
        source_url=chunk["source_url"],
        excerpt=passage(chunk["text"], query, 2500),
        package=chunk["package"],
        version_scope=chunk["version_scope"],
        snapshot_id=chunk["snapshot_id"],
    )


def passage(text: str, query: str, limit: int) -> str:
    """Choose one contiguous window around the best matching line or sentence."""
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    terms, names = features(tokenize(query, expand=True)), identifiers(query)
    left = best = start = 0
    for end in [m.start() for m in _SENTENCE.finditer(text)] + [len(text)]:
        line = text[left:end].strip()
        if line:
            matched = terms & features(tokenize(line))
            score = len(matched) + 2 * len(names & identifiers(line))
            if score > best:
                best = score
                # Keep a little leading context and leave room for the explanation.
                start = max(0, left - max(0, limit - len(line)) // 3)
        left = end + 1
    start = min(start, len(text) - limit)
    stop = start + limit
    # Prefer whole lines unless a single long paragraph fills the window.
    if start and text[start - 1] != "\n":
        boundary = text.find("\n", start, start + limit // 5)
        if boundary >= 0:
            start = boundary + 1
    if stop < len(text):
        boundary = text.rfind("\n", stop - limit // 5, stop)
        if boundary > start:
            stop = boundary
    return text[start:stop].strip()


def model_evidence(citations: list[dict], query: str, mode: str, budget: int):
    """Keep the UI's full citations. Return only evidence IDs actually sent to the model."""
    if mode not in {"full", "compact"} or budget < 1:
        raise ValueError("Invalid evidence mode or budget")
    parts, visible = [], {}
    remaining = budget
    for c in citations:
        tag = c["id"]
        header = f"[{tag}] {c['title']} | {c['package']} {c['version_scope'] or '适用版本未知'}\n"
        if mode == "full":
            header += c["source_url"] + "\n"
        room = remaining - len(header) - (2 if parts else 0)
        if room <= 0:
            continue
        text = c["excerpt"]
        if mode == "compact" and not c["chunk_id"].startswith("mcp:"):
            text = passage(text, query, min(room, 600))
        text = text[:room]
        if not text.strip():
            continue
        remaining = room - len(text)
        parts.append(header + text)
        visible[tag] = text
    return "\n\n".join(parts), visible


def previews(citations: list[dict], query: str):
    """Share unused space from short sources. Keep each ID outside Markdown fences."""
    budgets = {}
    remaining = TEXT_BUDGET
    for count, c in enumerate(sorted(citations, key=lambda item: len(item["excerpt"]))):
        limit = min(len(c["excerpt"]), remaining // (len(citations) - count))
        budgets[c["id"]] = limit
        remaining -= limit
    for c in citations:
        text = c["excerpt"]
        view = passage(text, query, budgets[c["id"]])
        offset = text.find(view)
        opening = bool(len(_FENCES.findall(text[:offset])) % 2)
        closing = bool((int(opening) + len(_FENCES.findall(view))) % 2)
        fence = chr(96) * 3
        yield (
            c,
            (
                ("…\n" if offset else "")
                + (fence + "\n" if opening else "")
                + view
                + ("\n" + fence if closing else "")
                + ("\n…" if offset + len(view) < len(text) else "")
            ),
        )
