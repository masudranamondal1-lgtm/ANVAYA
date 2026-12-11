"""The drawn highlight never splits a Bengali letter cluster; stored offsets are untouched."""
import re
import unicodedata

from ui import bengali_text as bt


def _no_split(html_text):
    # nothing that belongs to the previous cluster may follow a closing </mark>
    for m in re.finditer(r"</mark>(.)", html_text):
        assert unicodedata.category(m.group(1)) not in ("Mn", "Mc"), html_text
    for m in re.finditer(r"<mark[^>]*>(.)", html_text):
        assert unicodedata.category(m.group(1)) not in ("Mn", "Mc"), html_text


def test_vowel_sign_is_pulled_into_the_highlight():
    text = "গরান গাছের ডাল"
    end = text.index("ের")                       # stored mention stops before the vowel sign
    assert bt.display_span(text, 0, end) == (0, end + 1)  # ে joins, র stays outside
    out = bt.highlight_html(text, [(0, end, "E1")])
    assert "<mark title='E1'>গরান গাছে</mark>র" in out
    _no_split(out)


def test_conjunct_is_not_cut():
    text = "সত্যবাবু এলেন"
    assert bt.display_span(text, 0, 2) == (0, 4)     # স ত | ্ য  ->  সত্য
    _no_split(bt.highlight_html(text, [(0, 2, "")]))


def test_start_inside_a_cluster_moves_back():
    text = "নদীর ধার"
    start = text.index("ী")
    s, e = bt.display_span(text, start, len("নদীর"))
    assert s == start - 1 and e == len("নদীর")


def test_whole_words_unchanged_and_suffix_kept_outside():
    text = "পুরোনো নীলকুঠির দেওয়াল"
    s = text.index("নীলকুঠি")
    e = s + len("নীলকুঠি")
    assert bt.display_span(text, s, e) == (s, e)
    assert "<mark>নীলকুঠি</mark>র" in bt.snippet_html(text, s, e, width=200)


def test_snippet_window_edges_do_not_split():
    text = "ক" * 5 + "ি" + "নদী" + "ে" + "খ" * 5
    s = text.index("নদী")
    out = bt.snippet_html(text, s, s + 3, width=1)
    _no_split(out)
    plain = re.sub(r"<[^>]+>", "", out).strip("…")
    assert unicodedata.category(plain[0]) not in ("Mn", "Mc")


def test_overlapping_spans_skip_and_escape():
    text = "<b>রাম</b> ও শ্যাম"
    out = bt.highlight_html(text, [(3, 6, "a"), (4, 6, "b"), (len(text) - 4, len(text), "c")])
    assert out.count("<mark") == 2 and "&lt;b&gt;" in out


def test_invalid_spans_ignored():
    assert bt.highlight_html("আমি", [(-1, 2, ""), (2, 9, ""), (2, 2, "")]) == "আমি"
