"""Static checks of the SAM template and the Power Platform connector (no AWS, no Power Platform)."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "infra" / "template.yaml"
SWAGGER = ROOT / "power-platform" / "clausewise.swagger.json"


def test_swagger_is_valid_openapi_2():
    spec = json.loads(SWAGGER.read_text(encoding="utf-8"))
    assert spec["swagger"] == "2.0"
    assert set(spec["paths"]) == {"/ask", "/check-clauses"}
    assert spec["paths"]["/ask"]["post"]["operationId"] == "AskFar"
    assert spec["paths"]["/check-clauses"]["post"]["operationId"] == "CheckClauseDates"
    validator = pytest.importorskip("openapi_spec_validator")
    validator.validate(spec)


def test_swagger_matches_api_response_fields(mini_index):
    from clausewise.answer import Clausewise
    from clausewise.config import Settings

    spec = json.loads(SWAGGER.read_text(encoding="utf-8"))
    declared = set(spec["definitions"]["AskResponse"]["properties"])
    result = Clausewise(mini_index, Settings()).ask("What is the micro-purchase threshold?")
    assert set(result) == declared
    check_props = set(spec["definitions"]["CheckResponse"]["properties"])
    from clausewise.clausecheck import check_document, load_clause_index
    from tests.conftest import FIX

    report = check_document("52.204-21 (NOV 2021)", load_clause_index(FIX / "mini_clauses.json"))
    assert set(report) == check_props
    assert set(report["findings"][0]) == set(spec["definitions"]["Finding"]["properties"])


def _template():
    yaml = pytest.importorskip("yaml")

    class Loader(yaml.SafeLoader):
        pass

    def any_tag(loader, suffix, node):
        if isinstance(node, yaml.ScalarNode):
            return {suffix: loader.construct_scalar(node)}
        if isinstance(node, yaml.SequenceNode):
            return {suffix: loader.construct_sequence(node, deep=True)}
        return {suffix: loader.construct_mapping(node, deep=True)}

    Loader.add_multi_constructor("!", any_tag)
    return yaml.load(TEMPLATE.read_text(encoding="utf-8"), Loader=Loader)


def test_template_least_privilege():
    t = _template()
    fn = t["Resources"]["ClausewiseFunction"]["Properties"]
    assert fn["Runtime" if "Runtime" in fn else "Handler"]
    assert t["Globals"]["Function"]["Runtime"] == "python3.13"
    assert t["Globals"]["Function"]["Architectures"] == ["arm64"]
    statements = fn["Policies"][0]["Statement"]
    flat = []
    for s in statements:
        if "If" in s:  # conditional Titan statement
            flat.append(s["If"][1])
        else:
            flat.append(s)
    for s in flat:
        assert s["Action"] != "*" and not str(s["Action"]).endswith(":*")
        assert s["Effect"] == "Allow"
    by_sid = {s["Sid"]: s for s in flat}
    assert by_sid["ReadIndexBundle"]["Action"] == "s3:GetObject"
    assert by_sid["InvokeClaudeModels"]["Action"] == "bedrock-mantle:CreateInference"
    assert "bedrock-mantle:Model" in by_sid["InvokeClaudeModels"]["Condition"]["StringEquals"]
    assert by_sid["InvokeTitanEmbeddings"]["Action"] == "bedrock:InvokeModel"
    bucket = t["Resources"]["IndexBucket"]["Properties"]
    assert all(bucket["PublicAccessBlockConfiguration"].values())
    assert set(t["Resources"]["ClausewiseFunction"]["Properties"]["Events"]) == {"Ask", "CheckClauses", "Health"}


@pytest.mark.skipif(shutil.which("cfn-lint") is None and not (Path(sys.executable).parent / "cfn-lint.exe").exists()
                    and not (Path(sys.executable).parent / "cfn-lint").exists(), reason="cfn-lint not installed")
def test_cfn_lint_passes():
    exe = shutil.which("cfn-lint") or str(Path(sys.executable).parent / "cfn-lint")
    proc = subprocess.run([exe, str(TEMPLATE)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert proc.returncode == 0, proc.stdout + proc.stderr
