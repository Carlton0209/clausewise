"""Query-time retrieval: BM25, Titan, or hybrid (reciprocal-rank fusion)."""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np

from .embedders import rrf_fuse, top_k
from .index import Index

MODES = ("bm25", "titan", "hybrid")


@dataclass
class Hit:
    chunk: dict
    score: float
    rank: int

    @property
    def section_id(self) -> str:
        return self.chunk["section_id"]


_DEF_QUESTION = [
    re.compile(r"^\s*(?:what|who)\s+(?:is|are)\s+(?:an?\s+|the\s+)?(?P<t>.+?)\s*\??\s*$", re.I),
    re.compile(r"^\s*(?:define|definition of)\s+(?:an?\s+|the\s+)?(?P<t>.+?)\s*\??\s*$", re.I),
    re.compile(r"^\s*what\s+does\s+(?:an?\s+|the\s+)?(?P<t>.+?)\s+mean\s*\??\s*$", re.I),
    re.compile(r"^\s*how\s+does\s+the\s+far\s+define\s+(?:an?\s+|the\s+)?(?P<t>.+?)\s*\??\s*$", re.I),
]
_TRAILING = re.compile(r"\s+(?:under|in|per|according to)\s+(?:the\s+)?(?:far|federal acquisition regulation)\b.*$", re.I)


def definition_target(question: str) -> str | None:
    """'What is the micro-purchase threshold?' -> 'micro-purchase threshold'."""
    q = _TRAILING.sub("", question.strip().rstrip("?").strip())
    for rx in _DEF_QUESTION:
        m = rx.match(q)
        if m:
            term = m.group("t").strip(" ?.").lower()
            if 0 < len(term.split()) <= 6:
                return term
    return None


class Retriever:
    """Ranks chunks for a query.

    On top of the base scorer, definition-style questions ("What is X?") boost
    chunks that contain the FAR's own definition of X ("X means ..."), because
    defined terms are used throughout the FAR and BM25 alone ranks the many
    passages that merely mention the term above the one that defines it.
    """

    def __init__(self, index: Index, mode: str = "bm25", candidates: int = 100,
                 definition_boost: bool = True) -> None:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        if mode in ("titan", "hybrid") and index.titan is None:
            raise RuntimeError(f"mode {mode!r} needs Titan vectors in the index (build-index --embedder titan)")
        self.index = index
        self.mode = mode
        self.candidates = candidates
        self.definition_boost = definition_boost
        self._lower = [c["text"].lower() for c in index.chunks] if definition_boost else []

    def _base_scores(self, query: str, depth: int) -> np.ndarray:
        n = len(self.index.chunks)
        if self.mode == "bm25":
            return self.index.bm25.scores(query)
        if self.mode == "titan":
            return self.index.titan.scores(query)  # type: ignore[union-attr]
        bm = self.index.bm25.scores(query)
        dense = self.index.titan.scores(query)  # type: ignore[union-attr]
        r1 = top_k(bm, depth)
        r1 = r1[bm[r1] > 0]
        r2 = top_k(dense, depth)
        return rrf_fuse([r1, r2], n=n)

    def ranking(self, query: str, depth: int | None = None) -> tuple[np.ndarray, np.ndarray]:
        """Return (chunk indices best-first, their scores)."""
        depth = depth or self.candidates
        s = self._base_scores(query, max(depth, self.candidates)).astype(np.float64)
        if self.definition_boost:
            term = definition_target(query)
            if term:
                variants = {term, term.rstrip("s")} if term.endswith("s") else {term}
                needles = [f"{v} means" for v in variants] + [f"{v} has the meaning" for v in variants]
                hit = np.array([any(nd in t for nd in needles) for t in self._lower], dtype=bool)
                if hit.any():
                    s = s + hit * (float(s.max()) if s.max() > 0 else 1.0)
        idx = top_k(s, depth)
        if self.mode != "titan":
            idx = idx[s[idx] > 0]
        return idx, s[idx]

    def search(self, query: str, k: int = 8) -> list[Hit]:
        idx, scores = self.ranking(query, depth=max(k, 1))
        return [Hit(self.index.chunks[int(i)], float(s), r + 1) for r, (i, s) in enumerate(zip(idx[:k], scores[:k]))]


def section_ranking(chunks_in_rank_order: list[dict], use_all_sections: bool = True) -> list[str]:
    """Collapse a chunk ranking into a ranking of unique FAR sections.

    A fixed-window chunk can overlap several sections; its sections are added in
    order of how many of the chunk's words they own (primary first).
    """
    seen: dict[str, None] = {}
    for c in chunks_in_rank_order:
        ids = c["section_ids"] if use_all_sections else [c["section_id"]]
        for sid in ids:
            seen.setdefault(sid, None)
    return list(seen)
