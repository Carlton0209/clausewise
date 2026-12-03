"""Environment-driven settings.

Nothing here reads credential files. AWS-backed features are strictly opt-in:
the LLM path runs only when CLAUSEWISE_LLM_PROVIDER=bedrock, and Titan
embeddings only when CLAUSEWISE_ENABLE_TITAN=1. Everything else is offline.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(_env("CLAUSEWISE_DATA_DIR", str(PROJECT_ROOT / "data"))))
    index_dir: Path = field(default_factory=lambda: Path(_env("CLAUSEWISE_INDEX_DIR", str(PROJECT_ROOT / "index"))))
    strategy: str = field(default_factory=lambda: _env("CLAUSEWISE_STRATEGY", "structural"))

    # Generation (Claude in Amazon Bedrock via the bedrock-mantle Messages API)
    llm_provider: str = field(default_factory=lambda: _env("CLAUSEWISE_LLM_PROVIDER", "none").lower())
    aws_region: str = field(default_factory=lambda: _env("AWS_REGION", _env("AWS_DEFAULT_REGION", "us-east-1")))
    model_id: str = field(default_factory=lambda: _env("CLAUSEWISE_MODEL_ID", "anthropic.claude-opus-5-5"))
    fallback_model_id: str = field(default_factory=lambda: _env("CLAUSEWISE_FALLBACK_MODEL_ID", "anthropic.claude-opus-5"))
    effort: str = field(default_factory=lambda: _env("CLAUSEWISE_EFFORT", "medium"))
    max_tokens: int = field(default_factory=lambda: int(_env("CLAUSEWISE_MAX_TOKENS", "8000")))
    request_timeout_s: float = field(default_factory=lambda: float(_env("CLAUSEWISE_LLM_TIMEOUT_S", "25")))

    # Optional second-pass LLM judge (off by default)
    judge_enabled: bool = field(default_factory=lambda: _env_bool("CLAUSEWISE_JUDGE", False))
    judge_model_id: str = field(default_factory=lambda: _env("CLAUSEWISE_JUDGE_MODEL_ID", "anthropic.claude-sonnet-5-5"))
    judge_effort: str = field(default_factory=lambda: _env("CLAUSEWISE_JUDGE_EFFORT", "low"))

    # Retrieval
    titan_enabled: bool = field(default_factory=lambda: _env_bool("CLAUSEWISE_ENABLE_TITAN", False))
    titan_model_id: str = field(default_factory=lambda: _env("CLAUSEWISE_TITAN_MODEL_ID", "amazon.titan-embed-text-v2:0"))
    titan_dimensions: int = field(default_factory=lambda: int(_env("CLAUSEWISE_TITAN_DIMENSIONS", "512")))
    top_k: int = field(default_factory=lambda: int(_env("CLAUSEWISE_TOP_K", "8")))

    # Remote index location (Lambda). If INDEX_BUCKET is set the index is pulled from S3.
    index_bucket: str = field(default_factory=lambda: _env("INDEX_BUCKET", ""))
    index_prefix: str = field(default_factory=lambda: _env("INDEX_PREFIX", "index/structural"))

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def processed_dir(self) -> Path:
        return self.data_dir / "processed"

    @property
    def sections_path(self) -> Path:
        return self.processed_dir / "sections.jsonl"

    @property
    def clauses_path(self) -> Path:
        return self.processed_dir / "clauses.json"

    @property
    def llm_enabled(self) -> bool:
        return self.llm_provider == "bedrock"


def get_settings() -> Settings:
    return Settings()
