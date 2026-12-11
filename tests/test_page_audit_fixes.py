"""Fixes from the page-by-page audit of 11 Dec."""
from pathlib import Path

from database import db, entity_ops as ops
from modules import parser
from modules.bengali_nlp import extract_candidates
from modules.bengali_nlp.variants import spelling_key, variant_reason, match_entity

APP = Path(__file__).resolve().parent.parent / "app.py"
WRAPPER = open(Path(__file__).with_name("test_review_safety_and_repair.py"), encoding="utf-8").read().split("WRAPPER = '''")[1].split("'''")[0]


def _app(path, page):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_string(WRAPPER.format(root=APP.parent, db=path, app=APP, page=page), default_timeout=90)
    at.run()
    assert [e.value for e in at.exception] == []
    return at


def _db(tmp_path):
    path = tmp_path / "t.db"
    db.init_db(path)
    src = "# ক\n\nইচ্ছামতী একটি ছোট নদী। না না, আর না। ভবানী বাঁড়ুয্যে এলেন। ভবানী বাঁড়ুয্যে হাসলেন।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="T", original_filename="t.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
    return path, doc


def test_bengali_spelling_variants_are_one_name():
    assert spelling_key("ইচ্ছামতী") == spelling_key("ইছামতী") == spelling_key("ইছামতি")
    assert spelling_key("মণ্ডল") == spelling_key("মন্ডল")
    assert variant_reason("ইচ্ছামতী", "ইছামতী")[0] == "spelling"
    assert match_entity("ইচ্ছামতী", [{"entity_id": "E", "canonical_name": "ইছামতী", "alt_names": None}])[0] == "E"
    found = extract_candidates([{"doc_id": "D", "passage_id": "P", "plain_text": "ইচ্ছামতীর ধারে"}], {"river": 5, "other": 1},
                               [{"canonical_name": "ইছামতী", "category_id": 5, "alt_names": None}])
    assert [(c["surface_form"], c["confidence_score"]) for c in found] == [("ইচ্ছামতী", 0.85)]


def test_word_frequency_can_hide_function_words(tmp_path):
    import app as _  # noqa: F401  (module import must not need a running server)
    path, doc = _db(tmp_path)
    at = _app(path, "Text Analysis")
    tables = [d.value for d in at.dataframe]
    terms = list(tables[0]["Term"])
    assert "না" not in terms and "আর" not in terms and "ভবানী" in terms
    grams = list(tables[1]["N-gram"])
    assert "ভবানী বাঁড়ুয্যে" in grams and "না না" not in grams


def test_metric_cards_are_wrapped_into_rows(tmp_path):
    path, doc = _db(tmp_path)
    at = _app(path, "Text Analysis")
    cards = [m.value for m in at.markdown if "metric-container" in m.value]
    assert len(cards) >= 6
    from ui.components import _fmt
    assert _fmt(151704) == "151,704" and _fmt(8.111) == "8.11" and _fmt("x") == "x"


def test_deleted_projects_can_be_restored_from_trash(tmp_path):
    path, doc = _db(tmp_path)
    with db.get_connection(path) as c:
        pid = db.create_project(c, "পুরনো প্রকল্প", "")
        db.soft_delete_project(c, pid)
    at = _app(path, "Trash and Recovery")
    next(b for b in at.button if b.key == f"restore_project_{pid}").click()
    at.run()
    with db.get_connection(path) as c:
        assert c.execute("SELECT deleted_at FROM projects WHERE project_id=?", (pid,)).fetchone()[0] is None


def test_add_entity_warns_about_an_existing_name_and_is_audited(tmp_path):
    path, doc = _db(tmp_path)
    with db.get_connection(path) as c:
        prof = db.get_profiles(c)[0]["profile_id"]
        cat = db.get_categories(c, prof)[0]["category_id"]
        ops.create_entity(c, prof, "ইছামতী", cat)
    at = _app(path, "Entity Catalogue")
    next(t for t in at.text_input if t.label == "Canonical name *").input("ইচ্ছামতী")
    next(b for b in at.button if b.label == "Register Entity").click()
    at.run()
    assert any("already exists" in w.value for w in at.warning)
    with db.get_connection(path) as c:
        assert c.execute("SELECT COUNT(*) FROM entities").fetchone()[0] == 1
        assert c.execute("SELECT COUNT(*) FROM audit_log WHERE record_type='entities' AND operation='created'").fetchone()[0] == 1
