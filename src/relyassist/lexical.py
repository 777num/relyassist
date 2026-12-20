"""Sparse postings for one set of eligible chunks, keyed by their corpus ordinals."""

import math
from collections import Counter, defaultdict


class LexicalIndex:
    """Build both arms once. IDF and length normalization refer to the very same population."""

    def __init__(self, docs: list[Counter], indices: list[int]):
        self.n = len(indices)
        lengths = {i: sum(docs[i].values()) for i in indices}
        avg = max(1.0, sum(lengths.values()) / max(1, self.n))
        self.postings = defaultdict(list)
        df = Counter(term for i in indices for term in docs[i])
        self.idf = {t: math.log(1 + self.n / (1 + n)) for t, n in df.items()}
        bm = {t: math.log(1 + (self.n - n + 0.5) / (n + 0.5)) for t, n in df.items()}
        for i in indices:
            norm = 1.2 * (0.25 + 0.75 * lengths[i] / avg)
            weights = {t: (1 + math.log(tf)) * self.idf[t] for t, tf in docs[i].items()}
            length = math.sqrt(sum(x * x for x in weights.values()))
            for term, tf in docs[i].items():
                weight = bm[term] * tf * 2.2 / (tf + norm)
                self.postings[term].append((i, weight, weights[term], length))

    def score(self, terms: list[str], *, bm25: bool, vector: bool) -> tuple[dict, dict]:
        # Stable summation and tie breaking make rank replay deterministic.
        bm, dots = defaultdict(float), defaultdict(float)
        query = Counter(terms)
        norms = {}
        if bm25:
            for term in sorted(query):
                for i, weight, _, _ in self.postings.get(term, ()):
                    bm[i] += weight
        if vector:
            q = {t: (1 + math.log(n)) * self.idf[t] for t, n in query.items() if t in self.idf}
            qnorm = math.sqrt(sum(x * x for x in q.values()))
            for term, value in q.items():
                for i, _, weight, length in self.postings[term]:
                    dots[i] += value * weight
                    norms[i] = length
            for i in dots:
                dots[i] /= qnorm * norms[i]
        return dict(bm), dict(dots)
