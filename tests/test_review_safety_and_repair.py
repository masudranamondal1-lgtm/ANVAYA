"""Review safety (no silent links), grouped review, decisions panel and repair tools."""
from pathlib import Path

import pytest

from database import db, entity_ops as ops
from modules import parser
from modules.bengali_nlp import extract_candidates

APP = Path(__file__).resolve().parent.parent / "app.py"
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


def _app(path, page="Candidate Review", view=None):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_string(WRAPPER.format(root=APP.parent, db=path, app=APP, page=page), default_timeout=90)
    at.session_state["ai_review_view"] = view or "Review by word (recommended)"
    at.run()
    assert [e.value for e in at.exception] == []
    return at


@pytest.fixture()
def world(tmp_path):
    path = tmp_path / "t.db"
    db.init_db(path)
    src = "# ক\n\nমেধা বলল, চলো। ইছামতী নদী শান্ত।\n\nমেধা হাসল। মেধার সঙ্গে দেবব্রত এল।\n\nদেবব্রত বলল, মেধা আসবে।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="T", original_filename="t.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cats = {r["name"]: r["category_id"] for r in db.get_categories(c, prof)}
        river = ops.create_entity(c, prof, "ইছামতী", cats["River or hydrological feature"])
        paras = [p for p in db.get_passages(c, doc) if p["passage_type"] == "paragraph"]
        cands = []
        for p in paras:
            t = p["plain_text"]
            for name in ("মেধা", "দেবব্রত"):
                i = t.find(name)
                while i != -1:
                    cands.append({"doc_id": doc, "passage_id": p["passage_id"], "surface_form": t[i:i + len(name) + (1 if t[i + len(name):i + len(name) + 1] == "র" else 0)],
                                  "char_start": i, "char_end": i + len(name) + (1 if t[i + len(name):i + len(name) + 1] == "র" else 0),
                                  "suggested_category_id": cats["Person"], "confidence_score": 0.9, "recognition_method": "karaka_person",
                                  "contextual_evidence": "agent", "created_at": db.utc_now()})
                    i = t.find(name, i + 1)
        db.bulk_save_candidates(c, cands)
    return path, doc, prof, cats, river


def test_one_by_one_never_preselects_an_unrelated_entity(world):
    path, doc, prof, cats, river = world
    at = _app(path, view="One by one")
    radios = [r for r in at.radio if r.label == "Decision" and r.key.startswith("candidate_decision_")]
    assert radios and all(r.value == "Create new entity" for r in radios)   # no matching entity -> create, not link
    radios[0].set_value("Link to existing entity")
    at.run()
    box = next(s for s in at.selectbox if s.label == "Existing entity")
    assert box.value is None                                                # nothing chosen until the researcher chooses
    next(b for b in at.button if b.label == "Apply researcher decision").click()
    at.run()
    with db.get_connection(path) as c:
        assert c.execute("SELECT COUNT(*) FROM mentions").fetchone()[0] == 0


def test_reject_all_needs_confirmation(world):
    path, doc, *_ = world
    at = _app(path, view="One by one")
    assert not [b for b in at.button if b.label == "Confirm reject all"]
    next(cb for cb in at.checkbox if cb.label.startswith("Reject all")).check()
    at.run()
    assert [b for b in at.button if b.label == "Confirm reject all"]


def test_grouped_review_creates_an_entity_and_links_every_occurrence(world):
    path, doc, prof, cats, river = world
    at = _app(path)
    word = next(s for s in at.selectbox if s.key == f"grp_word_{doc}")
    word.set_value("মেধা")
    at.run()
    assert next(r for r in at.radio if r.key.startswith(f"grp_dec_{doc}_মেধা")).value == "Create new entity"
    next(b for b in at.button if b.key == f"grp_apply_{doc}_মেধা").click()
    at.run()
    assert [e.value for e in at.exception] == []
    with db.get_connection(path) as c:
        e = c.execute("SELECT entity_id, category_id FROM entities WHERE canonical_name='মেধা'").fetchone()
        assert e and e["category_id"] == cats["Person"]
        assert c.execute("SELECT COUNT(*) FROM mentions WHERE entity_id=?", (e["entity_id"],)).fetchone()[0] == 3


def test_grouped_review_strips_the_genitive_and_links_to_the_preselected_entity(world):
    path, doc, prof, cats, river = world
    with db.get_connection(path) as c:
        medha = ops.create_entity(c, prof, "মেধা", cats["Person"])
    at = _app(path)
    next(s for s in at.selectbox if s.key == f"grp_word_{doc}").set_value("মেধার")
    at.run()
    next(s for s in at.selectbox if s.key == f"grp_span_{doc}_মেধার").set_value("মেধা")
    at.run()
    assert next(r for r in at.radio if r.key.startswith(f"grp_dec_{doc}_মেধার")).value == "Link to existing entity"
    assert next(s for s in at.selectbox if s.label == "Existing entity" and s.key.startswith("grp_target")).value == medha
    next(b for b in at.button if b.key == f"grp_apply_{doc}_মেধার").click()
    at.run()
    with db.get_connection(path) as c:
        assert [tuple(r) for r in c.execute("SELECT entity_id, surface_form FROM mentions")] == [(medha, "মেধা")]


def test_never_suggest_and_restore_rejected(world):
    path, doc, prof, cats, river = world
    with db.get_connection(path) as c:
        assert ops.reject_group(c, doc, "দেবব্রত", never_again=True) == 2
        assert "দেবব্রত" in ops.suppressed_forms(c)
        ops.reject_group(c, doc, "মেধা")
        assert "মেধা" not in ops.suppressed_forms(c)          # an ordinary rejection does not block future suggestions
        assert ops.restore_rejected(c, doc, "মেধা") == 3
        assert db.count_candidates(c, doc) == 4                   # 3 মেধা + 1 মেধার; দেবব্রত stays rejected
        ops.unsuppress_form(c, "দেবব্রত")
        assert ops.suppressed_forms(c) == []


def test_wrong_links_are_detected_and_returned_to_review(world):
    path, doc, prof, cats, river = world
    with db.get_connection(path) as c:
        ops.accept_candidates_by_surface(c, doc, "মেধা", river)          # the old silent mis-link
        ok_p = next(p for p in db.get_passages(c, doc) if "ইছামতী" in p["plain_text"])
        i = ok_p["plain_text"].find("ইছামতী")
        db.save_mention(c, entity_id=river, doc_id=doc, passage_id=ok_p["passage_id"], surface_form="ইছামতী", char_start=i, char_end=i + 6)
        bad = ops.suspicious_links(c, river)
        assert [b["surface_form"] for b in bad] == ["মেধা"]
        assert ops.return_mentions_to_review(c, [m for b in bad for m in b["mention_ids"]]) == 3
        assert [r[0] for r in c.execute("SELECT surface_form FROM mentions WHERE deleted_at IS NULL")] == ["ইছামতী"]
        assert db.count_candidates(c, doc) == 6


def test_edit_history_restores_a_renamed_entity(world):
    path, doc, prof, cats, river = world
    with db.get_connection(path) as c:
        ops.make_canonical(c, river, "আনিস")
        ops.update_entity(c, river, alt_names="")
        h = ops.entity_edit_history(c, river)
        ops.restore_entity_version(c, river, h[-1]["log_id"])     # the first edit's "before"
        e = c.execute("SELECT canonical_name FROM entities WHERE entity_id=?", (river,)).fetchone()
        assert e[0] == "ইছামতী"


def test_auto_suggest_off_excludes_an_entity_from_dictionary_matching(world):
    path, doc, prof, cats, river = world
    with db.get_connection(path) as c:
        passages = [dict(p) for p in db.get_passages(c, doc)]
        cmap = {r["name"].lower(): r["category_id"] for r in db.get_categories(c, prof)}
        assert any(x["surface_form"] == "ইছামতী" for x in extract_candidates(passages, cmap, db.get_entities(c, prof)))
        ops.set_auto_suggest(c, [river], False)
        assert not any(x["surface_form"] == "ইছামতী" and x["recognition_method"] == "dictionary"
                       for x in extract_candidates(passages, cmap, db.get_entities(c, prof)))


def test_catalogue_hides_unmentioned_entities_and_can_trash_them(world):
    path, doc, prof, cats, river = world
    at = _app(path, "Entity Catalogue")
    assert next(m for m in at.metric if m.label == "Entities shown").value == "0"
    with db.get_connection(path) as c:
        assert ops.trash_unmentioned(c, prof) == 1


def test_clitic_form_of_an_excluded_name_is_not_a_new_name():
    cats = {"person": 1, "other": 2}
    text = ["মেধা বলল। মেধা হাসল। মেধা ভাবল। মেধাও বলল। মেধাও হাসল।"]
    found = extract_candidates([{"doc_id": "D", "passage_id": "P", "plain_text": text[0]}], cats, [], rejected_surfaces=["মেধা"])
    assert not any(c["surface_form"].startswith("মেধা") for c in found)


def test_repair_restores_a_renamed_entity_returns_mislinks_and_bulk_rejected_names(world):
    from database import repair
    path, doc, prof, cats, river = world
    with db.get_connection(path) as c:
        # reproduce the 11 Dec state: names linked to the river, river renamed to one of them, the rest rejected in bulk
        ops.accept_candidates_by_surface(c, doc, "দেবব্রত", river)
        for cand in c.execute("SELECT candidate_id, passage_id, char_start, char_end, surface_form FROM entity_candidates WHERE surface_form='মেধা' LIMIT 1").fetchall():
            db.save_mention(c, entity_id=river, doc_id=doc, passage_id=cand["passage_id"], surface_form="মেধা", char_start=cand["char_start"], char_end=cand["char_end"])
            c.execute("UPDATE entity_candidates SET review_status='accepted' WHERE candidate_id=?", (cand["candidate_id"],))
        cand = c.execute("SELECT passage_id, char_start, char_end FROM entity_candidates WHERE surface_form='মেধার'").fetchone()
        db.save_mention(c, entity_id=river, doc_id=doc, passage_id=cand["passage_id"], surface_form="মেধার", char_start=cand["char_start"], char_end=cand["char_end"])
        ops.make_canonical(c, river, "দেবব্রত")
        ops.reject_group(c, doc, "মেধা")
        p0 = repair.plan(c)
        assert [r["original"] for r in p0["renamed"]] == ["ইছামতী"]
        assert p0["mislinks"] and set(p0["mislinks"][0]["forms"]) >= {"মেধা", "দেবব্রত"}
        assert any(r["surface_form"] == "মেধা" for r in p0["rejected"])   # partly accepted, partly rejected
        done = repair.apply(c, p0)
        assert done["renamed"] == 1 and done["returned"] >= 3
        assert c.execute("SELECT canonical_name FROM entities WHERE entity_id=?", (river,)).fetchone()[0] == "ইছামতী"
        assert c.execute("SELECT COUNT(*) FROM mentions WHERE entity_id=? AND deleted_at IS NULL", (river,)).fetchone()[0] == 0
        assert c.execute("SELECT COUNT(*) FROM entity_candidates WHERE surface_form='মেধা' AND review_status='pending'").fetchone()[0] == 3
        assert repair.is_clean(repair.plan(c))


def test_repair_leaves_deliberate_rejections_and_clean_data_alone(world):
    from database import repair
    path, doc, prof, cats, river = world
    with db.get_connection(path) as c:
        c.execute("UPDATE entity_candidates SET recognition_method='dictionary' WHERE surface_form='দেবব্রত'")
        ops.reject_group(c, doc, "দেবব্রত")
        assert repair.is_clean(repair.plan(c))


def test_dashboard_offers_the_repair_and_runs_it(world):
    path, doc, prof, cats, river = world
    with db.get_connection(path) as c:
        ops.accept_candidates_by_surface(c, doc, "মেধা", river)
        ops.accept_candidates_by_surface(c, doc, "দেবব্রত", river)
        ops.accept_candidates_by_surface(c, doc, "মেধার", river)
    at = _app(path, "Dashboard")
    assert any("review mistakes" in w.value for w in at.warning)
    next(cb for cb in at.checkbox if cb.key == "health_repair_ok").check()
    at.run()
    next(b for b in at.button if b.key == "health_repair").click()
    at.run()
    assert [e.value for e in at.exception] == []
    assert any("Repaired" in s.value for s in at.success)
    with db.get_connection(path) as c:
        assert c.execute("SELECT COUNT(*) FROM mentions WHERE deleted_at IS NULL").fetchone()[0] == 0


def test_deleted_projects_are_not_offered_or_counted(world):
    path, *_ = world
    with db.get_connection(path) as c:
        pid = db.create_project(c, "Old", "")
        c.execute("UPDATE projects SET deleted_at=? WHERE project_id=?", (db.utc_now(), pid))
        assert pid not in [p["project_id"] for p in db.get_projects(c)]
        assert pid in [p["project_id"] for p in db.get_projects(c, include_deleted=True)]


def test_manual_annotation_can_save_the_second_occurrence_to_a_new_entity(world):
    path, doc, prof, cats, river = world
    at = _app(path, "Manual Annotation")
    next(t for t in at.text_input if t.key == "manual_find").input("মেধা হাসল")
    at.run()
    pid = next(s for s in at.selectbox if s.key == "manual_passage").value
    next(t for t in at.text_input if t.key == f"manual_surface_{pid}").input("মেধা")
    at.run()
    occ = next(r for r in at.radio if r.key.startswith(f"manual_occ_{pid}"))
    assert len(occ.options) == 2                      # মেধা হাসল … মেধার সঙ্গে
    occ.set_value(2)
    at.run()
    mode = next(r for r in at.radio if r.key.startswith(f"manual_mode_{pid}"))
    assert mode.value == "New entity"
    next(b for b in at.button if b.key == f"manual_save_{pid}").click()
    at.run()
    assert [e.value for e in at.exception] == []
    with db.get_connection(path) as c:
        e = c.execute("SELECT entity_id FROM entities WHERE canonical_name='মেধা'").fetchone()
        m = c.execute("SELECT m.char_start, p.plain_text FROM mentions m JOIN passages p ON p.passage_id=m.passage_id WHERE entity_id=?", (e[0],)).fetchall()
        assert len(m) == 1 and m[0]["char_start"] == m[0]["plain_text"].index("মেধার")   # the second occurrence
