"""Fetch FAR (48 CFR Chapter 1) from the public eCFR versioner API and parse it.

Endpoints used (verified against the live API):
  GET https://www.ecfr.gov/api/versioner/v1/titles.json
  GET https://www.ecfr.gov/api/versioner/v1/structure/{date}/title-48.json?chapter=1
  GET https://www.ecfr.gov/api/versioner/v1/full/{date}/title-48.xml?chapter=1&part={n}
The `full` endpoint requires an Accept-Encoding header that permits compression.

Downloaded XML is treated as untrusted data: it is stored under data/raw/, parsed
with defusedxml when available, and never executed or evaluated.
"""

from __future__ import annotations

import gzip
import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator

try:  # defusedxml guards against entity-expansion attacks in untrusted XML
    import defusedxml.ElementTree as ET  # type: ignore
    SAFE_XML = True
except ImportError:  # pragma: no cover - exercised only when defusedxml is missing
    import xml.etree.ElementTree as ET  # noqa: N817
    SAFE_XML = False

from .labels import LabelTracker, definition_term, path_to_label

API = "https://www.ecfr.gov/api/versioner/v1"
USER_AGENT = "clausewise-ingest/0.1 (FAR research tool)"
TITLE = 48
CHAPTER = "1"

MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
DATE_TAIL = re.compile(r"\((JAN|FEB|MAR|APR|MAY|JUNE?|JULY?|AUG|SEPT?|OCT|NOV|DEC)\.?\s+(\d{4})\)\s*$", re.I)
CLAUSE_ID = re.compile(r"^52\.2\d{2}-\d+$")
ALTERNATE = re.compile(r"^Alternate\s+([IVX]+)\s*\(((?i:JAN|FEB|MAR|APR|MAY|JUNE?|JULY?|AUG|SEPT?|OCT|NOV|DEC))\.?\s+(\d{4})\)")
PRESCRIBED_IN = re.compile(r"As prescribed (?:in|at)\s+(.+?),\s+(?:insert|use|include|substitute|add)", re.I)
KIND = re.compile(r"(?:insert|use|include)\s+(?:the\s+following\s+|a\s+|the\s+)?(?:[\w\s-]{0,40}?)(provision|clause)", re.I)

SKIP_TAGS = {"CITA", "EDNOTE", "SECAUTH", "AUTH", "SOURCE", "img", "HEAD", "FTREF"}
HEADING_TAGS = {"HD1", "HD2", "HD3", "HD4", "HED", "TTITLE", "CAPTION"}


def normalize_month(m: str) -> str:
    return m.upper()[:3]


def normalize_date(month: str, year: str) -> str:
    return f"{normalize_month(month)} {year}"


# --------------------------------------------------------------------------- fetch

def _get(url: str, retries: int = 3, timeout: float = 120.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"})
    last: Exception | None = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed https host
                body = resp.read()
                if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                    body = gzip.decompress(body)
                return body
        except (urllib.error.URLError, TimeoutError) as exc:
            last = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"GET {url} failed after {retries} attempts: {last}")


def latest_issue_date() -> dict:
    data = json.loads(_get(f"{API}/titles.json").decode("utf-8"))
    for t in data["titles"]:
        if t["number"] == TITLE:
            return t
    raise RuntimeError("Title 48 not found in titles.json")


def chapter_parts(structure: dict) -> list[str]:
    """Return non-reserved part identifiers under Title 48 Chapter 1, in order."""
    parts: list[str] = []

    def walk(node: dict, in_chapter: bool) -> None:
        here = in_chapter or (node.get("type") == "chapter" and node.get("identifier") == CHAPTER)
        if node.get("type") == "part":
            if here and not node.get("reserved") and re.fullmatch(r"\d+", str(node.get("identifier"))):
                parts.append(str(node["identifier"]))
            return
        for child in node.get("children") or []:
            walk(child, here)

    walk(structure, False)
    return parts


def download(raw_dir: Path, date: str | None = None, parts: Iterable[str] | None = None,
             refresh: bool = False, delay_s: float = 0.5, log=print) -> tuple[str, dict, list[Path]]:
    """Download structure + per-part XML into raw_dir/<date>/. Returns (date, title_meta, files)."""
    title_meta = latest_issue_date()
    date = date or title_meta["latest_issue_date"]
    out = raw_dir / date
    out.mkdir(parents=True, exist_ok=True)

    struct_path = out / "title-48_chapter-1_structure.json"
    if refresh or not struct_path.exists():
        struct_path.write_bytes(_get(f"{API}/structure/{date}/title-48.json?chapter={CHAPTER}"))
    structure = json.loads(struct_path.read_text(encoding="utf-8"))
    wanted = list(parts) if parts else chapter_parts(structure)

    files: list[Path] = []
    for part in wanted:
        path = out / f"title-48_chapter-1_part-{part}.xml"
        if refresh or not path.exists():
            t0 = time.time()
            body = _get(f"{API}/full/{date}/title-48.xml?chapter={CHAPTER}&part={part}")
            path.write_bytes(body)
            log(f"  part {part:>2}: {len(body)/1024:8.1f} KiB in {time.time()-t0:5.1f}s")
            time.sleep(delay_s)
        files.append(path)
    return date, title_meta, files


# --------------------------------------------------------------------------- parse

def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _text(el) -> str:
    return _clean("".join(el.itertext()))


def _table_text(table) -> str:
    lines: list[str] = []
    for el in table.iter():
        if el.tag == "CAPTION":
            lines.append(_text(el))
        elif el.tag == "TR":
            cells = [_text(c) for c in el if c.tag in ("TD", "TH")]
            if any(cells):
                lines.append(" | ".join(cells))
    return "\n".join(lines)


@dataclass
class _SectionState:
    tracker: LabelTracker
    seg: int = 0
    seg_name: str = ""
    pending_alt: bool = False


def _walk_section(el, st: _SectionState, out: list[dict]) -> None:
    for child in el:
        tag = child.tag
        if tag in SKIP_TAGS:
            continue
        if tag == "EXTRACT":
            if st.pending_alt:
                st.pending_alt = False
            else:
                st.seg += 1
            st.tracker.reset()
            _walk_section(child, st, out)
            continue
        if tag in HEADING_TAGS:
            text = _text(child)
            if text:
                out.append({"label": "", "text": text, "kind": "heading", "seg": st.seg, "seg_name": st.seg_name})
            continue
        if tag == "TABLE" or tag == "GPOTABLE":
            text = _table_text(child)
            if text:
                out.append({"label": path_to_label(st.tracker.path), "text": text, "kind": "table",
                            "seg": st.seg, "seg_name": st.seg_name})
            continue
        if tag.startswith("P") or tag.startswith("FP") or tag == "FTNT" or len(child) == 0:
            text = _text(child)
            if not text:
                continue
            alt = re.match(r"^Alternate\s+([IVX]+)\b", text)
            if alt and st.seg >= 1:
                st.seg += 1
                st.seg_name = f"Alternate {alt.group(1)}"
                st.pending_alt = True
                st.tracker.reset()
                out.append({"label": "", "text": text, "kind": "text", "seg": st.seg, "seg_name": st.seg_name})
                continue
            term = definition_term(text)
            if term:
                st.tracker.start_definition(term)
            st.tracker.push_labels(text)
            para = {"label": path_to_label(st.tracker.path), "text": text, "kind": "text",
                    "seg": st.seg, "seg_name": st.seg_name}
            if st.tracker.term:
                para["term"] = st.tracker.term
            out.append(para)
            continue
        _walk_section(child, st, out)  # DIV, NOTE, other containers


def _section_heading(head: str, section_id: str) -> str:
    h = _clean(head)
    if h.startswith(section_id):
        h = h[len(section_id):]
    h = h.strip().lstrip("—-").strip()
    return h[:-1] if h.endswith(".") else h


def parse_part_xml(xml_bytes: bytes, issue_date: str) -> list[dict]:
    root = ET.fromstring(xml_bytes)
    part_id = root.get("N", "")
    part_head = root.find("HEAD")
    part_heading = _clean(part_head.text or "") if part_head is not None else ""
    sections: list[dict] = []

    def walk(node, subpart: str, subpart_heading: str) -> None:
        for child in node:
            if child.tag == "DIV6":  # subpart
                head = child.find("HEAD")
                walk(child, child.get("N", ""), _text(head) if head is not None else "")
            elif child.tag == "DIV8":  # section
                sid = child.get("N", "")
                head = child.find("HEAD")
                heading = _section_heading(_text(head) if head is not None else "", sid)
                st = _SectionState(tracker=LabelTracker())
                paragraphs: list[dict] = []
                _walk_section(child, st, paragraphs)
                text = "\n".join(p["text"] for p in paragraphs)
                sections.append({
                    "section_id": sid,
                    "part": part_id,
                    "part_heading": part_heading,
                    "subpart": subpart,
                    "subpart_heading": subpart_heading,
                    "heading": heading,
                    "reserved": "[Reserved]" in heading or not text,
                    "text": text,
                    "paragraphs": paragraphs,
                    "url": f"https://www.ecfr.gov/on/{issue_date}/title-48/section-{sid}",
                })
            elif child.tag.startswith("DIV"):  # subject groups (DIV7) and other containers
                walk(child, subpart, subpart_heading)

    walk(root, "", "")
    return sections


def extract_clauses(sections: Iterable[dict]) -> list[dict]:
    """Build the Part 52 clause/provision index (number, title, current date, prescription)."""
    clauses: list[dict] = []
    for s in sections:
        sid = s["section_id"]
        if s["part"] != "52" or not CLAUSE_ID.match(sid):
            continue
        paras = s["paragraphs"]
        date = None
        dated_title = None
        for p in paras:
            if p["kind"] == "heading" and p.get("seg", 0) >= 1:
                m = DATE_TAIL.search(p["text"])
                if m:
                    date = normalize_date(m.group(1), m.group(2))
                    dated_title = _clean(p["text"][: m.start()])
                    break
        prescription = next((p["text"] for p in paras if p["kind"] == "text" and p["seg"] == 0
                             and p["text"].lower().startswith("as prescribed")), "")
        kind_match = KIND.search(prescription) if prescription else None
        presc_in = PRESCRIBED_IN.search(prescription) if prescription else None
        alternates = []
        for p in paras:
            m = ALTERNATE.match(p["text"])
            if m:
                alternates.append({"name": f"Alternate {m.group(1)}", "date": normalize_date(m.group(2), m.group(3))})
        clauses.append({
            "number": sid,
            "title": s["heading"],
            "dated_title": dated_title,
            "date": date,
            "kind": kind_match.group(1).lower() if kind_match else None,
            "prescribed_in": presc_in.group(1).strip() if presc_in else None,
            "prescription": prescription,
            "alternates": alternates,
            "reserved": bool(s.get("reserved")),
            "url": s["url"],
        })
    return clauses


def iter_sections(paths: Iterable[Path], issue_date: str) -> Iterator[dict]:
    for path in paths:
        yield from parse_part_xml(path.read_bytes(), issue_date)


def run_ingest(raw_dir: Path, processed_dir: Path, date: str | None = None, parts: list[str] | None = None,
               refresh: bool = False, log=print) -> dict:
    t0 = time.time()
    log(f"Fetching eCFR Title 48 Chapter 1 (safe XML parser: {SAFE_XML}) ...")
    issue_date, title_meta, files = download(raw_dir, date=date, parts=parts, refresh=refresh, log=log)
    processed_dir.mkdir(parents=True, exist_ok=True)

    sections = list(iter_sections(files, issue_date))
    with (processed_dir / "sections.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for s in sections:
            fh.write(json.dumps(s, ensure_ascii=False) + "\n")

    clauses = extract_clauses(sections)
    clause_doc = {
        "source": "eCFR versioner API, 48 CFR Chapter 1 Part 52 (subpart 52.2)",
        "issue_date": issue_date,
        "count": len(clauses),
        "clauses": clauses,
    }
    (processed_dir / "clauses.json").write_text(json.dumps(clause_doc, ensure_ascii=False, indent=1), encoding="utf-8")

    raw_bytes = sum(f.stat().st_size for f in files)
    manifest = {
        "source": "https://www.ecfr.gov/api/versioner/v1",
        "title": TITLE,
        "chapter": CHAPTER,
        "issue_date": issue_date,
        "latest_amended_on": title_meta.get("latest_amended_on"),
        "up_to_date_as_of": title_meta.get("up_to_date_as_of"),
        "fetched_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "parts": [f.stem.rsplit("part-", 1)[1] for f in files],
        "raw_xml_bytes": raw_bytes,
        "sections": len(sections),
        "sections_non_reserved": sum(1 for s in sections if not s["reserved"]),
        "clauses": len(clauses),
        "clauses_with_date": sum(1 for c in clauses if c["date"]),
        "sections_jsonl_bytes": (processed_dir / "sections.jsonl").stat().st_size,
        "clauses_json_bytes": (processed_dir / "clauses.json").stat().st_size,
        "elapsed_s": round(time.time() - t0, 1),
    }
    (processed_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest
