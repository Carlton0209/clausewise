"""Retrieval scorers behind one interface.

BM25Embedder   lexical, pure numpy, fully offline (the default).
TitanEmbedder  Amazon Titan Text Embeddings V2 through bedrock-runtime InvokeModel
               (512 dims, normalized). Requires AWS; only used when explicitly enabled.

Both expose fit(texts) / scores(query) and serialize to plain numpy arrays so the
whole index fits in one .npz (no pickle) that can be pulled from S3 on cold start.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol

import numpy as np

from .text import tokenize


class Embedder(Protocol):
    name: str

    def fit(self, texts: list[str]) -> None: ...

    def scores(self, query: str) -> np.ndarray: ...

    def to_arrays(self) -> dict[str, np.ndarray]: ...


class BM25Embedder:
    """Okapi BM25 over a term-major (inverted) CSR matrix of term frequencies."""

    name = "bm25"

    def __init__(self, k1: float = 1.2, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.vocab: dict[str, int] = {}
        self.indptr = np.zeros(1, dtype=np.int64)
        self.docs = np.zeros(0, dtype=np.int32)
        self.tf = np.zeros(0, dtype=np.float32)
        self.idf = np.zeros(0, dtype=np.float32)
        self.doc_len = np.zeros(0, dtype=np.float32)

    # -- build
    def fit(self, texts: list[str]) -> None:
        postings: dict[str, dict[int, int]] = {}
        doc_len = np.zeros(len(texts), dtype=np.float32)
        for d, text in enumerate(texts):
            toks = tokenize(text)
            doc_len[d] = len(toks)
            for t in toks:
                postings.setdefault(t, {}).setdefault(d, 0)
                postings[t][d] += 1
        terms = sorted(postings)
        self.vocab = {t: i for i, t in enumerate(terms)}
        indptr = [0]
        docs: list[int] = []
        tf: list[int] = []
        for t in terms:
            plist = postings[t]
            for d in sorted(plist):
                docs.append(d)
                tf.append(plist[d])
            indptr.append(len(docs))
        self.indptr = np.asarray(indptr, dtype=np.int64)
        self.docs = np.asarray(docs, dtype=np.int32)
        self.tf = np.asarray(tf, dtype=np.float32)
        n = len(texts)
        df = np.diff(self.indptr).astype(np.float32)
        self.idf = np.log(1.0 + (n - df + 0.5) / (df + 0.5)).astype(np.float32)
        self.doc_len = doc_len

    # -- query
    def scores(self, query: str) -> np.ndarray:
        n = len(self.doc_len)
        out = np.zeros(n, dtype=np.float32)
        if n == 0:
            return out
        avgdl = float(self.doc_len.mean()) or 1.0
        norm = self.k1 * (1.0 - self.b + self.b * self.doc_len / avgdl)
        for term in set(tokenize(query)):
            i = self.vocab.get(term)
            if i is None:
                continue
            a, z = self.indptr[i], self.indptr[i + 1]
            docs = self.docs[a:z]
            tf = self.tf[a:z]
            out[docs] += self.idf[i] * tf * (self.k1 + 1.0) / (tf + norm[docs])
        return out

    def idf_of(self, term: str) -> float:
        i = self.vocab.get(term)
        return float(self.idf[i]) if i is not None else 0.0

    # -- (de)serialization
    def to_arrays(self) -> dict[str, np.ndarray]:
        terms = sorted(self.vocab, key=self.vocab.get)
        return {
            "bm25__vocab": np.asarray(terms, dtype=np.str_),
            "bm25__indptr": self.indptr,
            "bm25__docs": self.docs,
            "bm25__tf": self.tf.astype(np.uint16),
            "bm25__idf": self.idf,
            "bm25__doc_len": self.doc_len,
            "bm25__params": np.asarray([self.k1, self.b], dtype=np.float32),
        }

    @classmethod
    def from_arrays(cls, arrays) -> "BM25Embedder":
        k1, b = (float(x) for x in arrays["bm25__params"])
        self = cls(k1=k1, b=b)
        self.vocab = {str(t): i for i, t in enumerate(arrays["bm25__vocab"].tolist())}
        self.indptr = arrays["bm25__indptr"]
        self.docs = arrays["bm25__docs"]
        self.tf = arrays["bm25__tf"].astype(np.float32)
        self.idf = arrays["bm25__idf"]
        self.doc_len = arrays["bm25__doc_len"]
        return self


class TitanEmbedder:
    """Dense retrieval with amazon.titan-embed-text-v2:0 (bedrock-runtime InvokeModel).

    Untested against AWS in this repo (no account was used); request/response
    shapes follow the Titan Text Embeddings V2 InvokeModel contract:
      request  {"inputText": str, "dimensions": 256|512|1024, "normalize": bool}
      response {"embedding": [float], "inputTextTokenCount": int}
    """

    name = "titan"
    MAX_CHARS = 40_000  # Titan V2 accepts up to 8k tokens / 50k characters per call

    def __init__(self, model_id: str = "amazon.titan-embed-text-v2:0", dimensions: int = 512,
                 region: str | None = None, client=None, max_workers: int = 8) -> None:
        self.model_id = model_id
        self.dimensions = dimensions
        self.region = region
        self._client = client
        self.max_workers = max_workers
        self.vectors = np.zeros((0, dimensions), dtype=np.float16)

    @property
    def client(self):
        if self._client is None:
            import boto3  # lazy: keeps the offline path free of AWS SDK imports

            self._client = boto3.client("bedrock-runtime", region_name=self.region)
        return self._client

    def embed(self, text: str) -> np.ndarray:
        body = json.dumps({"inputText": text[: self.MAX_CHARS], "dimensions": self.dimensions, "normalize": True})
        resp = self.client.invoke_model(modelId=self.model_id, body=body,
                                        contentType="application/json", accept="application/json")
        payload = json.loads(resp["body"].read())
        vec = np.asarray(payload["embedding"], dtype=np.float32)
        norm = float(np.linalg.norm(vec)) or 1.0
        return vec / norm

    def fit(self, texts: list[str]) -> None:
        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            vecs = list(pool.map(self.embed, texts))
        self.vectors = np.vstack(vecs).astype(np.float16) if vecs else self.vectors

    def scores(self, query: str) -> np.ndarray:
        q = self.embed(query).astype(np.float32)
        return self.vectors.astype(np.float32) @ q

    def to_arrays(self) -> dict[str, np.ndarray]:
        return {"titan__vectors": self.vectors}

    @classmethod
    def from_arrays(cls, arrays, model_id: str, dimensions: int, region: str | None = None,
                    client=None) -> "TitanEmbedder":
        self = cls(model_id=model_id, dimensions=dimensions, region=region, client=client)
        self.vectors = arrays["titan__vectors"]
        return self


def rrf_fuse(rankings: list[np.ndarray], k: int = 60, n: int | None = None) -> np.ndarray:
    """Reciprocal-rank fusion. Each ranking is an array of doc indices, best first."""
    if n is None:
        n = int(max(r.max() for r in rankings if len(r)) + 1) if rankings else 0
    fused = np.zeros(n, dtype=np.float64)
    for ranking in rankings:
        ranks = np.arange(1, len(ranking) + 1, dtype=np.float64)
        fused[ranking] += 1.0 / (k + ranks)
    return fused


def top_k(scores: np.ndarray, k: int) -> np.ndarray:
    k = min(k, len(scores))
    if k <= 0:
        return np.zeros(0, dtype=np.int64)
    idx = np.argpartition(-scores, k - 1)[:k]
    return idx[np.argsort(-scores[idx], kind="stable")]

