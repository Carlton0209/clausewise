"""Clause-date checker: compare FAR clause dates cited in a document against the eCFR.

The C# implementation in csharp/Clausewise.ClauseCheck mirrors this module rule for
rule (same regexes, same line handling, same reason strings) and both read the
same data/processed/clauses.json; tests/test_parity.py checks they agree.

Statuses
  CURRENT   cited date equals the current eCFR date
  OUTDATED  cited date is older than the current eCFR date
  NO_DATE   clause is in the index but no date was cited
  UNKNOWN   clause number not in the index, [Reserved], or cited date newer than the index
"""

from __future__ import annotations

import json
import re
from pathlib import Path

# Keep these patterns in sync with ClauseChecker.cs
CLAUSE_REF = re.compile(r"(?<![0-9.])(52\.2[0-9]{2}-[0-9]{1,3})(?![0-9])")
DATE = re.compile(r"\(\s*(JAN|FEB|MAR|APR|MAY|JUNE?|JULY?|AUG|SEPT?|OCT|NOV|DEC)\.?\s*,?\s*([0-9]{4})\s*\)", re.I)
ALTERNATE = re.compile(r"\bAlternate\s+[IVX]+\b")
WS = re.compile(r"\s+")
TRIM_CHARS = " \t,;:-–—"
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
MAX_TITLE = 160

STATUSES = ("OUTDATED", "CURRENT", "UNKNOWN", "NO_DATE")


def parse_date(text: str) -> tuple[int, int] | None:
    """'NOV 2021' -> (2021, 11)."""
    m = re.fullmatch(r"([A-Za-z]{3,4})\s+([0-9]{4})", text.strip())
    if not m:
        return None
    mon = m.group(1).upper()[:3]
    if mon not in MONTHS:
        return None
    return int(m.group(2)), MONTHS.index(mon) + 1


def clause_index_from_doc(doc: dict) -> dict:
    return {"issue_date": doc.get("issue_date"), "clauses": {c["number"]: c for c in doc["clauses"]}}


def load_clause_index(path: Path) -> dict:
    return clause_index_from_doc(json.loads(Path(path).read_text(encoding="utf-8-sig")))


def _clean_title(s: str) -> str:
    s = WS.sub(" ", s).strip(TRIM_CHARS)
    return s[:MAX_TITLE]


def check_text(text: str, index: dict) -> list[dict]:
    clauses = index["clauses"]
    findings: list[dict] = []
    for line_no, raw in enumerate(text.lstrip("﻿").split("\n"), start=1):
        line = raw.rstrip("\r")
        matches = list(CLAUSE_REF.finditer(line))
        for i, m in enumerate(matches):
            number = m.group(1)
            end = matches[i + 1].start() if i + 1 < len(matches) else len(line)
            window = line[m.end():end]
            alt = ALTERNATE.search(window)
            dm = DATE.search(window)
            if alt and (dm is None or alt.start() < dm.start()):
                window = window[: alt.start()]
                dm = DATE.search(window)
            cited_date = f"{dm.group(1).upper()[:3]} {dm.group(2)}" if dm else None
            cited_title = _clean_title(window[: dm.start()] if dm else window)
            entry = clauses.get(number)
            current = entry.get("date") if entry else None
            if entry is None:
                status, reason = "UNKNOWN", "clause number not found in eCFR Part 52 index"
            elif entry.get("reserved") or not current:
                status, reason = "UNKNOWN", "clause is [Reserved] in the eCFR"
            elif cited_date is None:
                status, reason = "NO_DATE", f"no date cited; current is {current}"
            else:
                c, k = parse_date(cited_date), parse_date(current)
                if c == k:
                    status, reason = "CURRENT", "matches current eCFR date"
                elif c < k:  # type: ignore[operator]
                    status, reason = "OUTDATED", f"cited {cited_date} is older than current {current}"
                else:
                    status, reason = "UNKNOWN", f"cited {cited_date} is later than eCFR date {current}"
            findings.append({
                "line": line_no,
                "clause": number,
                "cited_title": cited_title,
                "cited_date": cited_date,
                "current_date": current,
                "current_title": entry.get("title") if entry else None,
                "status": status,
                "reason": reason,
            })
    return findings


def summarize(findings: list[dict]) -> dict:
    summary = {s: 0 for s in STATUSES}
    for f in findings:
        summary[f["status"]] += 1
    summary["total"] = len(findings)
    return summary


def check_document(text: str, index: dict, source: str = "") -> dict:
    findings = check_text(text, index)
    return {
        "source": source,
        "clause_index_issue_date": index.get("issue_date"),
        "findings": findings,
        "summary": summarize(findings),
    }


def format_table(report: dict) -> str:
    rows = [f"Clause-date check against eCFR issue {report['clause_index_issue_date']}  ({report['source']})", ""]
    rows.append(f"{'LINE':>4}  {'CLAUSE':<11} {'CITED':<9} {'CURRENT':<9} {'STATUS':<9} REASON")
    for f in report["findings"]:
        rows.append(f"{f['line']:>4}  {f['clause']:<11} {f['cited_date'] or '-':<9} {f['current_date'] or '-':<9} "
                    f"{f['status']:<9} {f['reason']}")
    s = report["summary"]
    rows.append("")
    rows.append(f"{s['total']} references: {s['OUTDATED']} OUTDATED, {s['CURRENT']} CURRENT, "
                f"{s['NO_DATE']} NO_DATE, {s['UNKNOWN']} UNKNOWN")
    return "\n".join(rows)
