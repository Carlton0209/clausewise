from pathlib import Path

from clausewise.clausecheck import check_document, check_text, load_clause_index, parse_date

ROOT = Path(__file__).resolve().parent.parent


def test_parse_date():
    assert parse_date("NOV 2021") == (2021, 11)
    assert parse_date("Sept 2016") == (2016, 9)
    assert parse_date("2021") is None


def test_statuses(mini_clause_path):
    idx = load_clause_index(mini_clause_path)
    text = "\n".join([
        "52.204-21 Basic Safeguarding of Covered Contractor Information Systems (JUN 2016)",
        "52.212-4 Contract Terms and Conditions (NOV 2023)",
        "52.222-50 Combating Trafficking in Persons",
        "52.204-99 Invented clause (DEC 2025)",
        "52.204-21 Basic Safeguarding (DEC 2099)",
        "52.203-1 Reserved number (JAN 2020)",
    ])
    f = check_text(text, idx)
    assert [x["status"] for x in f] == ["OUTDATED", "CURRENT", "NO_DATE", "UNKNOWN", "UNKNOWN", "UNKNOWN"]
    assert f[0]["cited_title"] == "Basic Safeguarding of Covered Contractor Information Systems"
    assert f[0]["reason"] == "cited JUN 2016 is older than current NOV 2021"
    assert f[5]["reason"] == "clause is [Reserved] in the eCFR"


def test_alternate_and_multiple_refs(mini_clause_path):
    idx = load_clause_index(mini_clause_path)
    f = check_text("52.219-9 Small Business Subcontracting Plan Alternate II (NOV 2016)", idx)
    assert f[0]["status"] == "NO_DATE"
    f = check_text("52.204-21 (NOV 2021); 52.212-4 (OCT 2018)", idx)
    assert [x["status"] for x in f] == ["CURRENT", "OUTDATED"]
    assert check_text("FAR 15.404-1, 4.1903, 152.204-21, 52.204-2101", idx) == []


def test_sample_solicitation_flags_planted_issues():
    idx = load_clause_index(ROOT / "data" / "processed" / "clauses.json")
    report = check_document((ROOT / "samples" / "sample_solicitation.txt").read_text(encoding="utf-8"), idx)
    s = report["summary"]
    assert (s["OUTDATED"], s["NO_DATE"], s["UNKNOWN"], s["total"]) == (3, 1, 1, 10)
    assert [f["clause"] for f in report["findings"] if f["status"] == "OUTDATED"] == ["52.204-7", "52.204-21", "52.232-33"]
    assert [f["clause"] for f in report["findings"] if f["status"] == "UNKNOWN"] == ["52.204-99"]
    assert [f["clause"] for f in report["findings"] if f["status"] == "NO_DATE"] == ["52.222-50"]
