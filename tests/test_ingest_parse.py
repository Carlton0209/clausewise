"""Parser tests on a hand-written XML snippet shaped like the eCFR versioner output."""

from clausewise.ingest.ecfr import chapter_parts, extract_clauses, parse_part_xml

XML = """<?xml version="1.0"?>
<DIV5 N="52" TYPE="PART">
<HEAD>PART 52&#x2014;SOLICITATION PROVISIONS AND CONTRACT CLAUSES</HEAD>
<DIV6 N="52.2" TYPE="SUBPART">
<HEAD>Subpart 52.2&#x2014;Text of Provisions and Clauses</HEAD>
<DIV8 N="52.204-21" TYPE="SECTION">
<HEAD>52.204-21 Basic Safeguarding of Covered Contractor Information Systems.</HEAD>
<P>As prescribed in 4.1903, insert the following clause:</P>
<EXTRACT>
<HD1>Basic Safeguarding of Covered Contractor Information Systems (NOV 2021)</HD1>
<P>(a) <I>Definitions.</I> As used in this clause&#x2014;</P>
<P><I>Information</I> means any communication or representation of knowledge.</P>
<P>(b) <I>Safeguarding requirements and procedures.</I> (1) The Contractor shall apply the following:</P>
<P>(i) Limit information system access to authorized users.</P>
<P>(ii) Limit access to permitted transactions.</P>
<P>(c) <I>Subcontracts.</I> Flow down this clause.</P>
<HD3>(End of clause)</HD3>
</EXTRACT>
<P>Alternate I (DEC 2022). As prescribed in 4.1903, substitute the following paragraph (c):</P>
<EXTRACT>
<P>(c) Alternate subcontract text.</P>
</EXTRACT>
<CITA TYPE="N">[81 FR 30446, May 16, 2016]</CITA>
</DIV8>
<DIV8 N="52.204-3" TYPE="SECTION">
<HEAD>52.204-3 [Reserved]</HEAD>
</DIV8>
<DIV8 N="52.212-1" TYPE="SECTION">
<HEAD>52.212-1 Instructions to Offerors&#x2014;Commercial Products and Commercial Services.</HEAD>
<P>As prescribed in 12.301(b)(1), insert the following provision:</P>
<EXTRACT>
<HD1>Instructions to Offerors&#x2014;Commercial Products and Commercial Services (Sept 2023)</HD1>
<P>(a) <I>North American Industry Classification System (NAICS) code.</I> See the solicitation.</P>
<DIV><TABLE><THEAD><TR><TH>Item</TH><TH>Amount</TH></TR></THEAD><TBODY><TR><TD>A</TD><TD>$10</TD></TR></TBODY></TABLE></DIV>
</EXTRACT>
</DIV8>
</DIV6>
</DIV5>
"""


def test_parse_sections_and_labels():
    sections = parse_part_xml(XML.encode("utf-8"), "2026-11-19")
    assert [s["section_id"] for s in sections] == ["52.204-21", "52.204-3", "52.212-1"]
    s = sections[0]
    assert s["heading"] == "Basic Safeguarding of Covered Contractor Information Systems"
    assert s["part"] == "52" and s["subpart"] == "52.2"
    assert s["url"] == "https://www.ecfr.gov/on/2026-11-19/title-48/section-52.204-21"
    assert "81 FR 30446" not in s["text"]  # CITA history is not part of the text
    by_text = {p["text"][:12]: p for p in s["paragraphs"]}
    assert by_text["(b) Safeguar"]["label"] == "(b)(1)"
    assert by_text["(i) Limit in"]["label"] == "(b)(1)(i)"
    assert by_text["Information "]["label"] == "(a)" and by_text["Information "]["term"] == "Information"
    alt_c = [p for p in s["paragraphs"] if p["text"].startswith("(c) Alternate")][0]
    base_c = [p for p in s["paragraphs"] if p["text"].startswith("(c) Subcontracts")][0]
    assert alt_c["seg"] != base_c["seg"] and alt_c["seg_name"] == "Alternate I"
    assert sections[1]["reserved"] is True
    table = [p for p in sections[2]["paragraphs"] if p["kind"] == "table"][0]
    assert table["text"] == "Item | Amount\nA | $10"


def test_extract_clauses():
    clauses = {c["number"]: c for c in extract_clauses(parse_part_xml(XML.encode("utf-8"), "2026-11-19"))}
    c = clauses["52.204-21"]
    assert c["date"] == "NOV 2021"
    assert c["kind"] == "clause"
    assert c["prescribed_in"] == "4.1903"
    assert c["alternates"] == [{"name": "Alternate I", "date": "DEC 2022"}]
    assert clauses["52.212-1"]["date"] == "SEP 2023"  # "Sept" normalised
    assert clauses["52.212-1"]["kind"] == "provision"
    assert clauses["52.204-3"]["reserved"] is True and clauses["52.204-3"]["date"] is None


def test_chapter_parts_skips_reserved_and_other_chapters():
    structure = {"type": "title", "children": [
        {"type": "chapter", "identifier": "1", "children": [
            {"type": "subchapter", "children": [
                {"type": "part", "identifier": "1", "reserved": False},
                {"type": "part", "identifier": "20-21", "reserved": True},
                {"type": "part", "identifier": "52", "reserved": False}]}]},
        {"type": "chapter", "identifier": "2", "children": [{"type": "part", "identifier": "201", "reserved": False}]}]}
    assert chapter_parts(structure) == ["1", "52"]
