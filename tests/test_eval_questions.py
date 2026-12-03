"""The eval set is only meaningful if its gold labels hold: verify them against the corpus."""

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SECTIONS = ROOT / "data" / "processed" / "sections.jsonl"


def _questions():
    with (ROOT / "eval" / "questions.jsonl").open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh]


def test_question_file_shape():
    qs = _questions()
    ids = [q["id"] for q in qs]
    assert len(ids) == len(set(ids))
    answerable = [q for q in qs if not q.get("trap")]
    traps = [q for q in qs if q.get("trap")]
    assert len(answerable) >= 30 and len(traps) >= 3
    assert all(q["gold_sections"] and q["evidence"] for q in answerable)
    assert all(not q["gold_sections"] for q in traps)


@pytest.mark.skipif(not SECTIONS.exists(), reason="run `python -m clausewise ingest` to build the corpus")
def test_gold_sections_exist_and_contain_the_evidence():
    norm = lambda t: re.sub(r"\s+", " ", t).lower()  # noqa: E731
    corpus = {}
    with SECTIONS.open(encoding="utf-8") as fh:
        for line in fh:
            s = json.loads(line)
            corpus[s["section_id"]] = s
    for q in _questions():
        if q.get("trap"):
            continue
        for g in q["gold_sections"]:
            assert g in corpus and not corpus[g]["reserved"], f"{q['id']}: gold {g} missing from corpus"
        assert any(norm(q["evidence"]) in norm(corpus[g]["text"]) for g in q["gold_sections"]), \
            f"{q['id']}: evidence phrase not found in any gold section"
