from clausewise.checks import Check, apply_checks, downgrade, retrieval_support_check, run_checks, scope_check

CORPUS = {
    "2.101": {"text": "Micro-purchase threshold means $15,000, except it means $2,000 for construction."},
    "13.201": {"text": "Purchases at or below the micro-purchase threshold may be conducted using any method."},
}


def answer(text, cites, conf="high", review=False, reason=""):
    return {"answer": text, "citations": cites, "confidence": conf, "needs_human_review": review,
            "review_reason": reason}


def failed(checks):
    return {c.name for c in checks if not c.passed}


def test_good_answer_passes_everything():
    a = answer("The micro-purchase threshold is $15,000 (FAR 2.101).", ["2.101"])
    checks = run_checks("What is the micro-purchase threshold?", a, ["2.101", "13.201"], CORPUS,
                        [CORPUS["2.101"]["text"]])
    assert failed(checks) == set()
    out = apply_checks(a, checks)
    assert out["confidence"] == "high" and out["needs_human_review"] is False and out["review_reason"] == ""


def test_citation_failures():
    a = answer("Something.", ["2.101", "99.999"])
    checks = run_checks("What applies?", a, ["13.201"], CORPUS, ["text"])
    assert {"citations_in_retrieved_set", "citations_exist_in_corpus"} <= failed(checks)
    assert "has_citation" in failed(run_checks("q", answer("x", []), [], CORPUS, []))


def test_money_question_needs_amount_in_cited_text():
    a = answer("Use any method.", ["13.201"])
    checks = run_checks("What is the dollar threshold for micro-purchases?", a, ["13.201"], CORPUS,
                        [CORPUS["13.201"]["text"]])
    assert "numeric_support" in failed(checks)


def test_ungrounded_amount_in_answer_is_flagged():
    a = answer("The threshold is $25,000.", ["2.101"])
    checks = run_checks("What is the micro-purchase threshold?", a, ["2.101"], CORPUS, [CORPUS["2.101"]["text"]])
    assert "answer_amounts_grounded" in failed(checks)


def test_scope_and_support_checks():
    assert not scope_check("What does DFARS 252.204-7012 require?").passed
    assert not scope_check("What is our command's internal policy on purchase cards?").passed
    assert scope_check("What is the simplified acquisition threshold?").passed
    assert not retrieval_support_check("zebra quantum lasagna", ["contract clause text"]).passed
    assert retrieval_support_check("micro-purchase threshold", ["the micro-purchase threshold"]).passed


def test_each_failure_downgrades_one_level_and_forces_review():
    assert downgrade("high", 1) == "medium" and downgrade("high", 5) == "low"
    a = answer("x", ["2.101"], conf="high")
    out = apply_checks(a, [Check("a", False, "first"), Check("b", True), Check("c", False, "second")])
    assert out["confidence"] == "low"
    assert out["needs_human_review"] is True
    assert out["review_reason"] == "a: first; c: second"


def test_low_confidence_always_needs_review():
    out = apply_checks(answer("x", ["2.101"], conf="low"), [])
    assert out["needs_human_review"] is True and out["review_reason"]
