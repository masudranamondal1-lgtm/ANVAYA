"""Category/relationship packs, '➕ New category' during review, new relationship types, starter word lists."""
from pathlib import Path

import pytest

from database import db, entity_ops as ops, lexicon, taxonomy_packs as packs
from modules import parser

APP = Path(__file__).resolve().parent.parent / "app.py"
WRAPPER = open(Path(__file__).with_name("test_review_safety_and_repair.py"), encoding="utf-8").read().split("WRAPPER = '''")[1].split("'''")[0]


@pytest.fixture()
def world(tmp_path):
    path = tmp_path / "t.db"
    db.init_db(path)
    src = "# ক\n\nমাঝি বলল, নৌকা ছাড়ো। মাঝি হাসল।\n\nমেধা আর দেবব্রত গেল। মেধা বলল।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="T", original_filename="t.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        paras = [p for p in db.get_passages(c, doc) if p["passage_type"] == "paragraph"]
        t = paras[0]["plain_text"]
        cands = [{"doc_id": doc, "passage_id": paras[0]["passage_id"], "surface_form": "মাঝি", "char_start": i, "char_end": i + 4,
                  "suggested_category_id": None, "confidence_score": 0.9, "recognition_method": "lexicon", "contextual_evidence": "",
                  "created_at": db.utc_now()} for i in (t.find("মাঝি"), t.rfind("মাঝি"))]
        db.bulk_save_candidates(c, cands)
    return path, doc, prof


def _app(path, page, state=None):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_string(WRAPPER.format(root=APP.parent, db=path, app=APP, page=page), default_timeout=90)
    at.session_state["ai_review_view"] = "Review by word (recommended)"   # these tests use the word-by-word card
    for k, v in (state or {}).items():
        at.session_state[k] = v
    at.run()
    assert [e.value for e in at.exception] == []
    return at


def test_packs_add_hierarchy_without_duplicates(world):
    path, doc, prof = world
    with db.get_connection(path) as c:
        cats, types = packs.preview(c, prof)
        assert any(x["name"] == "Fruit" and x["parent"] == "Plant" and not x["exists"] for x in cats)
        assert packs.apply(c, prof, ["Fruit", "Bird", "Profession / occupation"], ["spouse_of", "parent_of", "connected_to"]) == (3, 2)
        fruit = c.execute("SELECT parent_id FROM entity_categories WHERE name='Fruit'").fetchone()[0]
        assert c.execute("SELECT name FROM entity_categories WHERE category_id=?", (fruit,)).fetchone()[0] == "Plant"
        assert packs.apply(c, prof, ["Fruit"], ["spouse_of"]) == (0, 0)                     # never duplicated
        assert c.execute("SELECT directed FROM relationship_types WHERE name='spouse_of'").fetchone()[0] == 0
        c.execute("DELETE FROM entity_categories WHERE name='Animal'")
        assert packs.apply(c, prof, ["Fish"], []) == (1, 0)                                  # missing parent is created
        assert c.execute("SELECT COUNT(*) FROM entity_categories WHERE name='Animal'").fetchone()[0] == 1


def test_create_category_is_case_insensitive_and_audited(world):
    path, doc, prof = world
    with db.get_connection(path) as c:
        a = packs.create_category(c, prof, "Profession")
        assert packs.create_category(c, prof, "profession") == a
        with pytest.raises(ValueError):
            packs.create_category(c, prof, "  ")
        assert c.execute("SELECT COUNT(*) FROM audit_log WHERE record_type='entity_categories'").fetchone()[0] == 1


def test_review_by_word_creates_a_new_category_on_the_spot(world):
    path, doc, prof = world
    at = _app(path, "Candidate Review")
    pick = next(s for s in at.selectbox if s.key == f"grp_cat_{doc}_মাঝি")
    pick.set_value("➕ New category…")
    at.run()
    next(t for t in at.text_input if t.key == f"grp_cat_{doc}_মাঝি_newname").input("Profession")
    next(s for s in at.selectbox if s.key == f"grp_cat_{doc}_মাঝি_parent").set_value("Person")
    at.run()
    next(b for b in at.button if b.key == f"grp_apply_{doc}_মাঝি").click()
    at.run()
    assert [e.value for e in at.exception] == []
    with db.get_connection(path) as c:
        row = c.execute("""SELECT c.name, p.name AS parent FROM entities e JOIN entity_categories c ON c.category_id=e.category_id
                           LEFT JOIN entity_categories p ON p.category_id=c.parent_id WHERE e.canonical_name='মাঝি'""").fetchone()
        assert (row["name"], row["parent"]) == ("Profession", "Person")
        assert c.execute("SELECT COUNT(*) FROM mentions").fetchone()[0] == 2


def test_new_category_needs_a_name(world):
    path, doc, prof = world
    at = _app(path, "Candidate Review")
    next(s for s in at.selectbox if s.key == f"grp_cat_{doc}_মাঝি").set_value("➕ New category…")
    at.run()
    next(b for b in at.button if b.key == f"grp_apply_{doc}_মাঝি").click()
    at.run()
    assert any("name for the new category" in e.value for e in at.error)
    with db.get_connection(path) as c:
        assert c.execute("SELECT COUNT(*) FROM entities").fetchone()[0] == 0


def test_one_by_one_offers_new_category_too(world):
    path, doc, prof = world
    at = _app(path, "Candidate Review", {"ai_review_view": "One by one"})
    card = [s for s in at.selectbox if s.key and s.key.startswith("candidate_category_v2_")][0]
    card.set_value("➕ New category…")
    at.run()
    next(t for t in at.text_input if t.key == f"{card.key}_newname").input("Boatman trade")
    at.run()
    next(b for b in at.button if b.label == "Apply researcher decision").click()
    at.run()
    with db.get_connection(path) as c:
        assert c.execute("SELECT c.name FROM entities e JOIN entity_categories c ON c.category_id=e.category_id").fetchone()[0] == "Boatman trade"


def test_relationship_with_a_new_type(world):
    path, doc, prof = world
    with db.get_connection(path) as c:
        cats = {r["name"]: r["category_id"] for r in db.get_categories(c, prof)}
        a = ops.create_entity(c, prof, "মেধা", cats["Person"])
        b = ops.create_entity(c, prof, "দেবব্রত", cats["Person"])
    at = _app(path, "Relationships")
    next(s for s in at.selectbox if s.key == "ra_src").set_value(a)
    at.run()
    next(s for s in at.selectbox if s.key == "ra_tgt").set_value(b)
    next(s for s in at.selectbox if s.key == "ra_type").set_value("__new__")
    at.run()
    next(t for t in at.text_input if t.key == "ra_newtype_name").input("friend_of")
    next(t for t in at.text_input if t.key == "ra_newtype_group").input("Social")
    next(cb for cb in at.checkbox if cb.key == "ra_newtype_dir").uncheck()
    at.run()
    next(b for b in at.button if b.key == "ra_save").click()
    at.run()
    assert [e.value for e in at.exception] == []
    with db.get_connection(path) as c:
        r = c.execute("SELECT rt.name, rt.group_name, rt.directed FROM relationships r JOIN relationship_types rt ON rt.type_id=r.type_id").fetchone()
        assert tuple(r) == ("friend_of", "Social", 0)


def test_taxonomy_pack_tab_and_starter_lists(world):
    path, doc, prof = world
    at = _app(path, "Taxonomy")
    next(b for b in at.button if b.key == "pack_apply").click()
    at.run()
    with db.get_connection(path) as c:
        n_c = c.execute("SELECT COUNT(*) FROM entity_categories").fetchone()[0]
        n_t = c.execute("SELECT COUNT(*) FROM relationship_types").fetchone()[0]
    assert n_c >= 12 + len(packs.ENTITY_CATEGORIES) - 1 and n_t >= 16 + len(packs.RELATIONSHIP_TYPES) - 1
    at = _app(path, "Lexicon")
    next(m for m in at.multiselect if m.key == "lex_starter_pick").set_value(["Fruit", "Profession / occupation"])
    at.run()
    next(b for b in at.button if b.key == "lex_starter_go").click()
    at.run()
    with db.get_connection(path) as c:
        words = {r["term"]: r["category_name"] for r in lexicon.list_entries(c, prof)}
    assert words["আম"] == "Fruit" and words["মাঝি"] == "Profession / occupation"


def test_pack_success_message_survives_the_reload(world):
    path, doc, prof = world
    at = _app(path, "Taxonomy")
    next(b for b in at.button if b.key == "pack_apply").click()
    at.run()
    assert any("Added 40 categories" in s.value for s in at.success)
