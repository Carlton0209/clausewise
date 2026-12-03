"""Upload one index bundle to S3 for the Lambda function (not run in this repository).

    python scripts/upload_index.py --bucket <IndexBucketName output> [--strategy structural] [--prefix index/structural]
    python scripts/upload_index.py --bucket my-bucket --dry-run

Credentials come from the standard AWS credential chain of whoever runs it.
Objects are written with SSE-S3 encryption; the bucket created by infra/template.yaml
also blocks public access and denies non-TLS requests.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from clausewise.index import INDEX_FILES  # noqa: E402

CONTENT_TYPES = {".json": "application/json", ".jsonl": "application/x-ndjson", ".npz": "application/octet-stream",
                 ".gz": "application/gzip"}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bucket", required=True)
    ap.add_argument("--strategy", default="structural", choices=["structural", "fixed"])
    ap.add_argument("--prefix", default=None, help="S3 key prefix (default index/<strategy>)")
    ap.add_argument("--index-root", default=str(ROOT / "index"))
    ap.add_argument("--dry-run", action="store_true", help="list what would be uploaded and exit")
    args = ap.parse_args(argv)

    src = Path(args.index_root) / args.strategy
    prefix = (args.prefix or f"index/{args.strategy}").strip("/")
    missing = [f for f in INDEX_FILES if not (src / f).exists()]
    if missing:
        print(f"missing in {src}: {missing}; run `python -m clausewise build-index` first", file=sys.stderr)
        return 2

    plan = [(src / f, f"{prefix}/{f}") for f in INDEX_FILES]
    for path, key in plan:
        print(f"{'would upload' if args.dry_run else 'uploading'} {path.name:<18} {path.stat().st_size:>10,} B -> "
              f"s3://{args.bucket}/{key}")
    if args.dry_run:
        return 0

    import boto3  # imported only for a real upload

    s3 = boto3.client("s3")
    for path, key in plan:
        s3.upload_file(str(path), args.bucket, key, ExtraArgs={
            "ServerSideEncryption": "AES256",
            "ContentType": CONTENT_TYPES.get(path.suffix, "application/octet-stream"),
        })
    print("done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
