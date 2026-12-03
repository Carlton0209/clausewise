import io
import json

import numpy as np
import pytest

from clausewise.embedders import BM25Embedder, TitanEmbedder, rrf_fuse, top_k
from clausewise.index import load_index
from clausewise.retrieve import Retriever, definition_target, section_ranking


DOCS = [
    "The micro-purchase threshold applies to purchase card buys.",
    "Price analysis techniques include comparison of proposed prices.",
    "Debriefing requests must be received within 3 days after notification.",
]


def test_bm25_ranks_matching_doc_first_and_roundtrips():
    bm = BM25Embedder()
    bm.fit(DOCS)
    assert int(np.argmax(bm.scores("price analysis techniques"))) == 1
    assert int(np.argmax(bm.scores("debriefings requested"))) == 2  # stemming: debriefings -> debrief
    arrays = bm.to_arrays()
    assert all(a.dtype != object for a in arrays.values())  # loadable with allow_pickle=False
    again = BM25Embedder.from_arrays(arrays)
    np.testing.assert_allclose(again.scores("micro-purchase threshold"), bm.scores("micro-purchase threshold"))
    assert again.scores("zzzz-not-a-term").sum() == 0


def test_rrf_and_top_k():
    fused = rrf_fuse([np.array([2, 0, 1]), np.array([2, 1])], n=3)
    assert list(top_k(fused, 3)) == [2, 1, 0]


class FakeBedrockRuntime:
    def __init__(self):
        self.bodies = []

    def invoke_model(self, modelId, body, contentType, accept):
        req = json.loads(body)
        self.bodies.append((modelId, req))
        text = req["inputText"].lower()
        vec = [1.0 if "price" in text else 0.0, 1.0 if "debrief" in text else 0.0] + [0.01] * (req["dimensions"] - 2)
        return {"body": io.BytesIO(json.dumps({"embedding": vec, "inputTextTokenCount": 5}).encode())}


def test_titan_embedder_with_fake_runtime():
    fake = FakeBedrockRuntime()
    titan = TitanEmbedder(dimensions=512, client=fake, max_workers=1)
    titan.fit(DOCS)
    assert titan.vectors.shape == (3, 512) and titan.vectors.dtype == np.float16
    model_id, req = fake.bodies[0]
    assert model_id == "amazon.titan-embed-text-v2:0"
    assert req["dimensions"] == 512 and req["normalize"] is True
    assert int(np.argmax(titan.scores("price analysis"))) == 1


def test_hybrid_mode_requires_vectors(mini_index):
    with pytest.raises(RuntimeError):
        Retriever(mini_index, mode="hybrid")


def test_definition_target():
    assert definition_target("What is the micro-purchase threshold?") == "micro-purchase threshold"
    assert definition_target("Define simplified acquisition threshold") == "simplified acquisition threshold"
    assert definition_target("What does offer mean under the FAR?") == "offer"
    assert definition_target("When must a debriefing be requested?") is None


def test_definition_boost_surfaces_2101(mini_index):
    ranked = section_ranking([h.chunk for h in Retriever(mini_index).search("What is the micro-purchase threshold?", k=5)])
    assert ranked[0] == "2.101"
    no_boost = Retriever(mini_index, definition_boost=False).search("What is the micro-purchase threshold?", k=5)
    assert no_boost  # still returns results without the boost


def test_section_ranking_dedupes_and_expands_multi_section_chunks():
    chunks = [{"section_id": "1.1", "section_ids": ["1.1", "1.2"]}, {"section_id": "1.2", "section_ids": ["1.2"]},
              {"section_id": "1.3", "section_ids": ["1.3"]}]
    assert section_ranking(chunks) == ["1.1", "1.2", "1.3"]
    assert section_ranking(chunks, use_all_sections=False) == ["1.1", "1.2", "1.3"]


class FakeS3:
    def __init__(self, root):
        self.root = root
        self.keys = []

    def download_file(self, bucket, key, dest):
        self.keys.append((bucket, key))
        name = key.rsplit("/", 1)[1]
        with open(self.root / name, "rb") as src, open(dest, "wb") as out:
            out.write(src.read())


def test_load_index_from_s3_uri(mini_index_dir, tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
    fake = FakeS3(mini_index_dir)
    idx = load_index("s3://bucket-x/index/structural", s3_client=fake, cache=False)
    assert idx.source == "s3://bucket-x/index/structural"
    assert {k for _, k in fake.keys} >= {"index/structural/index.npz", "index/structural/chunks.jsonl",
                                         "index/structural/meta.json"}
    assert len(idx.chunks) > 0 and "52.204-21" in idx.sections and idx.clauses["issue_date"] == "2026-11-19"
