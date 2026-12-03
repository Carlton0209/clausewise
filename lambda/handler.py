"""AWS Lambda entry point behind an API Gateway HTTP API (payload format 2.0).

Routes
  POST /ask             {"question": str, "k"?: int}           -> grounded answer JSON
  POST /check-clauses   {"text": str, "source"?: str}          -> clause-date findings JSON
  GET  /health                                                  -> index metadata

The index (BM25 arrays, chunks, section texts, clause index) is pulled from
s3://$INDEX_BUCKET/$INDEX_PREFIX into /tmp on the first (cold) invocation and
kept in memory for warm invocations. Logs carry route, status, latency and
outcome counters only - never request bodies, questions or document text.
"""

from __future__ import annotations

import base64
import json
import logging
import time
import uuid

from clausewise.answer import Clausewise
from clausewise.clausecheck import check_document, clause_index_from_doc
from clausewise.config import get_settings
from clausewise.index import load_index

logger = logging.getLogger("clausewise.lambda")
logger.setLevel(logging.INFO)

MAX_BODY_BYTES = 256 * 1024          # check-clauses documents are plain text; 256 KiB is ~60 pages
MAX_K = 20
HEADERS = {
    "content-type": "application/json",
    "cache-control": "no-store",
    "x-content-type-options": "nosniff",
}

_APP: Clausewise | None = None
_CLAUSES: dict | None = None


class BadRequest(Exception):
    pass


def _app() -> Clausewise:
    global _APP
    if _APP is None:
        s = get_settings()
        location = f"s3://{s.index_bucket}/{s.index_prefix}" if s.index_bucket else str(s.index_dir / s.strategy)
        t0 = time.perf_counter()
        index = load_index(location, region=s.aws_region)
        logger.info(json.dumps({"event": "index_loaded", "strategy": index.strategy, "chunks": len(index.chunks),
                                "ms": round((time.perf_counter() - t0) * 1000)}))
        _APP = Clausewise(index, s)
    return _APP


def _clauses() -> dict:
    global _CLAUSES
    if _CLAUSES is None:
        doc = _app().index.clauses
        if not doc:
            raise RuntimeError("clause index missing from the index bundle")
        _CLAUSES = clause_index_from_doc(doc)
    return _CLAUSES


def _response(status: int, body: dict) -> dict:
    return {"statusCode": status, "headers": HEADERS, "body": json.dumps(body, ensure_ascii=False)}


def _json_body(event: dict) -> dict:
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        try:
            raw = base64.b64decode(raw).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            raise BadRequest("body is not valid base64 UTF-8") from None
    if len(raw.encode("utf-8")) > MAX_BODY_BYTES:
        raise BadRequest(f"body larger than {MAX_BODY_BYTES} bytes")
    try:
        data = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        raise BadRequest("body is not valid JSON") from None
    if not isinstance(data, dict):
        raise BadRequest("body must be a JSON object")
    return data


def _route(event: dict) -> str:
    if event.get("routeKey") and event["routeKey"] != "$default":
        return event["routeKey"]
    http = (event.get("requestContext") or {}).get("http") or {}
    return f"{http.get('method', '').upper()} {event.get('rawPath', '')}"


def _ask(event: dict) -> tuple[int, dict, dict]:
    body = _json_body(event)
    question = body.get("question")
    if not isinstance(question, str) or not question.strip():
        raise BadRequest("'question' must be a non-empty string")
    k = body.get("k")
    if k is not None and (not isinstance(k, int) or isinstance(k, bool) or not 1 <= k <= MAX_K):
        raise BadRequest(f"'k' must be an integer between 1 and {MAX_K}")
    try:
        result = _app().ask(question, k=k)
    except ValueError as exc:  # input validation inside the pipeline (length, empty)
        raise BadRequest(str(exc)) from None
    log = {"mode": result["mode"], "confidence": result["confidence"],
           "needs_human_review": result["needs_human_review"], "citations": len(result["citations"]),
           "failed_checks": [c["name"] for c in result["checks"] if not c["passed"]]}
    return 200, result, log


def _check(event: dict) -> tuple[int, dict, dict]:
    body = _json_body(event)
    text = body.get("text")
    if not isinstance(text, str) or not text.strip():
        raise BadRequest("'text' must be a non-empty string")
    source = body.get("source") if isinstance(body.get("source"), str) else "request"
    report = check_document(text, _clauses(), source=source[:200])
    return 200, report, {"summary": report["summary"]}


def _health(_event: dict) -> tuple[int, dict, dict]:
    idx = _app().index
    s = get_settings()
    return 200, {"status": "ok", "strategy": idx.strategy, "chunks": len(idx.chunks),
                 "ecfr_issue_date": idx.meta.get("issue_date"), "embedders": idx.embedders,
                 "llm_enabled": s.llm_enabled}, {}


ROUTES = {"POST /ask": _ask, "POST /check-clauses": _check, "GET /health": _health}


def lambda_handler(event: dict, context) -> dict:
    t0 = time.perf_counter()
    request_id = getattr(context, "aws_request_id", None) or str(uuid.uuid4())
    route = _route(event)
    fn = ROUTES.get(route)
    extra: dict = {}
    if fn is None:
        status, body = 404, {"error": f"no route {route}"}
    else:
        try:
            status, body, extra = fn(event)
        except BadRequest as exc:
            status, body = 400, {"error": str(exc)}
        except Exception as exc:  # do not leak internals; log the type only
            logger.error(json.dumps({"event": "unhandled", "route": route, "error_type": type(exc).__name__,
                                     "request_id": request_id}))
            status, body = 500, {"error": "internal error", "request_id": request_id}
    logger.info(json.dumps({"event": "request", "route": route, "status": status, "request_id": request_id,
                            "ms": round((time.perf_counter() - t0) * 1000, 1), **extra}))
    return _response(status, body)
