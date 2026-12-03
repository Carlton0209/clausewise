from clausewise.ingest.labels import LabelTracker, definition_term, path_to_label


def labels(*paras):
    t = LabelTracker()
    out = []
    for p in paras:
        term = definition_term(p)
        if term:
            t.start_definition(term)
        t.push_labels(p)
        out.append(path_to_label(t.path))
    return out


def test_standard_hierarchy():
    assert labels("(a) General.", "(1) One.", "(i) Roman.", "(A) Upper.", "(ii) Next roman.", "(2) Two.", "(b) Next.") == [
        "(a)", "(a)(1)", "(a)(1)(i)", "(a)(1)(i)(A)", "(a)(1)(ii)", "(a)(2)", "(b)"]


def test_inline_first_child_after_heading():
    # "(b) Price analysis. (1) ..." - the (1) is inline, so the following (i) is roman under (b)(1)
    assert labels("(b) Price analysis. (1) Price analysis is ...", "(i) Comparison of proposed prices.",
                  "(2) The Government may use ...") == ["(b)(1)", "(b)(1)(i)", "(b)(2)"]


def test_ambiguous_i_is_letter_after_h_at_top_level():
    assert labels("(h) Eighth.", "(i) Ninth letter.", "(j) Tenth.") == ["(h)", "(i)", "(j)"]


def test_ambiguous_v_and_x_follow_roman_sequence():
    assert labels("(a) A.", "(1) One.", "(i) i.", "(ii) ii.", "(iii) iii.", "(iv) iv.", "(v) v.") [-1] == "(a)(1)(v)"
    seq = ["(c) C.", "(1) One."] + [f"({r}) r." for r in ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x"]]
    assert labels(*seq)[-1] == "(c)(1)(x)"


def test_combined_leading_labels():
    assert labels("(a)(1) Combined.", "(2) Next.") == ["(a)(1)", "(a)(2)"]


def test_definitions_do_not_inherit_previous_sub_items():
    out = labels("Micro-purchase means an acquisition ...",
                 "Micro-purchase threshold means $15,000, except it means—",
                 "(1) For acquisitions of construction ..., $2,000;",
                 "(2) For acquisitions of services ..., $2,500;",
                 "Simplified acquisition threshold means $350,000, except for—",
                 "(1) Acquisitions of supplies ...")
    assert out == ["", "", "(1)", "(2)", "", "(1)"]


def test_definitions_inside_a_lettered_paragraph():
    out = labels("(a) Definitions. As used in this clause—", "Covered contractor information system means ...",
                 "Federal contract information means ...", "(b) Safeguarding requirements.")
    assert out == ["(a)", "(a)", "(a)", "(b)"]


def test_definition_term_detection():
    assert definition_term("Micro-purchase threshold means $15,000") == "Micro-purchase threshold"
    assert definition_term("Activity Address Code (AAC) means a code") == "Activity Address Code (AAC)"
    assert definition_term("The contracting officer means well") is None
    assert definition_term("(a) Offer means a response") is None
