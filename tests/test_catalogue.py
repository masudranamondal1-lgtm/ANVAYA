"""Entity Catalogue: side panel, open-details jump, hidden IDs, translated categories, bulk merge."""
from pathlib import Path

import pytest

from database import db, entity_ops as ops
from modules import parser
from utils import i18n

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def world(tmp_path):
    path = tmp_path / "textencode.db"
    db.init_db(path)
    src = "# নদী\n\nইছামতী নদী শান্ত। দেব এল।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="নদী", original_filename="n.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cats = {r["name"]: r["category_id"] for r in db.get_categories(c, prof)}
        river = ops.create_entity(c, prof, "ইছামতী", cats["River or hydrological feature"])
        deb = ops.create_entity(c, prof, "দেব", cats["Person"])
        deb2 = ops.create_entity(c, prof, "দেবব্রত", cats["Person"])
        para = next(p for p in db.get_passages(c, doc) if p["passage_type"] == "paragraph")
        db.save_mention(c, entity_id=river, doc_id=doc, passage_id=para["passage_id"], surface_form="ইছামতী", char_start=0, char_end=6)
    return path, prof, river, deb, deb2


PANEL = '''
import sys, pathlib, streamlit as st
sys.path.insert(0, r"{root}")
from database import db, entity_ops as ops
db.DB_PATH = pathlib.Path(r"{db}")
st.session_state.setdefault("language", "{lang}")
from ui import entity_catalogue
with db.get_connection() as conn:
    row = next(r for r in ops.entity_frequency(conn, {prof}) if r["entity_id"] == "{eid}")
entity_catalogue._side_panel(row, "Warm Ivory", "PROFILE TAB")
'''


def _run(src):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_string(src, default_timeout=60)
    at.run()
    assert not at.exception, at.exception
    return at


def test_side_panel_shows_entity_and_open_details_jumps_to_profile(world):
    path, prof, river, *_ = world
    at = _run(PANEL.format(root=ROOT, db=path, prof=prof, eid=river, lang="en"))
    text = " ".join(m.value for m in at.markdown)
    assert "ইছামতী" in text and "River or hydrological feature" in text
    at.button(key=f"cat_open_{river}").click()
    at.run()
    assert at.session_state["ent_tabs"] == "PROFILE TAB"
    assert at.session_state["profile_entity"] == river and at.session_state["profile_entity_select"] == river


def test_side_panel_category_in_bengali(world):
    path, prof, river, *_ = world
    at = _run(PANEL.format(root=ROOT, db=path, prof=prof, eid=river, lang="bn"))
    text = " ".join(m.value for m in at.markdown)
    assert "নদী বা জলাশয়" in text and "River or hydrological feature" not in text


def test_category_translation_keeps_researcher_categories():
    assert i18n.category("Person", "bn") == "ব্যক্তি"
    assert i18n.category("Settlement (village / town)", "bn") == "বসতি (গ্রাম / শহর)"
    assert i18n.category("আমার নিজের শ্রেণি", "bn") == "আমার নিজের শ্রেণি"      # created by the researcher: as stored
    assert i18n.category(None) == "—"


def test_every_built_in_and_pack_category_has_a_bengali_name():
    from database import taxonomy_packs as tp
    names = [n for n, _ in db.DEFAULT_CATEGORIES] + [c[0] if isinstance(c, tuple) else c["name"] for c in tp.ENTITY_CATEGORIES]
    missing = [n for n in names if f"category.{n}" not in i18n.catalogue("bn")]
    assert not missing, missing


APP = '''
import sys, pathlib, streamlit as st
sys.path.insert(0, r"{root}")
from database import db
db.DB_PATH = pathlib.Path(r"{db}")
st.session_state["_settings_loaded"] = True
_pages = []
st.Page = lambda fn, title=None, **kw: _pages.append((title, fn))
class _Nav:
    def run(self):
        dict(_pages)["Entity Catalogue"]()
st.navigation = lambda *a, **k: _Nav()
exec(compile(open(r"{app}", encoding="utf-8").read(), "app.py", "exec"))
'''


def test_catalogue_table_hides_internal_ids(world):
    path, prof, river, *_ = world
    at = _run(APP.format(root=ROOT, db=path, app=ROOT / "app.py"))
    assert at.metric[0].label == "Entities shown"
    table = at.dataframe[0]
    shown = list(table.proto.column_order)
    assert "Name" in shown and "entity_id" not in shown          # kept for selection, never displayed
    assert "entity_id" in list(table.value.columns)


def test_bulk_merge_from_the_side_column(world):
    path, prof, river, deb, deb2 = world
    src = f'''
import sys, pathlib, streamlit as st
sys.path.insert(0, r"{ROOT}")
from database import db, entity_ops as ops
db.DB_PATH = pathlib.Path(r"{path}")
from ui import entity_catalogue
with db.get_connection() as conn:
    rows = {{r["entity_id"]: r for r in ops.entity_frequency(conn, {prof})}}
    cats = {{c["name"]: c["category_id"] for c in db.get_categories(conn, {prof})}}
entity_catalogue._bulk_actions(["{deb}", "{deb2}"], rows, cats)
'''
    at = _run(src)
    at.selectbox(key="cat_merge_keep").set_value(deb2)
    at.button(key="cat_merge_btn").click()
    at.run()
    with db.get_connection(path) as c:
        live = {r[0] for r in c.execute("SELECT entity_id FROM entities WHERE deleted_at IS NULL")}
    assert deb2 in live and deb not in live
