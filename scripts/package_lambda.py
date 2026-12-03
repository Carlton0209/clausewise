"""Stage the Lambda deployment package into build/lambda/ for `sam build`.

    python scripts/package_lambda.py
    sam build -t infra/template.yaml --use-container     # resolves numpy etc. for linux/arm64

The package contains only the runtime modules (no ingester, no data, no tests);
the index is loaded from S3 at cold start, so code and data deploy independently.
"""

from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "build" / "lambda"
RUNTIME_REQUIREMENTS = """\
# Lambda runtime dependencies (boto3 is also present in the python3.13 runtime)
numpy>=2.0
anthropic[bedrock]>=2.16
"""


def main() -> int:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    shutil.copytree(ROOT / "clausewise", OUT / "clausewise",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "ingest"))
    shutil.copy2(ROOT / "lambda" / "handler.py", OUT / "handler.py")
    (OUT / "requirements.txt").write_text(RUNTIME_REQUIREMENTS, encoding="utf-8")
    files = sorted(p.relative_to(OUT).as_posix() for p in OUT.rglob("*") if p.is_file())
    size = sum((OUT / f).stat().st_size for f in files)
    print(f"staged {len(files)} files ({size / 1024:.0f} KiB of source) in {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
