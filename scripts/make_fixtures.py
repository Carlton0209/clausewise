"""Regenerate the small test fixtures in tests/fixtures/ from the processed corpus.

    python scripts/make_fixtures.py

The fixtures are real FAR text (a U.S. Government work) for a handful of sections, so
unit tests run fast and do not need the full 15 MB sections.jsonl. FAR 2.101 is trimmed
to a few definitions.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROCESSED = ROOT / "data" / "processed"
OUT = ROOT / "tests" / "fixtures"

SECTIONS = ["13.003", "13.201", "19.502-2", "15.404-1", "15.506", "4.1903", "52.204-21", "52.233-1",
            "17.207", "32.907", "9.104-1", "33.103", "6.302-1", "6.304", "49.402-1", "4.1102",
            "18.201", "22.1500", "28.102-1"]
DEFINITIONS_KEEP = {"Micro-purchase", "Micro-purchase threshold", "Simplified acquisition threshold", "Offer",
                    "Contracting officer"}
CLAUSES = ["52.204-7", "52.204-21", "52.212-1", "52.212-4", "52.219-14", "52.222-50", "52.232-33", "52.233-1",
           "52.252-2", "52.219-9", "52.203-1"]


def main() -> int:
    wanted = set(SECTIONS) | {"2.101"}
    picked: dict[str, dict] = {}
    with (PROCESSED / "sections.jsonl").open(encoding="utf-8") as fh:
        for line in fh:
            s = json.loads(line)
            if s["section_id"] in wanted:
                picked[s["section_id"]] = s
    d = picked["2.101"]
    d["paragraphs"] = [p for p in d["paragraphs"] if p.get("term") in DEFINITIONS_KEEP]
    d["text"] = "\n".join(p["text"] for p in d["paragraphs"])
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "mini_sections.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for sid in ["2.101", *SECTIONS]:
            fh.write(json.dumps(picked[sid], ensure_ascii=False) + "\n")

    doc = json.loads((PROCESSED / "clauses.json").read_text(encoding="utf-8"))
    keep = [c for c in doc["clauses"] if c["number"] in set(CLAUSES)]
    mini = {"source": doc["source"], "issue_date": doc["issue_date"], "count": len(keep), "clauses": keep}
    (OUT / "mini_clauses.json").write_text(json.dumps(mini, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {len(picked)} sections and {len(keep)} clauses to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
