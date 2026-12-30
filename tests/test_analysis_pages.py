"""The new pages, used the way a researcher would: press, look, decide."""
from pathlib import Path

import pytest

from database import db
from modules import analysis as an, claims as cl, parser
from utils import search_form

ROOT = Path(__file__).resolve().parent.parent
WRAPPER = '''
import sys, pathlib, streamlit as st
sys.path.insert(0, r"{root}")
from database import db
db.DB_PATH = pathlib.Path(r"{db}")
_pages = []
st.Page = lambda fn, title=None, **kw: _pages.append((title, fn))
class _Nav:
    def run(self):
        dict(_pages)["{page}"]()
st.navigation = lambda *a, **k: _Nav()
exec(compile(open(r"{app}", encoding="utf-8").read(), "app.py", "exec"))
'''
TEXT = "# গল্প\n\nগ্রামটি ভাগ করা হয়। মাঝি ঘরে ফিরল।\n\nনদী ভাগ করা হয় না।\n"


@pytest.fixture()
def world(tmp_path, monkeypatch):
    path = tmp_path / "textencode.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    db.init_db(path)
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="গল্প", original_filename="g.md", source_text=TEXT, passages=parser.parse_markdown(TEXT), corpus_id=1)
    return path, doc


def _open(path, page):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_string(WRAPPER.format(root=ROOT, db=path, app=ROOT / "app.py", page=page), default_timeout=90)
    at.session_state["_settings_loaded"] = True
    return _ok(at.run())


def _ok(at):
    assert not at.exception, at.exception
    return at


def _press(at, key):
    return _ok(next(b for b in at.button if (b.key or "").startswith(key)).click().run())


def test_mark_a_sentence_and_use_it_for_a_claim(world):
    path, doc = world
    with db.get_connection(path) as c:
        claim = cl.save(c, statement="কর্তা আড়ালে")
    at = _open(path, "Analysis Workbench")
    _ok(at.selectbox(key="wb_m").select("verb").run())
    _ok(at.selectbox(key="wb_c_verb_sentence").select("voice").run())
    _ok(at.selectbox(key="wb_v_verb_voice").select("passive").run())
    _press(at, "wb_save")
    _press(at, "wb_ev")
    with db.get_connection(path) as c:
        (f,) = an.features(c)
        assert (f["value"], f["decision"], f["surface_form"]) == ("passive", "accepted", "গ্রামটি ভাগ করা হয়।")
        assert [e["unit_id"] for e in cl.evidence(c, claim)] == [f["unit_id"]]


def test_run_rules_decide_count_and_keep_the_pattern(world):
    path, doc = world
    at = _open(path, "Analysis Workbench")
    _ok(at.selectbox(key="wb_sm").select("verb").run())
    _press(at, "wb_run")
    _ok(at.selectbox(key="wb_pick_verb").select(("voice", "passive")).run())
    _press(at, "wb_ok_")
    with db.get_connection(path) as c:
        assert [f["decision"] for f in an.features(c, category="voice")].count("accepted") == 1
    _ok(at.selectbox(key="wb_pm").select("verb").run())
    _ok(at.selectbox(key="wb_pc_verb_None").select("voice").run())
    _ok(at.text_input(key="wb_pname").input("ভাববাচ্য").run())
    _press(at, "wb_psave")
    with db.get_connection(path) as c:
        assert [(p["name"], p["result_count"]) for p in an.patterns(c)] == [("ভাববাচ্য", 1)]


def test_write_a_claim_see_the_map_and_check(world):
    path, doc = world
    at = _open(path, "Claims and Arguments")
    at.text_area[0].input("নদীই সীমান্ত")
    _ok(next(b for b in at.button if b.label == "Save claim").click().run())
    with db.get_connection(path) as c:
        assert [x["statement"] for x in cl.all_claims(c)] == ["নদীই সীমান্ত"]
    assert any("নদীই সীমান্ত" in m.value for m in at.markdown)
    _ok(at.toggle(key="cl_check").set_value(True).run())
    assert any("still hold" in s.value for s in at.success)


def test_search_page_shows_places(world):
    path, doc = world
    at = _open(path, "Corpus Search")
    _ok(at.text_input(key="cs_query").input("ভাগ").run())
    assert any("2 places in 2 passages of 1 texts" in m.value for m in at.markdown)


def test_context_never_splits_a_letter():
    text = "ধীরে ধীরে বয়ে যায় নদী সমুদ্রের দিকে চলে"
    i = text.index("নদী")
    for width in range(1, 25):
        left, right = search_form.context(text, i, i + 3, width)
        words = text.split()
        assert all(w in words for w in (left.strip("… ") + " " + right.strip("… ")).split())
