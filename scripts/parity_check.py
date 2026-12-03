"""Check that the Python and C# clause-date checkers produce identical findings.

    python scripts/parity_check.py [file ...]      (default: the two files in samples/)

Builds the C# project once (Release) and runs the compiled checker with --json on each
file, then compares every finding field and the summary with the Python checker.
Exit code 0 = identical, 1 = differences, 2 = dotnet unavailable.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from clausewise.clausecheck import check_document, load_clause_index  # noqa: E402

PROJECT = ROOT / "csharp" / "Clausewise.ClauseCheck" / "Clausewise.ClauseCheck.csproj"
DEFAULT_FILES = [ROOT / "samples" / "sample_solicitation.txt", ROOT / "samples" / "parity_cases.txt"]


def build_csharp() -> Path:
    out = ROOT / "csharp" / "Clausewise.ClauseCheck" / "bin" / "parity"
    subprocess.run(["dotnet", "build", str(PROJECT), "-c", "Release", "-o", str(out), "--nologo", "-v", "q"],
                   check=True, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return out / "Clausewise.ClauseCheck.dll"


def run_csharp(dll: Path, file: Path, clauses: Path) -> dict:
    proc = subprocess.run(["dotnet", str(dll), str(file), "--json", "--clauses", str(clauses)],
                          check=True, capture_output=True, text=True, encoding="utf-8")
    return json.loads(proc.stdout)


def compare(files: list[Path]) -> list[str]:
    clauses = ROOT / "data" / "processed" / "clauses.json"
    index = load_clause_index(clauses)
    dll = build_csharp()
    diffs: list[str] = []
    for f in files:
        py = check_document(f.read_text(encoding="utf-8"), index, source=f.name)
        cs = run_csharp(dll, f, clauses)
        if py["summary"] != cs["summary"]:
            diffs.append(f"{f.name}: summary differs: python={py['summary']} csharp={cs['summary']}")
        if len(py["findings"]) != len(cs["findings"]):
            diffs.append(f"{f.name}: {len(py['findings'])} python findings vs {len(cs['findings'])} csharp")
        for a, b in zip(py["findings"], cs["findings"]):
            if a != b:
                diffs.append(f"{f.name} line {a['line']}: python={a} csharp={b}")
        if py["clause_index_issue_date"] != cs["clause_index_issue_date"]:
            diffs.append(f"{f.name}: issue date differs")
    return diffs


def main(argv: list[str]) -> int:
    if shutil.which("dotnet") is None:
        print("dotnet not found on PATH", file=sys.stderr)
        return 2
    files = [Path(a) for a in argv] or DEFAULT_FILES
    diffs = compare(files)
    for d in diffs:
        print(d)
    if diffs:
        return 1
    total = sum(len(check_document(f.read_text(encoding="utf-8"),
                                   load_clause_index(ROOT / "data" / "processed" / "clauses.json"))["findings"])
                for f in files)
    print(f"parity OK: {len(files)} file(s), {total} findings identical in Python and C#")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
