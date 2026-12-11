"""Deleted relationships can be removed permanently from the trash, with a backup first."""
from pathlib import Path

import pytest

from database import db
from modules import parser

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
        dict(_pages)["Trash and Recovery"]()
st.navigation = lambda *a, **k: _Nav()
exec(compile(open(r"{app}", encoding="utf-8").read(), "app.py", "exec"))
'''


def _setup(tmp_path, n=2):
    path = tmp_path / "textencode.db"
    db.init_db(path)
    src = "# ক\n\nরাম ও শ্যাম নদীর ধারে।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="ক", original_filename="k.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cat = db.get_categories(c, prof)[0]["category_id"]
        ids = []
        for name in ("রাম", "শ্যাম"):
            eid = db.next_entity_id(c)
            c.execute("INSERT INTO entities(entity_id,profile_id,canonical_name,category_id,created_at) VALUES(?,?,?,?,?)", (eid, prof, name, cat, db.utc_now()))
            ids.append(eid)
        rtype = db.get_relationship_types(c, prof)[0]["type_id"]
        rels = []
        for i in range(n):
            rid = db.save_relationship(c, ids[0], ids[1], rtype, f"r{i}", doc_id=doc)
            db.add_evidence_bundle(c, rid, "textual", "রাম ও শ্যাম")
            rels.append(rid)
        live = db.save_relationship(c, ids[1], ids[0], rtype, "live", doc_id=doc)
        for rid in rels:
            db.soft_delete_relationship(c, rid)
    return path, rels, live


def test_db_function_only_removes_trashed_relationships(tmp_path):
    path, rels, live = _setup(tmp_path, 1)
    with db.get_connection(path) as c:
        with pytest.raises(ValueError):
            db.permanent_delete_relationship(c, live)            # not in the trash
        db.permanent_delete_relationship(c, rels[0])
        assert c.execute("SELECT COUNT(*) FROM relationships WHERE relationship_id=?", (rels[0],)).fetchone()[0] == 0
        assert c.execute("SELECT COUNT(*) FROM evidence_bundles WHERE relationship_id=?", (rels[0],)).fetchone()[0] == 0
        assert c.execute("SELECT COUNT(*) FROM relationships WHERE relationship_id=?", (live,)).fetchone()[0] == 1
        assert c.execute("SELECT COUNT(*) FROM audit_log WHERE record_id=? AND operation='permanently_deleted'", (rels[0],)).fetchone()[0] == 1


def _app(path):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_string(WRAPPER.format(root=ROOT, db=path, app=ROOT / "app.py"), default_timeout=90)
    at.session_state["_settings_loaded"] = True
    at.run()
    assert not at.exception, at.exception
    return at


def test_trash_page_deletes_one_after_confirmation_with_backup(tmp_path):
    path, rels, live = _setup(tmp_path, 2)
    at = _app(path)
    button = next(b for b in at.button if b.key == f"permanent_rel_{rels[0]}")
    assert button.disabled                                       # needs the checkbox first
    next(cb for cb in at.checkbox if cb.key == f"confirm_delete_rel_{rels[0]}").check()
    at.run()
    next(b for b in at.button if b.key == f"permanent_rel_{rels[0]}").click()
    at.run()
    assert not at.exception, at.exception
    with db.get_connection(path) as c:
        remaining = {r[0] for r in c.execute("SELECT relationship_id FROM relationships")}
    assert rels[0] not in remaining and rels[1] in remaining and live in remaining
    assert list(tmp_path.glob("*backup*")), "no backup was made before deleting"


def test_trash_page_deletes_all_trashed_relationships(tmp_path):
    path, rels, live = _setup(tmp_path, 3)
    at = _app(path)
    next(cb for cb in at.checkbox if cb.key == "confirm_purge_all_rels").check()
    at.run()
    next(b for b in at.button if b.key == "purge_all_rels").click()
    at.run()
    with db.get_connection(path) as c:
        remaining = {r[0] for r in c.execute("SELECT relationship_id FROM relationships")}
    assert remaining == {live}
