"""Other entity types, name variants, catalogue operations (merge/undo/frequency) and relationships."""
from pathlib import Path

import pytest

from database import db, entity_ops as ops
from modules import parser
from modules.bengali_nlp import extract_candidates
from modules.bengali_nlp.categories import category_for
from modules.bengali_nlp.variants import base_name, match_entity, suggest_groups, variant_reason

APP = Path(__file__).resolve().parent.parent / "app.py"
CATS = {"person": 1, "plant": 2, "animal": 3, "place": 4, "river or hydrological feature": 5, "institution": 6, "event": 9, "other": 12}


# ---------------------------------------------------------------- engine: places, rivers, institutions
TEXT = [
    "দেখতে পাচ্ছ নদী, একটা নদী বয়ে আসছে— এই নদীর নাম মরালী।",
    "মরালী বিলের ধারে আমরা বসলাম। মরালী শুকিয়ে যাচ্ছে।",
    "তুরাগ নদ দখল হয়েছে। তুরাগ নদের পাড়ে বসতি।",
    "শিমুলপুর থেকে এল সবাই। শিমুলপুরে মেলা বসে। শিমুলপুর গ্রাম বড়।",
    "শ্রীমা মহিলা সমিতি সভা ডাকল। শ্রীমা মহিলা সমিতি আবার বসবে।",
    "সবুজ জঙ্গল, সবুজ মাঠ, সবুজ ধান, সবুজ পাতা, সবুজ ঘাস আর সবুজ গাছ।",
    "উচ্চ আদালত রায় দিল। উচ্চ আদালত আবার বলল।",
]
PASSAGES = [{"doc_id": "D", "passage_id": f"P{i}", "plain_text": t} for i, t in enumerate(TEXT)]


@pytest.fixture(scope="module")
def found():
    out = extract_candidates(PASSAGES, CATS, [])
    for c in out:
        t = TEXT[int(c["passage_id"][1:])]
        assert t[c["char_start"]:c["char_end"]] == c["surface_form"]
    return {(c["passage_id"], c["surface_form"]): c for c in out}


def test_river_name_from_naming_clause_and_apposition(found):
    assert found[("P0", "মরালী")]["suggested_category_id"] == 5
    assert ("P1", "মরালী") in found            # also in মরালী বিলের and a bare later use
    assert ("P2", "তুরাগ") in found and found[("P2", "তুরাগ")]["suggested_category_id"] == 5


def test_place_with_toponymic_ending_is_found_in_inflected_forms():
    hits = [c for c in extract_candidates(PASSAGES, CATS, []) if c["surface_form"] == "শিমুলপুর"]
    assert len(hits) == 3                       # শিমুলপুর থেকে, শিমুলপুরে (suffix left out), শিমুলপুর গ্রাম
    assert all(c["suggested_category_id"] == 4 for c in hits)


def test_multiword_institution_is_proposed_as_a_phrase(found):
    assert found[("P4", "শ্রীমা মহিলা সমিতি")]["suggested_category_id"] == 6


def test_adjectives_and_generic_two_word_descriptions_are_not_names(found):
    surfaces = {s for _, s in found}
    assert "সবুজ" not in surfaces and "উচ্চ আদালত" not in surfaces


def test_category_mapping_uses_the_researchers_category_names():
    assert category_for("river", CATS) == 5 and category_for("place", CATS) == 4
    assert category_for("institution", {"Organisation".lower(): 7, "other": 1}) == 7
    assert category_for("river", {"place": 4, "other": 1}) == 4      # no water category: fall back to place


# ---------------------------------------------------------------- variants
def test_variant_reasons():
    assert variant_reason("দেব", "দেবদা")[0] == "same"
    assert variant_reason("দেববাবু", "দেব")[0] == "same"
    assert variant_reason("দেব", "দেবব্রত")[0] == "short form"
    assert variant_reason("শিপ্টন্", "শিপটন")[0] == "spelling"
    assert variant_reason("গৌর", "গৌরী") is None and variant_reason("সুজন", "সুজাতা") is None
    assert base_name("সুনীলদার") == "সুনীল" and base_name("গ্র্যান্ট সাহেব") == "গ্র্যান্ট"


def test_match_entity_by_alias_and_base_name():
    ents = [{"entity_id": "E1", "canonical_name": "দেবব্রত", "alt_names": "দেব", "category_id": 1},
            {"entity_id": "E2", "canonical_name": "সুনীল", "alt_names": None, "category_id": 1}]
    assert match_entity("দেব", ents)[0] == "E1"
    assert match_entity("দেবদা", ents)[0] == "E1"         # base name দেব is an alias of E1
    assert match_entity("সুনীলদা", ents)[0] == "E2"
    assert match_entity("মেধা", ents) == (None, None)


def test_suggest_groups_same_category_only_and_short_forms_need_shared_documents():
    ents = [{"entity_id": "E1", "canonical_name": "দেবব্রত", "alt_names": "", "category_id": 1},
            {"entity_id": "E2", "canonical_name": "দেব", "alt_names": "", "category_id": 1},
            {"entity_id": "E3", "canonical_name": "দেবদা", "alt_names": "", "category_id": 1},
            {"entity_id": "E4", "canonical_name": "দেব", "alt_names": "", "category_id": 4}]
    pairs = {(a["entity_id"], b["entity_id"]): s for a, b, s, _ in suggest_groups(ents, shared_docs=lambda a, b: 1)}
    assert pairs[("E2", "E3")] == "same" and pairs[("E1", "E2")] == "short form"
    assert not any("E4" in k for k in pairs)
    pairs = {(a["entity_id"], b["entity_id"]) for a, b, *_ in suggest_groups(ents, shared_docs=lambda a, b: 0)}
    assert ("E1", "E2") not in pairs and ("E2", "E3") in pairs


# ---------------------------------------------------------------- database operations
@pytest.fixture()
def world(tmp_path):
    path = tmp_path / "t.db"
    db.init_db(path)
    src = "# অধ্যায়\n\nদেব বলল, মেধা এল। দেবদা হাসল।\n\nদেববাবু আর মেধা নদীর ধারে। দেব ভাবল।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="T", original_filename="t.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cats = {r["name"]: r["category_id"] for r in db.get_categories(c, prof)}
        paras = [p for p in db.get_passages(c, doc) if p["passage_type"] == "paragraph"]
        ids = {}
        for name in ("দেব", "দেবদা", "দেববাবু", "মেধা"):
            ids[name] = db.next_entity_id(c)
            c.execute("INSERT INTO entities(entity_id,profile_id,canonical_name,category_id,created_at) VALUES(?,?,?,?,?)",
                      (ids[name], prof, name, cats["Person"], db.utc_now()))
        for p in paras:
            t = p["plain_text"]
            for name in ("দেবদা", "দেববাবু", "মেধা", "দেব"):
                i = t.find(name)
                while i != -1:
                    end = i + len(name)
                    if not (name == "দেব" and t[end:end + 1] in ("দ", "ব")):
                        db.save_mention(c, entity_id=ids[name], doc_id=doc, passage_id=p["passage_id"], surface_form=name, char_start=i, char_end=end)
                    i = t.find(name, end)
        rt = db.get_relationship_types(c, prof)
    return path, doc, prof, cats, ids, paras, rt


def test_frequency_counts_mentions_documents_and_written_forms(world):
    path, doc, prof, cats, ids, *_ = world
    with db.get_connection(path) as c:
        rows = {r["entity_id"]: r for r in ops.entity_frequency(c, prof)}
    assert rows[ids["দেব"]]["mentions"] == 2 and rows[ids["মেধা"]]["mentions"] == 2
    assert rows[ids["দেব"]]["documents"] == 1


def test_merge_moves_mentions_aliases_relationships_and_undo_restores_everything(world):
    path, doc, prof, cats, ids, paras, rt = world
    with db.get_connection(path) as c:
        r1 = ops.create_relationship(c, ids["দেবদা"], ids["মেধা"], rt[0]["type_id"], "x")
        r_loop = ops.create_relationship(c, ids["দেবদা"], ids["দেব"], rt[0]["type_id"], "y")
        log_ids = ops.merge_entities(c, ids["দেব"], [ids["দেবদা"], ids["দেববাবু"]])
        rows = {r["entity_id"]: r for r in ops.entity_frequency(c, prof)}
        merged = rows[ids["দেব"]]
        assert merged["mentions"] == 4
        assert dict(merged["variants"]) == {"দেব": 2, "দেবদা": 1, "দেববাবু": 1}
        assert set(x.strip() for x in merged["alt_names"].split(",")) == {"দেবদা", "দেববাবু"}
        assert ids["দেবদা"] not in rows
        rel = c.execute("SELECT source_entity_id, deleted_at FROM relationships WHERE relationship_id=?", (r1,)).fetchone()
        assert rel["source_entity_id"] == ids["দেব"] and rel["deleted_at"] is None
        assert c.execute("SELECT deleted_at FROM relationships WHERE relationship_id=?", (r_loop,)).fetchone()[0]  # self-loop removed
        for log_id in reversed(log_ids):
            ops.undo_merge(c, log_id)
        rows = {r["entity_id"]: r for r in ops.entity_frequency(c, prof)}
        assert rows[ids["দেবদা"]]["mentions"] == 1 and rows[ids["দেব"]]["mentions"] == 2
        assert not rows[ids["দেব"]]["alt_names"]
        assert c.execute("SELECT source_entity_id FROM relationships WHERE relationship_id=?", (r1,)).fetchone()[0] == ids["দেবদা"]
        assert c.execute("SELECT deleted_at FROM relationships WHERE relationship_id=?", (r_loop,)).fetchone()[0] is None
        with pytest.raises(ValueError):
            ops.undo_merge(c, log_ids[0])


def test_edit_canonical_alias_reassign_and_trash(world):
    path, doc, prof, cats, ids, *_ = world
    with db.get_connection(path) as c:
        ops.update_entity(c, ids["মেধা"], notes="প্রধান চরিত্র", alt_names="মেধা, মেধাদি")
        e = c.execute("SELECT * FROM entities WHERE entity_id=?", (ids["মেধা"],)).fetchone()
        assert e["notes"] == "প্রধান চরিত্র" and e["alt_names"] == "মেধাদি"   # canonical name not repeated as alias
        ops.make_canonical(c, ids["মেধা"], "মেধাদি")
        e = c.execute("SELECT * FROM entities WHERE entity_id=?", (ids["মেধা"],)).fetchone()
        assert e["canonical_name"] == "মেধাদি" and e["alt_names"] == "মেধা"
        m = ops.mentions_page(c, ids["দেবদা"])[0]
        ops.reassign_mention(c, m["mention_id"], ids["দেব"])
        assert ops.mentions_page(c, ids["দেবদা"]) == []
        with pytest.raises(ValueError):
            ops.update_entity(c, ids["দেব"], canonical_name="  ")
        assert ops.trash_entities(c, [ids["দেববাবু"]]) == 1
        assert ids["দেববাবু"] not in {r["entity_id"] for r in ops.entity_frequency(c, prof)}


def test_accept_all_candidates_with_the_same_text_applies_the_same_edit(world):
    path, doc, prof, cats, ids, paras, rt = world
    with db.get_connection(path) as c:
        cands = []
        for p in paras:
            t = p["plain_text"]
            i = t.find("মেধা")
            cands.append({"doc_id": doc, "passage_id": p["passage_id"], "surface_form": "মেধা এল" if "মেধা এল" in t else "মেধা",
                          "char_start": i, "char_end": i + (7 if "মেধা এল" in t else 4), "suggested_category_id": 1,
                          "confidence_score": 0.9, "recognition_method": "t", "contextual_evidence": "", "created_at": db.utc_now()})
        c.execute("DELETE FROM mentions")
        db.bulk_save_candidates(c, cands)
        linked, skipped = ops.accept_candidates_by_surface(c, doc, "মেধা", ids["মেধা"], rel_start=0, rel_end=4, linked_text="মেধা")
        assert (linked, skipped) == (1, 0)
        linked, skipped = ops.accept_candidates_by_surface(c, doc, "মেধা এল", ids["মেধা"], rel_start=0, rel_end=4, linked_text="মেধা")
        assert linked == 1
        assert [r[0] for r in c.execute("SELECT surface_form FROM mentions")] == ["মেধা", "মেধা"]


def test_relationships_duplicates_cooccurrence_suggestions_and_types(world):
    path, doc, prof, cats, ids, paras, rt = world
    with db.get_connection(path) as c:
        pairs = ops.cooccurrence_pairs(c, prof, min_count=1)
        assert any({p["a"], p["b"]} == {ids["দেব"], ids["মেধা"]} for p in pairs)
        t = rt[0]["type_id"]
        rid = ops.create_relationship(c, ids["দেব"], ids["মেধা"], t, "", evidence_passage_id=paras[0]["passage_id"])
        assert db.get_evidence_for_relationship(c, rid)[0]["source_identifier"] == paras[0]["passage_id"]
        with pytest.raises(ValueError):
            ops.create_relationship(c, ids["দেব"], ids["মেধা"], t, "")
        with pytest.raises(ValueError):
            ops.create_relationship(c, ids["দেব"], ids["দেব"], t, "")
        assert not any({p["a"], p["b"]} == {ids["দেব"], ids["মেধা"]} for p in ops.cooccurrence_pairs(c, prof, min_count=1))
        ops.swap_direction(c, rid)
        assert c.execute("SELECT source_entity_id FROM relationships WHERE relationship_id=?", (rid,)).fetchone()[0] == ids["মেধা"]
        ops.bulk_set_assessment(c, [rid], "supported")
        with pytest.raises(ValueError):
            ops.delete_relationship_type(c, t)                      # in use
        new = db.save_relationship_type(c, profile_id=prof, group_name="Kin", name="kin_of", description="", directed=0)
        ops.update_relationship_type(c, new, name="sibling_of", description="d", directed=False, group_name="Kin")
        ops.delete_relationship_type(c, new)
        assert ops.bulk_trash_relationships(c, [rid]) == 1


# ---------------------------------------------------------------- pages, driven like a researcher would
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


def _app(path, page, view=None):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_string(WRAPPER.format(root=APP.parent, db=path, app=APP, page=page), default_timeout=90)
    if view:
        at.session_state["ai_review_view"] = view
    at.run()
    assert [e.value for e in at.exception] == []
    return at


def test_variants_tab_merges_with_one_click(world):
    path, doc, prof, cats, ids, *_ = world
    at = _app(path, "Entity Catalogue")
    merge = [b for b in at.button if b.label == "Merge" and b.key and b.key.startswith("var_merge_")]
    assert merge
    merge[0].click()
    at.run()
    assert [e.value for e in at.exception] == []
    with db.get_connection(path) as c:
        assert c.execute("SELECT COUNT(*) FROM audit_log WHERE operation='merged'").fetchone()[0] == 1


def test_relationship_page_adds_a_relationship_with_passage_evidence(world):
    path, doc, prof, cats, ids, *_ = world
    at = _app(path, "Relationships")
    src = next(s for s in at.selectbox if s.key == "ra_src")
    tgt = next(s for s in at.selectbox if s.key == "ra_tgt")
    src.set_value(ids["দেব"])
    tgt.set_value(ids["মেধা"])
    at.run()
    evs = next(s for s in at.selectbox if s.key == "ra_ev")
    evs.select_index(1)
    at.run()
    next(b for b in at.button if b.key == "ra_save").click()
    at.run()
    assert [e.value for e in at.exception] == []
    with db.get_connection(path) as c:
        rels = db.list_relationships(c, scope="all")
        assert len(rels) == 1 and rels[0]["evidence_count"] == 1
    at = _app(path, "Relationships")   # browse tab renders the new relationship
    assert any("Edit one relationship" in m.value for m in at.markdown)


def test_review_page_links_every_occurrence_of_the_same_text(world):
    path, doc, prof, cats, ids, paras, rt = world
    with db.get_connection(path) as c:
        c.execute("DELETE FROM mentions")
        cands = []
        for p in paras:
            i = p["plain_text"].find("মেধা")
            cands.append({"doc_id": doc, "passage_id": p["passage_id"], "surface_form": "মেধা", "char_start": i, "char_end": i + 4,
                          "suggested_category_id": cats["Person"], "confidence_score": 0.9, "recognition_method": "karaka_person",
                          "contextual_evidence": "", "created_at": db.utc_now()})
        db.bulk_save_candidates(c, cands)
        n = db.count_candidates(c, doc)
    assert n == 2
    at = _app(path, "AI Candidate Review", view="One by one")
    next(r for r in at.radio if r.label == "Decision").set_value("Link to existing entity")
    at.run()
    box = next(cb for cb in at.checkbox if cb.label.startswith("Apply to all 2"))
    box.check()
    at.run()
    link = next(s for s in at.selectbox if s.label == "Existing entity")
    assert ids["মেধা"] in link.value                 # preselected by name
    next(b for b in at.button if b.label == "Apply researcher decision").click()
    at.run()
    assert [e.value for e in at.exception] == []
    with db.get_connection(path) as c:
        assert c.execute("SELECT COUNT(*) FROM mentions WHERE entity_id=? AND deleted_at IS NULL", (ids["মেধা"],)).fetchone()[0] == 2
        assert db.count_candidates(c, doc) == 0
