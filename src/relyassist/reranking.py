"""A small, deterministic second stage over version-filtered RRF results."""

import re
from collections import Counter
from dataclasses import dataclass

from relyassist.models import Chunk

# Stemming here affects second-stage matching only. Preserve full names in the index.
_VARIANTS = {
    "postgresql": "postgres",
    "postgres": "postgres",
    "postgre": "postgres",
    "asynchronous": "async",
    "synchronous": "sync",
    "persistence": "persist",
    "persistent": "persist",
    "compiling": "compile",
    "compilation": "compile",
    "streaming": "stream",
    "checkpointing": "checkpoint",
    "imported": "import",
}
_GENERIC = set(
    "langgraph langchain lang sq lite would should could which where there also need its like "
    "keep used currently only after before must plus".split()
)
_WORD = re.compile(r"[a-zA-Z][a-zA-Z0-9_]*")


def features(terms) -> frozenset[str]:
    """Fold common developer vocabulary but leave code identifiers intact."""
    return frozenset(
        _VARIANTS.get(t, t[:-1] if t.endswith("s") and len(t) > 4 and not t.endswith("ss") else t)
        for t in terms
        if t.isascii() and t not in _GENERIC
    )


def identifiers(text: str) -> frozenset[str]:
    return frozenset(
        word.lower()
        for word in _WORD.findall(text)
        if word.lower() not in _GENERIC and ("_" in word or re.search("[a-z][A-Z]", word))
    )


@dataclass(frozen=True)
class Passage:
    terms: frozenset[str]
    heading: frozenset[str]
    names: frozenset[str]


def rerank(
    query: str,
    terms: list[str],
    chunks: list[Chunk],
    passages: list[Passage],
    fused: list[int],
    top_k: int,
    *,
    diversify: bool,
) -> list[tuple[int, float, dict]]:
    """Reward precise identifiers and topic coverage, then discount repeated evidence."""
    names = identifiers(query)
    words = features(terms)
    n = max(1, len(words))
    candidates = {}
    for rank, i in enumerate(fused[:50], 1):
        doc = passages[i]
        matched = words & doc.terms
        exact = names & doc.names
        heading = words & doc.heading
        # Rank decay gives the top of the fused list a head start. A hit in both
        # arms is already accounted for by its fused rank.
        score = (
            1 / (1 + (rank - 1) / 10)
            + 0.75 * len(matched) / n
            + len(heading) / n
            + 0.75 * len(exact) / max(1, len(names))
        )
        candidates[i] = (
            score,
            matched,
            {
                "rrf_rank": rank,
                "exact_names": sorted(exact),
                "heading_terms": sorted(heading),
                "matched_terms": sorted(matched),
            },
        )

    results = []
    seen = Counter()
    covered = set()

    def utility(i):
        base, matched, _ = candidates[i]
        if not diversify:
            return base
        key = (chunks[i].snapshot_id, chunks[i].path)
        return (base - 0.4 * len(matched & covered) / n) / (1 + 0.3 * seen[key])

    while candidates and len(results) < top_k:
        # dict insertion order is the deterministic fusion order for ties.
        best = max(candidates, key=utility)
        final = utility(best)
        score, matched, details = candidates.pop(best)
        chunk = chunks[best]
        key = (chunk.snapshot_id, chunk.path)
        details.update(
            base=score, previous_from_source=seen[key], new_terms=sorted(matched - covered)
        )
        results.append((best, final, details))
        seen[key] += 1
        covered.update(matched)
    return results
