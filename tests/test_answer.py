from clausewise.answer import Clausewise
from clausewise.config import Settings
from clausewise.extractive import FALLBACK_REASON
from clausewise.generate import BedrockGenerator, Generation, LLMUnavailable
from tests.conftest import FakeClient, fake_response


class StubGenerator:
    def __init__(self, data=None, exc=None, verdict=None):
        self.data, self.exc, self.verdict = data, exc, verdict

    def generate(self, question, passages):
        if self.exc:
            raise self.exc
        return Generation(data=dict(self.data), model="anthropic.claude-opus-5-5", stop_reason="end_turn")

    def judge(self, question, answer, cited):
        return self.verdict


def test_offline_extractive_answer(mini_index):
    r = Clausewise(mini_index, Settings()).ask("What is the micro-purchase threshold?")
    assert r["mode"] == "extractive"
    assert r["citations"][0] == "2.101"
    assert "$15,000" in r["answer"]
    assert r["confidence"] == "low" and r["needs_human_review"] is True
    assert r["review_reason"].startswith(FALLBACK_REASON)
    assert r["sources"][0]["url"].endswith("/title-48/section-2.101")
    assert all(c["passed"] for c in r["checks"])


def test_llm_answer_that_passes_checks_keeps_confidence(mini_index):
    good = {"answer": "The micro-purchase threshold is $15,000 (2.101).", "citations": ["2.101"],
            "confidence": "high", "needs_human_review": False, "review_reason": ""}
    r = Clausewise(mini_index, Settings(), generator=StubGenerator(good)).ask("What is the micro-purchase threshold?")
    assert r["mode"] == "llm" and r["confidence"] == "high" and r["needs_human_review"] is False


def test_llm_citation_outside_retrieved_set_is_downgraded(mini_index):
    bad = {"answer": "See FAR 52.249-8.", "citations": ["52.249-8"], "confidence": "high",
           "needs_human_review": False, "review_reason": ""}
    r = Clausewise(mini_index, Settings(), generator=StubGenerator(bad)).ask("What is the micro-purchase threshold?")
    failed = {c["name"] for c in r["checks"] if not c["passed"]}
    assert {"citations_in_retrieved_set", "citations_exist_in_corpus"} <= failed
    assert r["confidence"] == "low" and r["needs_human_review"] is True
    assert "cited but not retrieved: 52.249-8" in r["review_reason"]


def test_llm_hallucinated_amount_is_flagged(mini_index):
    wrong = {"answer": "The micro-purchase threshold is $10,000.", "citations": ["2.101"], "confidence": "high",
             "needs_human_review": False, "review_reason": ""}
    r = Clausewise(mini_index, Settings(), generator=StubGenerator(wrong)).ask("What is the micro-purchase threshold?")
    assert r["confidence"] == "medium" and r["needs_human_review"] is True
    assert "answer_amounts_grounded" in r["review_reason"]


def test_generator_failure_degrades_to_sources_only(mini_index):
    app = Clausewise(mini_index, Settings(), generator=StubGenerator(exc=LLMUnavailable("Bedrock endpoint unreachable")))
    r = app.ask("What is the micro-purchase threshold?")
    assert r["mode"] == "extractive"
    assert r["review_reason"].startswith(f"{FALLBACK_REASON} (Bedrock endpoint unreachable)")
    app = Clausewise(mini_index, Settings(), generator=StubGenerator(exc=KeyError("boom")))
    assert app.ask("What is the micro-purchase threshold?")["mode"] == "extractive"


def test_refusal_through_real_generator_degrades(mini_index):
    s = Settings(llm_provider="bedrock")
    g = BedrockGenerator(s, client=FakeClient([fake_response("", stop_reason="refusal")]))
    r = Clausewise(mini_index, s, generator=g).ask("What is the micro-purchase threshold?")
    assert r["mode"] == "extractive" and "model declined" in r["review_reason"]


def test_judge_flags_unfaithful_answer(mini_index):
    good = {"answer": "The micro-purchase threshold is $15,000 (2.101).", "citations": ["2.101"],
            "confidence": "high", "needs_human_review": False, "review_reason": ""}
    stub = StubGenerator(good, verdict={"faithful": False, "unsupported_claims": ["claims X"], "rationale": ""})
    r = Clausewise(mini_index, Settings(), generator=stub).ask("What is the micro-purchase threshold?", judge=True)
    assert "llm_judge_faithful: claims X" in r["review_reason"] and r["needs_human_review"] is True


def test_out_of_scope_question_is_flagged(mini_index):
    r = Clausewise(mini_index, Settings()).ask("What CMMC level does the DFARS require?")
    failed = {c["name"] for c in r["checks"] if not c["passed"]}
    assert "scope" in failed


def test_input_validation(mini_index):
    import pytest

    app = Clausewise(mini_index, Settings())
    with pytest.raises(ValueError):
        app.ask("   ")
    with pytest.raises(ValueError):
        app.ask("x" * 2001)
