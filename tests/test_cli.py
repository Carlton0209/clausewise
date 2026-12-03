import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(*args, env_extra=None):
    import os

    env = dict(os.environ, PYTHONIOENCODING="utf-8", CLAUSEWISE_LLM_PROVIDER="none")
    env.update(env_extra or {})
    return subprocess.run([sys.executable, "-m", "clausewise", *args], cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", env=env)


def test_help_lists_subcommands():
    out = run("--help")
    assert out.returncode == 0
    for cmd in ("ingest", "build-index", "ask", "check-clauses"):
        assert cmd in out.stdout


def test_check_clauses_json():
    out = run("check-clauses", "samples/sample_solicitation.txt", "--json")
    assert out.returncode == 0, out.stderr
    report = json.loads(out.stdout)
    assert report["summary"]["OUTDATED"] == 3


def test_ask_offline_with_fixture_index(mini_index_dir):
    out = run("ask", "What is the micro-purchase threshold?", "--index", str(mini_index_dir), "--json")
    assert out.returncode == 0, out.stderr
    body = json.loads(out.stdout)
    assert body["mode"] == "extractive" and "2.101" in body["citations"]
