"""Command line: python -m clausewise {ingest, build-index, ask, check-clauses}."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import get_settings


def _utf8_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # Windows consoles default to a legacy code page
        except (AttributeError, ValueError):
            pass


def cmd_ingest(args) -> int:
    from .ingest.ecfr import run_ingest

    s = get_settings()
    parts = args.parts.split(",") if args.parts else None
    manifest = run_ingest(s.raw_dir, s.processed_dir, date=args.date, parts=parts, refresh=args.refresh)
    print(json.dumps(manifest, indent=2))
    return 0


def cmd_build_index(args) -> int:
    from .embedders import TitanEmbedder
    from .index import build_index, load_sections

    s = get_settings()
    if not s.sections_path.exists():
        print(f"{s.sections_path} not found; run `python -m clausewise ingest` first", file=sys.stderr)
        return 2
    sections = load_sections(s.sections_path)
    manifest_path = s.processed_dir / "manifest.json"
    issue_date = json.loads(manifest_path.read_text(encoding="utf-8"))["issue_date"] if manifest_path.exists() else ""
    strategies = ["fixed", "structural"] if args.strategy == "all" else [args.strategy]
    out_root = Path(args.out) if args.out else s.index_dir
    for strategy in strategies:
        titan = None
        if args.embedder == "titan":
            titan = TitanEmbedder(model_id=s.titan_model_id, dimensions=s.titan_dimensions, region=s.aws_region)
        meta = build_index(sections, strategy, out_root / strategy, issue_date, clauses_path=s.clauses_path, titan=titan)
        print(f"{strategy:>10}: {meta['n_chunks']} chunks, {meta['vocab_size']} terms, "
              f"words/chunk mean {meta['words_per_chunk']['mean']}, {meta['build_seconds']}s -> {out_root / strategy}")
    return 0


def _load(args):
    from .index import load_index

    s = get_settings()
    if s.index_bucket:
        return load_index(f"s3://{s.index_bucket}/{s.index_prefix}", region=s.aws_region)
    path = Path(args.index) if getattr(args, "index", None) else s.index_dir / (args.strategy or s.strategy)
    if not (path / "meta.json").exists():
        raise SystemExit(f"index not found at {path}; run `python -m clausewise build-index` first")
    return load_index(path, region=s.aws_region)


def cmd_ask(args) -> int:
    from .answer import Clausewise

    index = _load(args)
    result = Clausewise(index, get_settings()).ask(args.question, k=args.k, judge=args.judge or None)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    print(f"Q: {result['question']}\n")
    print(result["answer"])
    print()
    for src in result["sources"]:
        print(f"  - FAR {src['section_id']} {src['heading']}  {src['url']}")
    print(f"\nconfidence: {result['confidence']}   needs_human_review: {result['needs_human_review']}")
    if result["review_reason"]:
        print(f"review_reason: {result['review_reason']}")
    failed = [c for c in result["checks"] if not c["passed"]]
    print(f"checks: {len(result['checks']) - len(failed)}/{len(result['checks'])} passed"
          + (" (failed: " + ", ".join(c["name"] for c in failed) + ")" if failed else ""))
    print(f"mode: {result['mode']}  retrieval: {result['retrieval']['strategy']}/{result['retrieval']['mode']}  "
          f"eCFR issue: {result['ecfr_issue_date']}  {result['latency_ms']} ms")
    return 0


def cmd_check_clauses(args) -> int:
    from .clausecheck import check_document, format_table, load_clause_index

    s = get_settings()
    clauses_path = Path(args.clauses) if args.clauses else s.clauses_path
    index = load_clause_index(clauses_path)
    path = Path(args.file)
    report = check_document(path.read_text(encoding="utf-8"), index, source=path.name)
    print(json.dumps(report, indent=2, ensure_ascii=False) if args.json else format_table(report))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m clausewise",
                                description="FAR assistant: grounded Q&A, clause-date checking, chunking eval.")
    sub = p.add_subparsers(dest="command", required=True)

    pi = sub.add_parser("ingest", help="download FAR (48 CFR ch. 1) from the eCFR API and parse it")
    pi.add_argument("--date", help="eCFR issue date YYYY-MM-DD (default: latest for Title 48)")
    pi.add_argument("--parts", help="comma-separated FAR parts (default: all non-reserved parts)")
    pi.add_argument("--refresh", action="store_true", help="re-download even if raw XML is cached")
    pi.set_defaults(func=cmd_ingest)

    pb = sub.add_parser("build-index", help="chunk the corpus and build retrieval indexes")
    pb.add_argument("--strategy", choices=["fixed", "structural", "all"], default="all")
    pb.add_argument("--embedder", choices=["bm25", "titan"], default="bm25",
                    help="titan also embeds every chunk with Titan V2 (requires AWS credentials; incurs cost)")
    pb.add_argument("--out", help="output root (default: ./index)")
    pb.set_defaults(func=cmd_build_index)

    pa = sub.add_parser("ask", help="ask a FAR question (offline extractive answer unless Bedrock is enabled)")
    pa.add_argument("question")
    pa.add_argument("--strategy", choices=["fixed", "structural"], default=None)
    pa.add_argument("--index", help="path to an index directory")
    pa.add_argument("-k", type=int, default=None, help="passages to retrieve (default 8)")
    pa.add_argument("--judge", action="store_true", help="run the optional LLM faithfulness judge")
    pa.add_argument("--json", action="store_true", help="print the full JSON response")
    pa.set_defaults(func=cmd_ask)

    pc = sub.add_parser("check-clauses", help="flag outdated FAR clause dates in a solicitation/contract text file")
    pc.add_argument("file")
    pc.add_argument("--clauses", help="path to clauses.json (default data/processed/clauses.json)")
    pc.add_argument("--json", action="store_true")
    pc.set_defaults(func=cmd_check_clauses)
    return p


def main(argv: list[str] | None = None) -> int:
    _utf8_stdout()
    args = build_parser().parse_args(argv)
    return args.func(args)
