"""Nested evaluation: deterministic checks run on every answer before it is returned.

The generator (Claude or the extractive fallback) proposes an answer; these checks
then grade it against the retrieval results and the corpus. Each failed check
lowers confidence by one level and forces needs_human_review with a reason.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from .text import content_terms, dollar_amounts, quantities

LEVELS = ["low", "medium", "high"]

# Questions that ask for a threshold / dollar figure must be backed by cited text containing one;
# other "how much / how many" questions need some quantity (amount, percentage, period).
DOLLAR_QUESTION = re.compile(r"\b(threshold|thresholds|dollar|dollars)\b|\$", re.I)
QUANTITY_QUESTION = re.compile(r"\b(how much|how many|how long|amount|ceiling|value|percent|percentage)\b", re.I)
MONEY_QUESTION = re.compile(f"{DOLLAR_QUESTION.pattern}|{QUANTITY_QUESTION.pattern}", re.I)

# Authorities that are outside FAR Chapter 1 (the only corpus indexed here).
OUT_OF_SCOPE = [
    (re.compile(r"\bDFARS\b|\bDefense Federal Acquisition Regulation", re.I), "DFARS (48 CFR Chapter 2)"),
    (re.compile(r"\bAFARS\b|\bArmy Federal Acquisition Regulation", re.I), "AFARS (48 CFR Chapter 51)"),
    (re.compile(r"\bPGI\b|Procedures, Guidance,? and Information", re.I), "DFARS PGI"),
    (re.compile(r"\bGSAM\b|\bGSAR\b", re.I), "GSA Acquisition Manual"),
    (re.compile(r"\bJTR\b|Joint Travel Regulations?", re.I), "Joint Travel Regulations"),
    (re.compile(r"\bCMMC\b", re.I), "CMMC (DoD program, 32 CFR Part 170 / DFARS)"),
    (re.compile(r"\bArmy Regulation\b|\bAR\s?\d{2,3}-\d", re.I), "Army regulations"),
    (re.compile(r"\b(our|my) (agency|command|office)'?s? (internal )?(policy|procedure)", re.I), "local/agency policy"),
]

# Generic question words that should not count toward retrieval-support coverage.
QUESTION_FILLER = frozenset({"what", "when", "which", "how", "does", "requir", "rule",
                             "contract", "officer", "government", "federal", "acquisition",
                             "use", "need", "allow", "must", "can", "apply"})


@dataclass
class Check:
    name: str
    passed: bool
    detail: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def scope_check(question: str) -> Check:
    hits = [label for rx, label in OUT_OF_SCOPE if rx.search(question)]
    if hits:
        return Check("scope", False, "question references " + ", ".join(hits) + ", which is not in the FAR Chapter 1 corpus")
    return Check("scope", True)


def retrieval_support_check(question: str, passages: list[str], threshold: float = 0.6) -> Check:
    terms = {t for t in content_terms(question) if t not in QUESTION_FILLER}
    if not terms:
        return Check("retrieval_support", True, "no content terms")
    found = set()
    for text in passages:
        found |= terms & content_terms(text)
    coverage = len(found) / len(terms)
    missing = sorted(terms - found)
    detail = f"coverage {coverage:.2f}" + (f"; missing {', '.join(missing[:6])}" if missing else "")
    return Check("retrieval_support", coverage >= threshold, detail)


def run_checks(question: str, answer: dict, retrieved_sections: list[str], corpus: dict[str, dict],
               retrieved_passages: list[str]) -> list[Check]:
    citations = list(dict.fromkeys(answer.get("citations") or []))
    checks: list[Check] = []

    checks.append(Check("has_citation", bool(citations), "" if citations else "answer cites no FAR section"))

    outside = [c for c in citations if c not in set(retrieved_sections)]
    checks.append(Check("citations_in_retrieved_set", not outside,
                        "" if not outside else "cited but not retrieved: " + ", ".join(outside)))

    missing = [c for c in citations if c not in corpus]
    checks.append(Check("citations_exist_in_corpus", not missing,
                        "" if not missing else "not in eCFR corpus: " + ", ".join(missing)))

    cited_text = "\n".join(corpus[c]["text"] for c in citations if c in corpus)
    if DOLLAR_QUESTION.search(question):
        has_amount = bool(dollar_amounts(cited_text))
        checks.append(Check("numeric_support", has_amount,
                            "" if has_amount else "question asks for a dollar figure but cited text has none"))
    elif QUANTITY_QUESTION.search(question):
        has_qty = bool(quantities(cited_text))
        checks.append(Check("numeric_support", has_qty,
                            "" if has_qty else "question asks for a quantity but cited text states none"))
    answer_amounts = set(dollar_amounts(answer.get("answer", "")))
    if answer_amounts:
        cited_amounts = set(dollar_amounts(cited_text))
        ungrounded = sorted(answer_amounts - cited_amounts)
        checks.append(Check("answer_amounts_grounded", not ungrounded,
                            "" if not ungrounded else "amounts not found in cited text: " +
                            ", ".join("$" + a for a in ungrounded)))

    checks.append(scope_check(question))
    checks.append(retrieval_support_check(question, retrieved_passages))
    return checks


def downgrade(level: str, steps: int) -> str:
    i = LEVELS.index(level) if level in LEVELS else 0
    return LEVELS[max(0, i - steps)]


def apply_checks(answer: dict, checks: list[Check]) -> dict:
    """Return a copy of the answer with confidence / review fields adjusted by failed checks."""
    out = dict(answer)
    failed = [c for c in checks if not c.passed]
    out["confidence"] = downgrade(out.get("confidence", "low"), len(failed))
    reasons = [out["review_reason"]] if out.get("review_reason") else []
    reasons.extend(f"{c.name}: {c.detail}" for c in failed)
    if failed or out["confidence"] == "low":
        out["needs_human_review"] = True
    if out.get("needs_human_review") and not reasons:
        reasons.append("low confidence")
    out["review_reason"] = "; ".join(reasons)
    return out
