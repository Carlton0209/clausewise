import re

from clausewise.chunking import fixed_chunks, structural_chunks, structural_chunks_for_section


def _section(sid, heading, paragraphs):
    return {"section_id": sid, "heading": heading, "reserved": False,
            "text": "\n".join(p["text"] for p in paragraphs), "paragraphs": paragraphs}


def _p(label, words, seg=0, term="", seg_name=""):
    d = {"label": label, "text": " ".join(words), "kind": "text", "seg": seg, "seg_name": seg_name}
    if term:
        d["term"] = term
    return d


def test_fixed_window_size_overlap_and_coverage():
    secs = [_section(f"1.{i}", f"Heading {i}", [_p("(a)", [f"w{i}_{j}" for j in range(400)])]) for i in range(3)]
    chunks = fixed_chunks(secs, max_words=350, overlap=0.15)
    assert all(c.n_words <= 350 for c in chunks)
    assert chunks[0].n_words == 350
    w0, w1 = chunks[0].text.split(), chunks[1].text.split()
    assert w0[-52:] == w1[:52]  # 15% of 350 = 52 words of overlap (stride 298)
    # every word of the stream appears in some chunk
    stream = set()
    for s in secs:
        stream.update(f"{s['section_id']} {s['heading']}\n{s['text']}".split())
    covered = set()
    for c in chunks:
        covered.update(c.text.split())
    assert covered == stream
    # windows cross section boundaries and record every section they touch, primary first
    multi = [c for c in chunks if len(c.section_ids) > 1]
    assert multi and all(len(set(c.section_ids)) == len(c.section_ids) for c in multi)
    assert all(not c.breadcrumb for c in chunks)


def test_structural_breadcrumb_and_paragraph_split():
    sec = _section("15.404-1", "Proposal analysis techniques", [
        _p("(a)", ["alpha"] * 300),
        _p("(b)(1)", ["beta"] * 200),
        _p("(b)(2)", ["gamma"] * 200),
        _p("(c)", ["delta"] * 20),
    ])
    chunks = structural_chunks_for_section(sec, max_words=350)
    crumbs = [c.breadcrumb for c in chunks]
    assert crumbs[0] == "FAR 15.404-1 Proposal analysis techniques > (a)"
    assert all(c.n_words <= 350 for c in chunks)
    assert all(c.text.startswith(c.breadcrumb + "\n") for c in chunks)
    # (b) is too long as a whole, so it splits at (b)(1) / (b)(2); the small (c) merges with (b)(2)
    assert crumbs[1] == "FAR 15.404-1 Proposal analysis techniques > (b)(1)"
    assert crumbs[2] == "FAR 15.404-1 Proposal analysis techniques > (b)-(c)"
    # nothing is lost or duplicated
    body = "\n".join(c.text.split("\n", 1)[1] for c in chunks)
    assert body.split() == sec["text"].split()


def test_structural_merges_small_paragraphs_up_to_limit():
    sec = _section("9.104-1", "General standards", [_p(f"({ch})", ["x"] * 40) for ch in "abcdefg"])
    chunks = structural_chunks_for_section(sec, max_words=350)
    assert len(chunks) == 1
    assert chunks[0].breadcrumb == "FAR 9.104-1 General standards > (a)-(g)"


def test_structural_never_merges_across_sections_or_alternates():
    a = _section("52.1", "Clause", [_p("", ["presc"] * 5), _p("(a)", ["base"] * 10, seg=1),
                                    _p("", ["Alternate", "I"], seg=2, seg_name="Alternate I"),
                                    _p("(a)", ["alt"] * 10, seg=2, seg_name="Alternate I")])
    b = _section("52.2", "Other", [_p("(a)", ["other"] * 10)])
    chunks = structural_chunks([a, b])
    assert all(len(c.section_ids) == 1 for c in chunks)
    assert any("> Alternate I" in c.breadcrumb for c in chunks)
    alt = [c for c in chunks if "Alternate I" in c.breadcrumb][0]
    assert "base" not in alt.text


def test_definitions_kept_whole_and_named_in_breadcrumb():
    paras = []
    for term in ["Alpha term", "Beta term", "Gamma term"]:
        paras.append(_p("", term.split() + ["means"] + ["d"] * 140, term=term))
        paras.append(_p("(1)", ["sub"] * 30, term=term))
    sec = _section("2.101", "Definitions", paras)
    chunks = structural_chunks_for_section(sec, max_words=350)
    assert [c.breadcrumb for c in chunks] == ["FAR 2.101 Definitions > Alpha term; Beta term",
                                              "FAR 2.101 Definitions > Gamma term"]
    # a definition and its sub-items are never split across chunks
    for c in chunks:
        n_defs = len(re.findall(r"term means", c.text))
        assert c.text.split().count("sub") == 30 * n_defs


def test_oversized_single_paragraph_falls_back_to_windows():
    sec = _section("31.205-6", "Compensation", [_p("(a)", [f"w{i}" for i in range(900)])])
    chunks = structural_chunks_for_section(sec, max_words=350)
    assert len(chunks) == 3 and all(c.n_words <= 350 for c in chunks)


def test_real_fixture_sections(mini_sections):
    chunks = structural_chunks(mini_sections)
    assert all(c.n_words <= 350 for c in chunks)
    crumbs = {c.breadcrumb for c in chunks}
    assert any(c.startswith("FAR 15.404-1 Proposal analysis techniques > (b)") for c in crumbs)
    assert any("Micro-purchase threshold" in c for c in crumbs)
