"""Build, save and load retrieval indexes.

On-disk layout of one index directory (one per chunking strategy):
  meta.json            strategy, eCFR issue date, embedders present, counts
  chunks.jsonl         chunk text + section ids + breadcrumb
  index.npz            BM25 inverted index (+ Titan float16 vectors if built); no pickle
  sections.jsonl.gz    section id -> heading, url, text (for citation checks)
  clauses.json         Part 52 clause index (for /check-clauses)

The same directory can live on local disk or under an S3 prefix; load_index()
pulls it into /tmp on a Lambda cold start and caches it for warm invocations.
"""

from __future__ import annotations

import gzip
import json
import os
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .chunking import Chunk, chunk as make_chunks
from .embedders import BM25Embedder, TitanEmbedder

INDEX_FILES = ("meta.json", "chunks.jsonl", "index.npz", "sections.jsonl.gz", "clauses.json")


def load_sections(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


@dataclass
class Index:
    strategy: str
    meta: dict
    chunks: list[dict]
    bm25: BM25Embedder
    titan: TitanEmbedder | None = None
    sections: dict[str, dict] = field(default_factory=dict)
    clauses: dict | None = None
    source: str = ""

    @property
    def embedders(self) -> list[str]:
        return ["bm25"] + (["titan"] if self.titan is not None else [])


def build_index(sections: list[dict], strategy: str, out_dir: Path, issue_date: str,
                clauses_path: Path | None = None, titan: TitanEmbedder | None = None, log=print) -> dict:
    t0 = time.time()
    chunks: list[Chunk] = make_chunks(sections, strategy)
    texts = [c.text for c in chunks]
    bm25 = BM25Embedder()
    bm25.fit(texts)
    arrays = bm25.to_arrays()
    if titan is not None:
        log(f"  embedding {len(texts)} chunks with {titan.model_id} ({titan.dimensions} dims) ...")
        titan.fit(texts)
        arrays.update(titan.to_arrays())

    out_dir.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out_dir / "index.npz", **arrays)
    with (out_dir / "chunks.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for c in chunks:
            fh.write(json.dumps(c.to_dict(), ensure_ascii=False) + "\n")
    with gzip.open(out_dir / "sections.jsonl.gz", "wt", encoding="utf-8", newline="\n") as fh:
        for s in sections:
            if s.get("reserved"):
                continue
            fh.write(json.dumps({k: s[k] for k in ("section_id", "part", "subpart", "heading", "url", "text")},
                                ensure_ascii=False) + "\n")
    if clauses_path is not None and clauses_path.exists():
        shutil.copyfile(clauses_path, out_dir / "clauses.json")

    words = [c.n_words for c in chunks]
    meta = {
        "strategy": strategy,
        "issue_date": issue_date,
        "n_chunks": len(chunks),
        "n_sections": sum(1 for s in sections if not s.get("reserved")),
        "words_per_chunk": {"mean": round(float(np.mean(words)), 1), "median": float(np.median(words)),
                            "max": int(np.max(words)), "min": int(np.min(words))},
        "embedders": ["bm25"] + (["titan"] if titan is not None else []),
        "titan_model_id": titan.model_id if titan is not None else None,
        "titan_dimensions": titan.dimensions if titan is not None else None,
        "vocab_size": len(bm25.vocab),
        "build_seconds": round(time.time() - t0, 1),
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    meta["bytes"] = {f: (out_dir / f).stat().st_size for f in INDEX_FILES if (out_dir / f).exists()}
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def _read_dir(path: Path, titan_client=None, region: str | None = None) -> Index:
    meta = json.loads((path / "meta.json").read_text(encoding="utf-8"))
    with (path / "chunks.jsonl").open(encoding="utf-8") as fh:
        chunks = [json.loads(line) for line in fh if line.strip()]
    with np.load(path / "index.npz", allow_pickle=False) as arrays:
        arrays = {k: arrays[k] for k in arrays.files}
    bm25 = BM25Embedder.from_arrays(arrays)
    titan = None
    if "titan__vectors" in arrays:
        titan = TitanEmbedder.from_arrays(arrays, model_id=meta.get("titan_model_id") or "amazon.titan-embed-text-v2:0",
                                          dimensions=int(meta.get("titan_dimensions") or 512),
                                          region=region, client=titan_client)
    sections: dict[str, dict] = {}
    sec_path = path / "sections.jsonl.gz"
    if sec_path.exists():
        with gzip.open(sec_path, "rt", encoding="utf-8") as fh:
            for line in fh:
                s = json.loads(line)
                sections[s["section_id"]] = s
    clauses = None
    if (path / "clauses.json").exists():
        clauses = json.loads((path / "clauses.json").read_text(encoding="utf-8"))
    return Index(strategy=meta["strategy"], meta=meta, chunks=chunks, bm25=bm25, titan=titan,
                 sections=sections, clauses=clauses, source=str(path))


def download_from_s3(bucket: str, prefix: str, dest: Path, s3_client=None) -> Path:
    """Copy one index directory from s3://bucket/prefix/ into dest (skips files already present)."""
    if s3_client is None:
        import boto3  # lazy import: not needed offline

        s3_client = boto3.client("s3")
    dest.mkdir(parents=True, exist_ok=True)
    prefix = prefix.strip("/")
    for name in INDEX_FILES:
        target = dest / name
        if target.exists():
            continue
        fd, tmp_name = tempfile.mkstemp(dir=dest, prefix=f".{name}.")
        os.close(fd)  # the SDK reopens the path itself; an open handle would lock it on Windows
        tmp = Path(tmp_name)
        try:
            s3_client.download_file(bucket, f"{prefix}/{name}", str(tmp))
            os.replace(tmp, target)
        except Exception:
            tmp.unlink(missing_ok=True)
            if name in ("meta.json", "chunks.jsonl", "index.npz"):
                raise
    return dest


_CACHE: dict[str, Index] = {}


def load_index(location: str | Path, s3_client=None, titan_client=None, region: str | None = None,
               cache: bool = True) -> Index:
    """Load an index from a local directory or an s3://bucket/prefix URI (cached per process)."""
    key = str(location)
    if cache and key in _CACHE:
        return _CACHE[key]
    if key.startswith("s3://"):
        bucket, _, prefix = key[5:].partition("/")
        local = Path(tempfile.gettempdir()) / "clausewise-index" / prefix.strip("/").replace("/", "_")
        download_from_s3(bucket, prefix, local, s3_client=s3_client)
        idx = _read_dir(local, titan_client=titan_client, region=region)
        idx.source = key
    else:
        idx = _read_dir(Path(location), titan_client=titan_client, region=region)
    if cache:
        _CACHE[key] = idx
    return idx


def clear_cache() -> None:
    _CACHE.clear()
