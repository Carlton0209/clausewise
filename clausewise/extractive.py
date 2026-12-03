"""Extractive fallback: answer with the most relevant FAR sentences when no LLM is available."""

from __future__ import annotations

from .checks import MONEY_QUESTION
from .embedders import BM25Embedder
from .text import dollar_amounts, sentences, tokenize

FALLBACK_REASON = "LLM unavailable – sources only"


def _best_sentences(question: str, texts: list[str], skip: set[str], bm25: BM25Embedder,
                    limit: int) -> list[str]:
    q_terms = set(tokenize(question))
    wants_money = bool(MONEY_QUESTION.search(question))
    scored: list[tuple[float, int, str]] = []
    order = 0
    seen: set[str] = set()
    for text in texts:
        for sent in sentences(text):
            if sent in skip or sent in seen:
                continue
            seen.add(sent)
            terms = set(tokenize(sent))
            overlap = q_terms & terms
            if not overlap:
                order += 1
                continue
            score = sum(bm25.idf_of(t) for t in overlap)
            if wants_money and dollar_amounts(sent):
                score *= 1.5
            n_words = len(sent.split())
            score /= 1.0 + max(0, n_words - 40) / 80.0  # mild preference for focused sentences
            scored.append((score, order, sent))
            order += 1
    top = sorted(scored, key=lambda x: -x[0])[:limit]
    return [s for _, _, s in sorted(top, key=lambda x: x[1])]


def _clip(sentence: str, max_words: int = 70) -> str:
    words = sentence.split()
    return sentence if len(words) <= max_words else " ".join(words[:max_words]) + " …"


def extractive_answer(question: str, hits: list, bm25: BM25Embedder, corpus: dict[str, dict],
                      max_sections: int = 3, sentences_per_section: int = 2) -> dict:
    by_section: dict[str, list[dict]] = {}
    for h in hits:
        sid = h.chunk["section_id"]
        if sid not in by_section and len(by_section) >= max_sections:
            continue
        by_section.setdefault(sid, []).append(h.chunk)
    lines = [f"{FALLBACK_REASON}. The passages below are the closest FAR text retrieved; "
             "they are not a generated answer."]
    citations: list[str] = []
    for sid, chunks in list(by_section.items())[:max_sections]:
        skip = {c["breadcrumb"] for c in chunks if c.get("breadcrumb")}
        bodies = [c["text"][len(c["breadcrumb"]):] if c.get("breadcrumb") and c["text"].startswith(c["breadcrumb"])
                  else c["text"] for c in chunks]
        picked = _best_sentences(question, bodies, skip, bm25, sentences_per_section)
        if not picked:
            continue
        heading = corpus.get(sid, {}).get("heading", "")
        ref = next((c["breadcrumb"] for c in chunks if c.get("breadcrumb")), f"FAR {sid} {heading}".strip())
        quote = " ... ".join(_clip(s) for s in picked)
        citations.append(sid)
        lines.append(f"[{len(citations)}] {ref}: \"{quote}\"")
    if not citations:
        lines.append("No sufficiently relevant FAR text was retrieved.")
    return {
        "answer": "\n".join(lines),
        "citations": citations,
        "confidence": "low",
        "needs_human_review": True,
        "review_reason": FALLBACK_REASON,
    }
