"""Reader: selection checks, page building and saving an annotation from a selection."""
from pathlib import Path

import pytest

from database import db
from modules import parser
from ui import reader_view

ROOT = Path(__file__).resolve().parent.parent


def test_selection_is_checked_against_the_passage():
    text = "পুরোনো নীলকুঠির দেওয়াল, নীলকুঠির মাঠ"
    s = text.index("নীলকুঠি")
    assert reader_view.validate_selection(text, {"start": s, "end": s + 7, "text": "নীলকুঠি"}) == (s, s + 7, "নীলকুঠি")
    # wrong offsets but the text occurs once: corrected
    assert reader_view.validate_selection(text, {"start": 0, "end": 3, "text": "দেওয়াল"})[0] == text.index("দেওয়াল")
    # wrong offsets and the text occurs twice: refused rather than guessed
    with pytest.raises(ValueError):
        reader_view.validate_selection(text, {"start": 0, "end": 3, "text": "নীলকুঠির"})
    with pytest.raises(ValueError):
        reader_view.validate_selection(text, {"start": 0, "end": 3, "text": "নেই"})


def test_page_html_numbers_paragraphs_and_keeps_text_exact():
    passages = [{"passage_id": "D-P1", "passage_type": "heading", "plain_text": "ইছামতী"},
                {"passage_id": "D-P2", "passage_type": "paragraph", "plain_text": "গরান গাছের ডাল <ভাঙা>"}]
    end = passages[1]["plain_text"].index("ের")
    spans = {"D-P2": [{"start": 0, "end": end, "card": "গাছ\nউদ্ভিদ\n3", "colour": "#8B6945"}]}
    out = reader_view.page_html(passages, spans, {"D-P2": "১"})
    assert "<h2 class='anv-h' data-pid='D-P1'" in out
    assert "<div class='anv-num' title='D-P2'>১</div>" in out
    assert "data-pid='D-P2'>" in out and "&lt;ভাঙা&gt;" in out
    assert ">গরান গাছে</mark>র" in out                         # no split vowel sign
    import re
    visible = re.sub(r"<[^>]+>", "", out.split("data-pid='D-P2'>")[1].split("</p>")[0])
    import html
    assert html.unescape(visible) == passages[1]["plain_text"]   # offsets in the browser match the stored text


WRAPPER = '''
import sys, pathlib, streamlit as st
sys.path.insert(0, r"{root}")
from database import db
db.DB_PATH = pathlib.Path(r"{db}")
st.session_state["_settings_loaded"] = True
from ui import reader_page
reader_page._annotate_dialog_body("{doc}", {sel})
'''


def _world(tmp_path):
    path = tmp_path / "textencode.db"
    db.init_db(path)
    src = "# নদী\n\nপুরোনো নীলকুঠির দেওয়াল নদীর ধারে।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="নদী", original_filename="n.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        para = next(p for p in db.get_passages(c, doc) if p["passage_type"] == "paragraph")
    return path, doc, para


def test_annotating_a_selection_creates_entity_and_mention(tmp_path):
    from streamlit.testing.v1 import AppTest
    path, doc, para = _world(tmp_path)
    text = para["plain_text"]
    s = text.index("নীলকুঠি")
    sel = {"pid": para["passage_id"], "start": s, "end": s + 7, "text": "নীলকুঠি"}
    at = AppTest.from_string(WRAPPER.format(root=ROOT, db=path, doc=doc, sel=repr(sel)), default_timeout=60)
    at.run()
    assert not at.exception, at.exception
    assert at.radio(key="reader_ann_mode").value == "new"          # nothing to match yet
    at.button(key="reader_ann_save").click()
    at.run()
    with db.get_connection(path) as c:
        m = c.execute("SELECT m.surface_form, m.char_start, m.char_end, e.canonical_name FROM mentions m "
                      "JOIN entities e ON e.entity_id=m.entity_id").fetchall()
    assert [tuple(r) for r in m] == [("নীলকুঠি", s, s + 7, "নীলকুঠি")]


def test_selection_with_case_ending_marks_the_stem_by_default(tmp_path):
    from streamlit.testing.v1 import AppTest
    path, doc, para = _world(tmp_path)
    text = para["plain_text"]
    s = text.index("নীলকুঠির")
    sel = {"pid": para["passage_id"], "start": s, "end": s + 8, "text": "নীলকুঠির"}
    at = AppTest.from_string(WRAPPER.format(root=ROOT, db=path, doc=doc, sel=repr(sel)), default_timeout=60)
    at.run()
    assert at.radio(key="reader_ann_part").value == "নীলকুঠি"
    at.button(key="reader_ann_save").click()
    at.run()
    with db.get_connection(path) as c:
        row = c.execute("SELECT surface_form, char_start, char_end FROM mentions").fetchone()
        name = c.execute("SELECT canonical_name FROM entities").fetchone()[0]
    assert tuple(row) == ("নীলকুঠি", s, s + 7) and name == "নীলকুঠি"


def test_a_selection_that_does_not_match_saves_nothing(tmp_path):
    from streamlit.testing.v1 import AppTest
    path, doc, para = _world(tmp_path)
    sel = {"pid": para["passage_id"], "start": 0, "end": 4, "text": "অন্য"}
    at = AppTest.from_string(WRAPPER.format(root=ROOT, db=path, doc=doc, sel=repr(sel)), default_timeout=60)
    at.run()
    assert at.error and not at.button
    with db.get_connection(path) as c:
        assert c.execute("SELECT COUNT(*) FROM mentions").fetchone()[0] == 0


def test_bottom_page_controls_move_the_page(tmp_path):
    """Previous / page / Next under the text change the same page as the box at the top."""
    from streamlit.testing.v1 import AppTest
    from database import db
    from modules import parser
    path = tmp_path / "textencode.db"
    db.init_db(path)
    src = "# শিরোনাম\n\n" + "\n\n".join(f"অনুচ্ছেদ {i}।" for i in range(1, 61)) + "\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="দীর্ঘ", original_filename="l.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
    script = f'''
import sys, pathlib, streamlit as st
sys.path.insert(0, r"{ROOT}")
from database import db
db.DB_PATH = pathlib.Path(r"{path}")
st.session_state["_settings_loaded"] = True
_pages = []
st.Page = lambda fn, title=None, **kw: _pages.append((title, fn))
class _Nav:
    def run(self):
        dict(_pages)["Reader"]()
st.navigation = lambda *a, **k: _Nav()
exec(compile(open(r"{ROOT / 'app.py'}", encoding="utf-8").read(), "app.py", "exec"))
'''
    at = AppTest.from_string(script, default_timeout=90)
    at.run()
    assert not at.exception
    top, bottom = f"reader_page_{doc}", f"reader_page_bottom_{doc}"
    assert at.session_state[top] == 1 and at.number_input(key=bottom).value == 1
    assert at.button(key=f"reader_prev_{doc}").disabled
    at.button(key=f"reader_next_{doc}").click().run()
    assert at.session_state[top] == 2 and at.number_input(key=bottom).value == 2
    at.number_input(key=bottom).set_value(3).run()
    assert at.session_state[top] == 3 and at.number_input(key=top).value == 3
    assert at.button(key=f"reader_next_{doc}").disabled                 # 61 passages, 25 per page: 3 pages
    at.button(key=f"reader_prev_{doc}").click().run()
    assert at.session_state[top] == 2
