"""Two chunking strategies over the parsed FAR sections.

fixed       ~350-word windows with 15% overlap over the whole corpus as one
            stream of text. Ignores section and paragraph boundaries; a chunk
            can span several sections.
structural  works inside one section at a time. It splits at paragraph labels
            ((a), (b)(1), ...), going deeper only when a paragraph is too long,
            greedily merges neighbouring small pieces up to ~350 words, and
            prefixes every chunk with a breadcrumb such as
            "FAR 15.404-1 Proposal analysis techniques > (b)".
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable

TOKEN = re.compile(r"\(([A-Za-z0-9]+)\)")
DEFAULT_MAX_WORDS = 350
DEFAULT_OVERLAP = 0.15


@dataclass
class Chunk:
    chunk_id: str
    strategy: str
    text: str
    section_ids: list[str]
    breadcrumb: str = ""
    labels: str = ""
    n_words: int = 0

    @property
    def section_id(self) -> str:
        return self.section_ids[0]

    def to_dict(self) -> dict:
        return {
            "chunk_id": self.chunk_id,
            "strategy": self.strategy,
            "section_id": self.section_id,
            "section_ids": self.section_ids,
            "breadcrumb": self.breadcrumb,
            "labels": self.labels,
            "n_words": self.n_words,
            "text": self.text,
        }


def _words(text: str) -> list[str]:
    return text.split()


def usable_sections(sections: Iterable[dict]) -> list[dict]:
    return [s for s in sections if not s.get("reserved") and s.get("text")]


# --------------------------------------------------------------------------- fixed

def fixed_chunks(sections: Iterable[dict], max_words: int = DEFAULT_MAX_WORDS,
                 overlap: float = DEFAULT_OVERLAP) -> list[Chunk]:
    """Sliding word windows over the concatenated corpus (headings included as plain text)."""
    words: list[str] = []
    owner: list[int] = []
    sids: list[str] = []
    for s in usable_sections(sections):
        idx = len(sids)
        sids.append(s["section_id"])
        stream = f"{s['section_id']} {s['heading']}\n{s['text']}"
        w = _words(stream)
        words.extend(w)
        owner.extend([idx] * len(w))

    stride = max(1, max_words - int(round(max_words * overlap)))
    chunks: list[Chunk] = []
    start = 0
    n = len(words)
    while start < n:
        end = min(n, start + max_words)
        counts = Counter(owner[start:end])
        # primary section = most words in the window; ties broken by first appearance
        first_pos = {}
        for i in range(start, end):
            first_pos.setdefault(owner[i], i)
        ordered = sorted(counts, key=lambda k: (-counts[k], first_pos[k]))
        chunks.append(Chunk(
            chunk_id=f"fixed:{len(chunks):06d}",
            strategy="fixed",
            text=" ".join(words[start:end]),
            section_ids=[sids[k] for k in ordered],
            n_words=end - start,
        ))
        if end == n:
            break
        start += stride
    return chunks


# --------------------------------------------------------------------------- structural

@dataclass
class _Para:
    path: list[str]
    text: str
    n: int
    seg: int
    seg_name: str
    label: str
    term: str = ""


@dataclass
class _Piece:
    paras: list[_Para] = field(default_factory=list)

    @property
    def n(self) -> int:
        return sum(p.n for p in self.paras)


def _label_path(label: str) -> list[str]:
    return TOKEN.findall(label or "")


def _consecutive_groups(paras: list[_Para], depth: int) -> list[list[_Para]]:
    groups: list[list[_Para]] = []
    key = object()
    for p in paras:
        k = tuple(p.path[:depth])
        if not groups or k != key:
            groups.append([p])
            key = k
        else:
            groups[-1].append(p)
    return groups


def _window_split(p: _Para, max_words: int, overlap: float) -> list[_Para]:
    w = p.text.split()
    stride = max(1, max_words - int(round(max_words * overlap)))
    out = []
    for start in range(0, len(w), stride):
        part = w[start:start + max_words]
        out.append(_Para(p.path, " ".join(part), len(part), p.seg, p.seg_name, p.label, p.term))
        if start + max_words >= len(w):
            break
    return out


def _split(paras: list[_Para], depth: int, max_words: int, overlap: float) -> list[_Piece]:
    """Recursively split a run of paragraphs at deeper label levels until pieces fit."""
    total = sum(p.n for p in paras)
    if total <= max_words:
        return [_Piece(list(paras))]
    max_depth = max(len(p.path) for p in paras)
    d = depth + 1
    while d <= max_depth:
        groups = _consecutive_groups(paras, d)
        if len(groups) > 1:
            out: list[_Piece] = []
            for g in groups:
                out.extend(_split(g, d, max_words, overlap))
            return out
        d += 1
    # Same label path everywhere (e.g. the definitions in 2.101): split per paragraph.
    if len(paras) > 1:
        out = []
        for p in paras:
            out.extend(_split([p], max_depth, max_words, overlap))
        return out
    # One paragraph longer than max_words: fall back to word windows.
    return [_Piece([q]) for q in _window_split(paras[0], max_words, overlap)]


def _label_span(paras: list[_Para]) -> str:
    labels = [p.label for p in paras if p.label]
    if not labels:
        return ""
    first, last = labels[0], labels[-1]
    if first == last:
        return first
    # Report the shallowest common view, e.g. (a)-(c) rather than (a)(2)-(c)(1)
    fp, lp = _label_path(first), _label_path(last)
    if fp and lp and fp[0] != lp[0]:
        return f"({fp[0]})-({lp[0]})"
    return f"{first}-{last}"


def breadcrumb_for(section: dict, seg_name: str, label_span: str, terms: list[str] | None = None) -> str:
    crumb = f"FAR {section['section_id']} {section['heading']}".strip()
    if seg_name:
        crumb += f" > {seg_name}"
    if label_span:
        crumb += f" > {label_span}"
    if terms:
        shown = terms[:8]
        crumb += " > " + "; ".join(shown) + ("; ..." if len(terms) > len(shown) else "")
    return crumb


def _merge_definitions(paras: list[_Para]) -> list[_Para]:
    """Keep each definition ("X means ...") together with its sub-items as one unit."""
    out: list[_Para] = []
    for p in paras:
        prev = out[-1] if out else None
        if p.term and prev is not None and prev.term == p.term and prev.seg == p.seg:
            prev.text += "\n" + p.text
            prev.n += p.n
        else:
            out.append(_Para(list(p.path), p.text, p.n, p.seg, p.seg_name, p.label, p.term))
    return out


def structural_chunks_for_section(section: dict, max_words: int = DEFAULT_MAX_WORDS,
                                  overlap: float = DEFAULT_OVERLAP, breadcrumb: bool = True,
                                  start_index: int = 0, strategy: str = "structural") -> list[Chunk]:
    paras = [
        _Para(_label_path(p.get("label", "")), p["text"], len(p["text"].split()), p.get("seg", 0),
              p.get("seg_name", ""), p.get("label", ""), p.get("term", ""))
        for p in section.get("paragraphs", []) if p.get("text")
    ]
    paras = _merge_definitions(paras)
    if not paras:
        return []
    # Never merge across segments (a clause body vs. its Alternate I, II, ...).
    runs: list[list[_Para]] = []
    for p in paras:
        if runs and runs[-1][-1].seg == p.seg:
            runs[-1].append(p)
        else:
            runs.append([p])

    chunks: list[Chunk] = []
    for run in runs:
        pieces = _split(run, 0, max_words, overlap)
        merged: list[_Piece] = []
        for piece in pieces:
            if merged and merged[-1].n + piece.n <= max_words:
                merged[-1].paras.extend(piece.paras)
            else:
                merged.append(_Piece(list(piece.paras)))
        for piece in merged:
            span = _label_span(piece.paras)
            terms = list(dict.fromkeys(p.term for p in piece.paras if p.term))
            crumb = breadcrumb_for(section, piece.paras[0].seg_name, span, terms)
            body = "\n".join(p.text for p in piece.paras)
            text = f"{crumb}\n{body}" if breadcrumb else body
            chunks.append(Chunk(
                chunk_id=f"{strategy}:{start_index + len(chunks):06d}",
                strategy=strategy,
                text=text,
                section_ids=[section["section_id"]],
                breadcrumb=crumb,
                labels=span,
                n_words=piece.n,
            ))
    return chunks


def structural_chunks(sections: Iterable[dict], max_words: int = DEFAULT_MAX_WORDS,
                      overlap: float = DEFAULT_OVERLAP, breadcrumb: bool = True,
                      strategy: str = "structural") -> list[Chunk]:
    chunks: list[Chunk] = []
    for s in usable_sections(sections):
        chunks.extend(structural_chunks_for_section(s, max_words, overlap, breadcrumb,
                                                    start_index=len(chunks), strategy=strategy))
    return chunks


STRATEGIES = {
    "fixed": lambda sections: fixed_chunks(sections),
    "structural": lambda sections: structural_chunks(sections),
    # Ablation used by the eval: same boundaries as structural, no breadcrumb prefix.
    "structural_nocrumb": lambda sections: structural_chunks(sections, breadcrumb=False,
                                                             strategy="structural_nocrumb"),
}


def chunk(sections: list[dict], strategy: str) -> list[Chunk]:
    try:
        return STRATEGIES[strategy](sections)
    except KeyError:
        raise ValueError(f"unknown chunking strategy {strategy!r}; choose from {sorted(STRATEGIES)}") from None
