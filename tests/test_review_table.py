"""Review table (default view): many words at once, inline edits, one Apply."""
import json
from pathlib import Path

import pytest

from database import db, entity_ops as ops
from modules import parser

ROOT = Path(__file__).resolve().parent.parent
WRAPPER = '''
import sys, pathlib, streamlit as st
sys.path.insert(0, r"{root}")
from database import db
db.DB_PATH = pathlib.Path(r"{db}")
st.session_state["_settings_loaded"] = True
_pages = []
st.Page = lambda fn, title=None, **kw: _pages.append((title, fn))
class _Nav:
    def run(self):
        dict(_pages)["Candidate Review"]()
st.navigation = lambda *a, **k: _Nav()
exec(compile(open(r"{app}", encoding="utf-8").read(), "app.py", "exec"))
'''


@pytest.fixture()
def world(tmp_path):
    path = tmp_path / "textencode.db"
    db.init_db(path)
    src = "# নদী\n\nনীলকুঠির মাঠে রাম এল। নীলকুঠির সাহেব হাসল। শ্যাম দূরে।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="নদী", original_filename="n.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cats = {r["name"]: r["category_id"] for r in db.get_categories(c, prof)}
        para = next(p for p in db.get_passages(c, doc) if p["passage_type"] == "paragraph")
        text, rows = para["plain_text"], []
        for word, cat in (("নীলকুঠির", "Place"), ("রাম", "Person"), ("শ্যাম", "Person")):
            i = text.find(word)
            while i >= 0:
                rows.append({"doc_id": doc, "passage_id": para["passage_id"], "surface_form": word, "char_start": i, "char_end": i + len(word),
                             "suggested_category_id": cats[cat], "confidence_score": 0.9, "recognition_method": "named_place",
                             "contextual_evidence": "", "created_at": db.utc_now()})
                i = text.find(word, i + 1)
        db.bulk_save_candidates(c, rows)
        ram = ops.create_entity(c, prof, "রামচন্দ্র", cats["Person"], "রাম")      # existing entity with the alias রাম
    return path, doc, para, ram


def _app(path):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_string(WRAPPER.format(root=ROOT, db=path, app=ROOT / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception, at.exception
    return at


def test_table_is_the_default_and_lists_every_word(world):
    path, doc, *_ = world
    at = _app(path)
    editor = next(d for d in at.dataframe if "decision" in list(d.value.columns))
    words = list(editor.value["word"])
    assert sorted(words) == sorted(["নীলকুঠির", "রাম", "শ্যাম"])
    assert not at.get("selectbox") or all(not (s.key or "").startswith(f"grp_word_{doc}") for s in at.selectbox)


def test_apply_accepts_with_edited_text_links_existing_and_rejects(world):
    from ui import review_queue
    path, doc, para, ram = world
    import streamlit as st  # noqa: F401
    # drive the table through its own decision logic with a prepared edit
    src = f'''
import sys, pathlib, streamlit as st, pandas as pd
sys.path.insert(0, r"{ROOT}")
from database import db
db.DB_PATH = pathlib.Path(r"{path}")
from ui import review_queue
def _edited(frame, **kw):
    df = frame.copy()
    for i, w in enumerate(df["word"]):
        if w == "নীলকুঠির":
            df.loc[i, "decision"] = "Accept"; df.loc[i, "text"] = "নীলকুঠি"; df.loc[i, "name"] = "নীলকুঠি"
        elif w == "রাম":
            df.loc[i, "decision"] = "Accept"
        elif w == "শ্যাম":
            df.loc[i, "decision"] = "Reject"
    return df
_original = st.data_editor
st.data_editor = _edited
try:
    with db.get_connection() as conn:
        prof = db.get_profiles(conn)[0]["profile_id"]
        cats = db.get_categories(conn, prof)
    review_queue.render_table("{doc}", prof, cats, 0.0)
finally:
    st.data_editor = _original          # never leak the stand-in into other tests
'''
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_string(src, default_timeout=60)
    at.run()
    assert not at.exception, at.exception
    at.button(key=f"tbl_go_{doc}").click()
    at.run()
    with db.get_connection(path) as c:
        m = c.execute("SELECT m.surface_form, e.canonical_name FROM mentions m JOIN entities e ON e.entity_id = m.entity_id ORDER BY m.char_start").fetchall()
        status = dict(c.execute("SELECT surface_form, GROUP_CONCAT(DISTINCT review_status) FROM entity_candidates GROUP BY 1").fetchall())
        n_ent = c.execute("SELECT COUNT(*) FROM entities").fetchone()[0]
    assert [tuple(r) for r in m] == [("নীলকুঠি", "নীলকুঠি"), ("রাম", "রামচন্দ্র"), ("নীলকুঠি", "নীলকুঠি")]
    assert status == {"নীলকুঠির": "accepted", "রাম": "accepted", "শ্যাম": "rejected"}
    assert n_ent == 2                    # রাম linked to the existing রামচন্দ্র; only নীলকুঠি created


def test_text_that_is_not_part_of_the_word_is_refused(world):
    path, doc, *_ = world
    src = f'''
import sys, pathlib, streamlit as st
sys.path.insert(0, r"{ROOT}")
from database import db
db.DB_PATH = pathlib.Path(r"{path}")
from ui import review_queue
def _edited(frame, **kw):
    df = frame.copy()
    df.loc[df["word"] == "শ্যাম", "decision"] = "Accept"
    df.loc[df["word"] == "শ্যাম", "text"] = "রহিম"
    return df
_original = st.data_editor
st.data_editor = _edited
try:
    with db.get_connection() as conn:
        prof = db.get_profiles(conn)[0]["profile_id"]
        cats = db.get_categories(conn, prof)
    review_queue.render_table("{doc}", prof, cats, 0.0)
finally:
    st.data_editor = _original          # never leak the stand-in into other tests
'''
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_string(src, default_timeout=60)
    at.run()
    at.button(key=f"tbl_go_{doc}").click()
    at.run()
    with db.get_connection(path) as c:
        assert c.execute("SELECT COUNT(*) FROM mentions").fetchone()[0] == 0
        assert c.execute("SELECT review_status FROM entity_candidates WHERE surface_form='শ্যাম'").fetchone()[0] == "pending"
    assert "রহিম" in at.session_state["ai_review_flash_error"]


def test_word_by_word_moves_on_after_a_decision(world):
    path, doc, *_ = world
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_string(WRAPPER.format(root=ROOT, db=path, app=ROOT / "app.py"), default_timeout=90)
    at.session_state["ai_review_view"] = "Review by word (recommended)"
    at.run()
    first = at.selectbox(key=f"grp_word_{doc}").value
    next(r for r in at.radio if r.key.startswith(f"grp_dec_{doc}_{first}")).set_value("Reject (not an entity)")
    at.run()
    at.button(key=f"grp_apply_{doc}_{first}").click()
    at.run()
    assert not at.exception, at.exception
    assert at.selectbox(key=f"grp_word_{doc}").value != first
    assert not [b for b in at.button if (b.key or "").startswith(("grp_prev", "grp_next", "grp_skip"))]
