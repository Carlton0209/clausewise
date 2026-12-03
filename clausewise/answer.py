"""Grounded Q&A pipeline: retrieve -> generate (or extract) -> nested checks -> response."""

from __future__ import annotations

import logging
import time

from .checks import Check, apply_checks, run_checks
from .config import Settings, get_settings
from .extractive import FALLBACK_REASON, extractive_answer
from .generate import BedrockGenerator, LLMUnavailable
from .index import Index
from .retrieve import Retriever, section_ranking

log = logging.getLogger("clausewise.answer")

MAX_QUESTION_CHARS = 2000


class Clausewise:
    def __init__(self, index: Index, settings: Settings | None = None, generator: BedrockGenerator | None = None,
                 retrieval_mode: str | None = None) -> None:
        self.index = index
        self.settings = settings or get_settings()
        if generator is None and self.settings.llm_enabled:
            generator = BedrockGenerator(self.settings)
        self.generator = generator
        mode = retrieval_mode or ("hybrid" if (index.titan is not None and self.settings.titan_enabled) else "bm25")
        self.retriever = Retriever(index, mode=mode)

    def ask(self, question: str, k: int | None = None, judge: bool | None = None) -> dict:
        t0 = time.perf_counter()
        question = (question or "").strip()
        if not question:
            raise ValueError("question is empty")
        if len(question) > MAX_QUESTION_CHARS:
            raise ValueError(f"question longer than {MAX_QUESTION_CHARS} characters")
        k = k or self.settings.top_k
        judge = self.settings.judge_enabled if judge is None else judge

        hits = self.retriever.search(question, k=k)
        retrieved_sections = section_ranking([h.chunk for h in hits])
        passages = [h.chunk for h in hits]

        mode = "extractive"
        model = None
        fallback_used = False
        degrade_reason = None
        extra_checks: list[Check] = []

        if self.generator is not None and passages:
            try:
                gen = self.generator.generate(question, passages)
                proposed = gen.data
                mode, model, fallback_used = "llm", gen.model, gen.fallback_used
            except LLMUnavailable as exc:
                degrade_reason = exc.reason
                log.warning("generation unavailable: %s", exc.reason)
                proposed = None
            except Exception as exc:  # never fail the request because the LLM path broke
                degrade_reason = f"generation error ({type(exc).__name__})"
                log.exception("unexpected generation failure")
                proposed = None
        else:
            proposed = None

        if proposed is None:
            proposed = extractive_answer(question, hits, self.index.bm25, self.index.sections)
            if degrade_reason:
                proposed["review_reason"] = f"{FALLBACK_REASON} ({degrade_reason})"

        checks = run_checks(question, proposed, retrieved_sections, self.index.sections,
                            [p["text"] for p in passages])

        if judge and mode == "llm":
            cited = [p for p in passages if p["section_id"] in set(proposed["citations"])]
            try:
                verdict = self.generator.judge(question, proposed["answer"], cited)  # type: ignore[union-attr]
                unsupported = verdict.get("unsupported_claims") or []
                extra_checks.append(Check("llm_judge_faithful", bool(verdict["faithful"]) and not unsupported,
                                          "; ".join(unsupported[:3]) or verdict.get("rationale", "")[:200]))
            except LLMUnavailable as exc:
                extra_checks.append(Check("llm_judge_faithful", False, f"judge unavailable: {exc.reason}"))

        all_checks = checks + extra_checks
        final = apply_checks(proposed, all_checks)
        sources = []
        for sid in final["citations"]:
            sec = self.index.sections.get(sid, {})
            crumb = next((p.get("breadcrumb") for p in passages if p["section_id"] == sid and p.get("breadcrumb")), "")
            sources.append({"section_id": sid, "heading": sec.get("heading", ""), "url": sec.get("url", ""),
                            "breadcrumb": crumb})
        return {
            "question": question,
            "answer": final["answer"],
            "citations": final["citations"],
            "confidence": final["confidence"],
            "needs_human_review": final["needs_human_review"],
            "review_reason": final["review_reason"],
            "mode": mode,
            "model": model,
            "fallback_model_used": fallback_used,
            "sources": sources,
            "checks": [c.to_dict() for c in all_checks],
            "retrieval": {"strategy": self.index.strategy, "mode": self.retriever.mode,
                          "top_sections": retrieved_sections[:10]},
            "ecfr_issue_date": self.index.meta.get("issue_date"),
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        }
