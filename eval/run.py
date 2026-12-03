"""Chunking / retrieval evaluation.

    python -m eval.run [--k 50]

For every chunking strategy the corpus is chunked and indexed in memory, each
question is run through the retriever, the chunk ranking is collapsed into a
ranking of unique FAR sections, and the section ranking is scored against the
hand-labelled gold sections in eval/questions.jsonl.

Metrics (section level, answerable questions only):
  recall@5   share of questions with at least one gold section in the top 5 sections
  full@5     macro-averaged share of a question's gold sections found in the top 5
  MRR@10     mean reciprocal rank of the first gold section within the top 10 (0 if absent)

Titan and hybrid columns are computed only when CLAUSEWISE_ENABLE_TITAN=1 and the
index on disk carries Titan vectors; otherwise they are reported as "requires AWS".
An end-to-end pass then runs the full offline `ask` pipeline (structural + BM25,
extractive answers, nested checks) on every question, including the trap questions.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from clausewise.answer import Clausewise
from clausewise.chunking import chunk
from clausewise.config import get_settings
from clausewise.embedders import BM25Embedder
from clausewise.index import Index, load_index, load_sections
from clausewise.retrieve import Retriever, section_ranking

EVAL_DIR = Path(__file__).resolve().parent
STRATEGIES = ["fixed", "structural", "structural_nocrumb"]


def load_questions(path: Path = EVAL_DIR / "questions.jsonl") -> list[dict]:
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def memory_index(sections: list[dict], strategy: str, issue_date: str) -> Index:
    chunks = [c.to_dict() for c in chunk(sections, strategy)]
    bm25 = BM25Embedder()
    bm25.fit([c["text"] for c in chunks])
    corpus = {s["section_id"]: s for s in sections if not s.get("reserved")}
    return Index(strategy=strategy, meta={"strategy": strategy, "issue_date": issue_date, "n_chunks": len(chunks)},
                 chunks=chunks, bm25=bm25, sections=corpus)


def score(section_rank: list[str], gold: list[str]) -> dict:
    gold_set = set(gold)
    top5 = section_rank[:5]
    first = next((i + 1 for i, s in enumerate(section_rank[:10]) if s in gold_set), None)
    return {
        "hit5": any(s in gold_set for s in top5),
        "full5": len(gold_set & set(top5)) / len(gold_set),
        "rr10": 1.0 / first if first else 0.0,
        "first_gold_rank": next((i + 1 for i, s in enumerate(section_rank) if s in gold_set), None),
    }


def evaluate(retriever: Retriever, questions: list[dict], depth: int) -> dict:
    per_q = {}
    for q in questions:
        idx, _ = retriever.ranking(q["question"], depth=depth)
        ranked = section_ranking([retriever.index.chunks[int(i)] for i in idx])
        per_q[q["id"]] = {**score(ranked, q["gold_sections"]), "top5": ranked[:5]}
    n = len(per_q)
    return {
        "recall@5": round(sum(v["hit5"] for v in per_q.values()) / n, 3),
        "full@5": round(sum(v["full5"] for v in per_q.values()) / n, 3),
        "mrr@10": round(sum(v["rr10"] for v in per_q.values()) / n, 3),
        "per_question": per_q,
    }


def fmt(x) -> str:
    return f"{x:.3f}" if isinstance(x, (int, float)) else str(x)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(prog="python -m eval.run")
    ap.add_argument("--depth", type=int, default=50, help="chunks retrieved before collapsing to sections")
    args = ap.parse_args(argv)

    settings = get_settings()
    t0 = time.time()
    sections = load_sections(settings.sections_path)
    manifest = json.loads((settings.processed_dir / "manifest.json").read_text(encoding="utf-8"))
    issue_date = manifest["issue_date"]
    questions = load_questions()
    answerable = [q for q in questions if not q.get("trap")]
    traps = [q for q in questions if q.get("trap")]

    results: dict = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ecfr_issue_date": issue_date,
        "n_questions": len(questions),
        "n_answerable": len(answerable),
        "n_traps": len(traps),
        "chunk_words": 350,
        "fixed_overlap": 0.15,
        "retrieval_depth_chunks": args.depth,
        "strategies": {},
    }

    titan_ok = settings.titan_enabled
    for strategy in STRATEGIES:
        idx = memory_index(sections, strategy, issue_date)
        words = [c["n_words"] for c in idx.chunks]
        entry = {
            "n_chunks": len(idx.chunks),
            "mean_words": round(float(np.mean(words)), 1),
            "bm25": evaluate(Retriever(idx, "bm25"), answerable, args.depth),
            "bm25_no_definition_boost": evaluate(Retriever(idx, "bm25", definition_boost=False), answerable, args.depth),
        }
        disk = settings.index_dir / strategy
        if titan_ok and (disk / "meta.json").exists():
            disk_idx = load_index(disk, region=settings.aws_region)
            if disk_idx.titan is not None:
                entry["titan"] = evaluate(Retriever(disk_idx, "titan"), answerable, args.depth)
                entry["hybrid"] = evaluate(Retriever(disk_idx, "hybrid"), answerable, args.depth)
        results["strategies"][strategy] = entry
        b = entry["bm25"]
        print(f"{strategy:>20}: {entry['n_chunks']:5d} chunks  R@5 {b['recall@5']:.3f}  "
              f"full@5 {b['full@5']:.3f}  MRR@10 {b['mrr@10']:.3f}")

    # End-to-end offline pass (structural + BM25, extractive answer, nested checks)
    s_idx = memory_index(sections, "structural", issue_date)
    app = Clausewise(s_idx, settings=settings, generator=None, retrieval_mode="bm25")
    e2e = []
    for q in questions:
        r = app.ask(q["question"])
        failed = [c["name"] for c in r["checks"] if not c["passed"]]
        e2e.append({
            "id": q["id"],
            "trap": bool(q.get("trap")),
            "citations": r["citations"],
            "cited_gold": bool(set(r["citations"]) & set(q["gold_sections"])),
            "needs_human_review": r["needs_human_review"],
            "confidence": r["confidence"],
            "failed_checks": failed,
            "flagged_by_scope_or_support": any(f in ("scope", "retrieval_support") for f in failed),
        })
    ans = [e for e in e2e if not e["trap"]]
    trp = [e for e in e2e if e["trap"]]
    results["end_to_end_offline"] = {
        "mode": "extractive (no LLM)",
        "answerable_cited_gold": f"{sum(e['cited_gold'] for e in ans)}/{len(ans)}",
        "answerable_false_flags_scope_or_support": f"{sum(e['flagged_by_scope_or_support'] for e in ans)}/{len(ans)}",
        "traps_flagged_scope_or_support": f"{sum(e['flagged_by_scope_or_support'] for e in trp)}/{len(trp)}",
        "all_need_human_review": all(e["needs_human_review"] for e in e2e),
        "per_question": e2e,
    }
    results["llm_path"] = "requires AWS (Claude in Amazon Bedrock); not run"
    results["elapsed_s"] = round(time.time() - t0, 1)

    (EVAL_DIR / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    (EVAL_DIR / "results.md").write_text(render_md(results, questions), encoding="utf-8")
    print(f"end-to-end offline: cited gold {results['end_to_end_offline']['answerable_cited_gold']}, "
          f"traps flagged {results['end_to_end_offline']['traps_flagged_scope_or_support']}, "
          f"false flags {results['end_to_end_offline']['answerable_false_flags_scope_or_support']}")
    print(f"wrote {EVAL_DIR / 'results.md'} and results.json in {results['elapsed_s']}s")
    return 0


def render_md(r: dict, questions: list[dict]) -> str:
    L = []
    L.append("# Clausewise evaluation results")
    L.append("")
    L.append(f"Generated {r['generated_at_utc']} by `python -m eval.run` against the eCFR issue of "
             f"**{r['ecfr_issue_date']}** (48 CFR Chapter 1). {r['n_answerable']} answerable questions with "
             f"hand-verified gold sections, plus {r['n_traps']} trap questions whose answer is not in the FAR.")
    L.append("")
    L.append("## Retrieval (section level)")
    L.append("")
    L.append("| Chunker | Chunks | Mean words | BM25 recall@5 | BM25 full@5 | BM25 MRR@10 | Titan recall@5 / MRR@10 | Hybrid (RRF) recall@5 / MRR@10 |")
    L.append("|---|---:|---:|---:|---:|---:|---|---|")
    for name, e in r["strategies"].items():
        b = e["bm25"]
        titan = f"{fmt(e['titan']['recall@5'])} / {fmt(e['titan']['mrr@10'])}" if "titan" in e else "requires AWS"
        hyb = f"{fmt(e['hybrid']['recall@5'])} / {fmt(e['hybrid']['mrr@10'])}" if "hybrid" in e else "requires AWS"
        L.append(f"| {name} | {e['n_chunks']} | {e['mean_words']} | {fmt(b['recall@5'])} | {fmt(b['full@5'])} | "
                 f"{fmt(b['mrr@10'])} | {titan} | {hyb} |")
    L.append("")
    L.append("Ablation: the definition boost (for \"What is X?\" questions, chunks containing the FAR's own "
             "\"X means ...\" definition are moved up) switched off:")
    L.append("")
    L.append("| Chunker | BM25 recall@5 (no boost) | BM25 MRR@10 (no boost) |")
    L.append("|---|---:|---:|")
    for name, e in r["strategies"].items():
        b = e["bm25_no_definition_boost"]
        L.append(f"| {name} | {fmt(b['recall@5'])} | {fmt(b['mrr@10'])} |")
    L.append("")
    L.append("Definitions: *recall@5* = share of questions with at least one gold section among the top 5 retrieved "
             "sections; *full@5* = macro-average share of all of a question's gold sections in the top 5; "
             "*MRR@10* = mean of 1/rank of the first gold section within the top 10 sections. Chunk rankings "
             f"(top {r['retrieval_depth_chunks']} chunks) are collapsed to unique sections in rank order; a fixed "
             "window that spans several sections contributes all of them, primary section first. "
             "`structural_nocrumb` uses the structural boundaries without the breadcrumb prefix, to separate the "
             "effect of boundaries from the effect of the breadcrumb text.")
    L.append("")
    L.append("## Per-question first gold rank (BM25, section level)")
    L.append("")
    names = list(r["strategies"])
    L.append("| Id | Question | Gold | " + " | ".join(names) + " |")
    L.append("|---|---|---|" + "---:|" * len(names))
    for q in questions:
        if q.get("trap"):
            continue
        ranks = []
        for n in names:
            v = r["strategies"][n]["bm25"]["per_question"][q["id"]]["first_gold_rank"]
            ranks.append(str(v) if v else ">50ch")
        L.append(f"| {q['id']} | {q['question']} | {', '.join(q['gold_sections'])} | " + " | ".join(ranks) + " |")
    L.append("")
    e = r["end_to_end_offline"]
    L.append("## End-to-end, offline (structural + BM25, extractive answer, nested checks)")
    L.append("")
    L.append(f"- Answerable questions whose extractive answer cites a gold section: **{e['answerable_cited_gold']}**")
    L.append(f"- Trap questions caught by the deterministic scope / retrieval-support checks: **{e['traps_flagged_scope_or_support']}**")
    L.append(f"- Answerable questions wrongly flagged by those two checks: **{e['answerable_false_flags_scope_or_support']}**")
    L.append(f"- Every offline answer has needs_human_review = true (by design: no LLM): **{e['all_need_human_review']}**")
    L.append("")
    L.append("| Id | Trap | Cited | Gold cited | Failed checks |")
    L.append("|---|---|---|---|---|")
    for row in e["per_question"]:
        L.append(f"| {row['id']} | {'yes' if row['trap'] else ''} | {', '.join(row['citations'])} | "
                 f"{'yes' if row['cited_gold'] else ('n/a' if row['trap'] else 'no')} | {', '.join(row['failed_checks'])} |")
    L.append("")
    L.append(f"LLM path (Claude in Amazon Bedrock) and Titan/hybrid retrieval: {r['llm_path']}.")
    L.append("")
    return "\n".join(L)


if __name__ == "__main__":
    raise SystemExit(main())
