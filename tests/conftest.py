import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures"
sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def offline_env(monkeypatch):
    """Tests never reach AWS: force the offline provider and no remote index."""
    monkeypatch.setenv("CLAUSEWISE_LLM_PROVIDER", "none")
    monkeypatch.setenv("CLAUSEWISE_ENABLE_TITAN", "0")
    monkeypatch.setenv("CLAUSEWISE_JUDGE", "0")
    monkeypatch.delenv("INDEX_BUCKET", raising=False)


@pytest.fixture(scope="session")
def mini_sections():
    with (FIX / "mini_sections.jsonl").open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh]


@pytest.fixture(scope="session")
def mini_clause_path():
    return FIX / "mini_clauses.json"


@pytest.fixture(scope="session")
def mini_index_dir(tmp_path_factory, mini_sections, mini_clause_path):
    from clausewise.index import build_index

    out = tmp_path_factory.mktemp("index") / "structural"
    build_index(mini_sections, "structural", out, "2026-11-19", clauses_path=mini_clause_path, log=lambda *a: None)
    return out


@pytest.fixture
def mini_index(mini_index_dir):
    from clausewise.index import load_index

    return load_index(mini_index_dir, cache=False)


# ---- fake Anthropic (Bedrock Mantle) client -------------------------------------------------

class FakeMessages:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


class FakeClient:
    def __init__(self, responses):
        self.messages = FakeMessages(responses)
        self.beta = SimpleNamespace(messages=self.messages)


def fake_response(data, stop_reason="end_turn", model="anthropic.claude-opus-5-5", iterations=None, category=None):
    text = data if isinstance(data, str) else json.dumps(data)
    return SimpleNamespace(
        stop_reason=stop_reason,
        stop_details=SimpleNamespace(type="refusal", category=category, explanation="") if stop_reason == "refusal" else None,
        content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)],
        model=model,
        usage=SimpleNamespace(input_tokens=1200, output_tokens=300, cache_read_input_tokens=0, iterations=iterations),
    )
