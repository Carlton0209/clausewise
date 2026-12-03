"""Lambda handler tests: offline, against the fixture index (local disk or a fake S3)."""

import base64
import importlib.util
import json
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def handler(monkeypatch, mini_index_dir):
    monkeypatch.setenv("CLAUSEWISE_INDEX_DIR", str(mini_index_dir.parent))
    monkeypatch.setenv("CLAUSEWISE_STRATEGY", "structural")
    from clausewise import index as index_mod

    index_mod.clear_cache()
    spec = importlib.util.spec_from_file_location("clausewise_lambda_handler", ROOT / "lambda" / "handler.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def event(route, body=None, b64=False):
    raw = json.dumps(body) if body is not None else None
    if b64 and raw is not None:
        raw = base64.b64encode(raw.encode()).decode()
    method, path = route.split(" ", 1)
    return {"version": "2.0", "routeKey": route, "rawPath": path, "body": raw, "isBase64Encoded": b64,
            "requestContext": {"http": {"method": method, "path": path}}}


CTX = SimpleNamespace(aws_request_id="req-123")


def test_ask_offline(handler):
    resp = handler.lambda_handler(event("POST /ask", {"question": "What is the micro-purchase threshold?"}), CTX)
    assert resp["statusCode"] == 200
    body = json.loads(resp["body"])
    assert body["citations"][0] == "2.101" and body["needs_human_review"] is True
    assert resp["headers"]["cache-control"] == "no-store"


def test_check_clauses(handler):
    text = "52.204-21 Basic Safeguarding (JUN 2016)\n52.212-4 Terms (NOV 2023)"
    resp = handler.lambda_handler(event("POST /check-clauses", {"text": text, "source": "draft.txt"}, b64=True), CTX)
    body = json.loads(resp["body"])
    assert resp["statusCode"] == 200 and body["summary"]["OUTDATED"] == 1 and body["summary"]["CURRENT"] == 1


def test_health(handler):
    body = json.loads(handler.lambda_handler(event("GET /health"), CTX)["body"])
    assert body["status"] == "ok" and body["ecfr_issue_date"] == "2026-11-19" and body["llm_enabled"] is False


@pytest.mark.parametrize("route,body,msg", [
    ("POST /ask", {"question": ""}, "non-empty"),
    ("POST /ask", {"question": "ok?", "k": 99}, "between 1 and 20"),
    ("POST /ask", {"question": "x" * 2001}, "longer than"),
    ("POST /check-clauses", {"text": 5}, "non-empty string"),
])
def test_bad_requests(handler, route, body, msg):
    resp = handler.lambda_handler(event(route, body), CTX)
    assert resp["statusCode"] == 400 and msg in json.loads(resp["body"])["error"]


def test_invalid_json_and_oversize(handler):
    ev = event("POST /ask", {"question": "q"})
    ev["body"] = "{not json"
    assert handler.lambda_handler(ev, CTX)["statusCode"] == 400
    big = event("POST /check-clauses", {"text": "a" * (300 * 1024)})
    assert handler.lambda_handler(big, CTX)["statusCode"] == 400


def test_unknown_route(handler):
    assert handler.lambda_handler(event("DELETE /ask"), CTX)["statusCode"] == 404


def test_logs_never_contain_request_text(handler, caplog):
    secret = "Contract W91-SECRET-NUMBER question about micro-purchase threshold"
    with caplog.at_level(logging.INFO, logger="clausewise.lambda"):
        handler.lambda_handler(event("POST /ask", {"question": secret}), CTX)
        handler.lambda_handler(event("POST /check-clauses", {"text": secret + " 52.204-21 (NOV 2021)"}), CTX)
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "SECRET" not in logged and "req-123" in logged


def test_internal_errors_are_opaque(handler, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("stack details")

    monkeypatch.setattr(handler, "_app", boom)
    resp = handler.lambda_handler(event("POST /ask", {"question": "q?"}), CTX)
    assert resp["statusCode"] == 500 and "stack details" not in resp["body"]


def test_index_from_s3(handler, monkeypatch, mini_index_dir, tmp_path):
    """INDEX_BUCKET set -> the handler loads the bundle through S3 (faked here)."""
    from clausewise import index as index_mod

    calls = []

    class FakeS3:
        def download_file(self, bucket, key, dest):
            calls.append((bucket, key))
            Path(dest).write_bytes((mini_index_dir / key.rsplit("/", 1)[1]).read_bytes())

    monkeypatch.setenv("INDEX_BUCKET", "clausewise-index-bucket")
    monkeypatch.setenv("INDEX_PREFIX", "index/structural")
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
    real_load = index_mod.load_index
    monkeypatch.setattr(handler, "load_index", lambda loc, region=None: real_load(loc, s3_client=FakeS3(), cache=False))
    handler._APP = None
    resp = handler.lambda_handler(event("POST /ask", {"question": "What is the micro-purchase threshold?"}), CTX)
    assert resp["statusCode"] == 200
    assert ("clausewise-index-bucket", "index/structural/index.npz") in calls
