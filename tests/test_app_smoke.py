"""Smoke test: every Streamlit page renders on a seeded database without raising.

This does not click anything; it catches NameError/AttributeError/SQL errors
(e.g. a page calling a database function that does not exist).
"""
from pathlib import Path

import pytest

from database import db
from modules import parser

APP = Path(__file__).resolve().parent.parent / "app.py"
PAGES = ["Corpus Search", "Analysis Workbench", "Claims and Arguments", "Dashboard", "Projects", "Documents", "Reader", "Text Analysis",
         "Network Analysis", "Spatial Analysis", "Manual Annotation", "Candidate Review",
         "Entity Catalogue", "Relationships", "Taxonomy", "Lexicon", "Trash and Recovery",
         "Export", "Settings", "Help and About"]

WRAPPER = '''
import sys, pathlib, streamlit as st
sys.path.insert(0, r"{root}")
from database import db
db.DB_PATH = pathlib.Path(r"{db}")
_pages = []
st.Page = lambda fn, title=None, **kw: _pages.append((title, fn))
class _Nav:
    def run(self):
        dict(_pages)[st.session_state["_smoke_page"]]()
st.navigation = lambda *a, **k: _Nav()
exec(compile(open(r"{app}", encoding="utf-8").read(), "app.py", "exec"))
'''


@pytest.fixture(scope="module")
def seeded_db(tmp_path_factory):
    path = tmp_path_factory.mktemp("smoke") / "smoke.db"
    db.init_db(path)
    src = "# ইছামতী\n\nইছামতী নদী শান্ত ছিল। জেলে মাছ ধরে।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="ইছামতী", original_filename="a.md", source_text=src,
                               passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cats = {r["name"]: r["category_id"] for r in db.get_categories(c, prof)}
        river = db.next_entity_id(c)
        c.execute("INSERT INTO entities(entity_id,profile_id,canonical_name,category_id,created_at) VALUES(?,?,?,?,?)",
                  (river, prof, "ইছামতী", cats["River or hydrological feature"], db.utc_now()))
        fisher = db.next_entity_id(c)
        c.execute("INSERT INTO entities(entity_id,profile_id,canonical_name,category_id,created_at) VALUES(?,?,?,?,?)",
                  (fisher, prof, "জেলে", cats["Person"], db.utc_now()))
        para = next(p for p in db.get_passages(c, doc) if p["passage_type"] == "paragraph")
        db.save_mention(c, entity_id=river, doc_id=doc, passage_id=para["passage_id"], surface_form="ইছামতী", char_start=0, char_end=6)
        db.save_relationship(c, fisher, river, db.get_relationship_types(c, prof)[0]["type_id"], "x", doc_id=doc)
    return path


@pytest.mark.parametrize("page", PAGES)
def test_page_renders_without_exception(page, seeded_db):
    from streamlit.testing.v1 import AppTest
    code = WRAPPER.format(root=APP.parent, db=seeded_db, app=APP)
    at = AppTest.from_string(code, default_timeout=90)
    at.session_state["_smoke_page"] = page
    at.run()
    assert [e.value for e in at.exception] == []
