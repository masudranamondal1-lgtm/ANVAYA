"""Wikidata look-ups for Candidate Review: query, parsing, cache, privacy, and the review card (network mocked)."""
import json
from pathlib import Path

import pytest

from database import db, entity_ops as ops
from modules import parser, wikidata_lookup as wl

ROOT = Path(__file__).resolve().parent.parent


def _b(form, qid, bn="", en="", desc="", typ="", coord="", links=5):
    row = {"form": {"value": form}, "item": {"value": f"http://www.wikidata.org/entity/{qid}"}, "links": {"value": str(links)}}
    if bn: row["labelBn"] = {"value": bn}
    if en: row["labelEn"] = {"value": en}
    if desc: row["descEn"] = {"value": desc}
    if typ: row["typeLabel"] = {"value": typ}
    if coord: row["coord"] = {"value": coord}
    return row


FAKE = {"results": {"bindings": [
    _b("ইছামতী", "Q1", "ইছামতী", "Ichamati River", "river in India and Bangladesh", "river", "Point(88.9 22.6)", 20),
    _b("ইছামতী", "Q1", "ইছামতী", "Ichamati River", "river in India and Bangladesh", "watercourse", "Point(88.9 22.6)", 20),
    _b("ইছামতী", "Q9", "ইছামতী", "Ichamati", "Wikimedia disambiguation page", "Wikimedia disambiguation page", "", 1),
    _b("নীলকুঠি", "Q2", "নীলকুঠি", "Neelkuthi", "village in West Bengal", "village", "Point(88.7 22.9)", 2),
    _b("দোয়েল", "Q3", "দোয়েল", "Oriental magpie-robin", "species of bird", "taxon", "", 60),
]}}


def test_forms_query_and_parse():
    assert wl.forms_for("নীলকুঠির") == ["নীলকুঠির", "নীলকুঠি"]
    q = wl.build_query(["ইছামতী", 'a"b'])
    assert '"ইছামতী"@bn' in q and '"a\\"b"@bn' in q and "VALUES ?form" in q
    found = wl.parse(FAKE)
    assert [i["qid"] for i in found["ইছামতী"]] == ["Q1"]                 # disambiguation page dropped
    assert set(found["ইছামতী"][0]["types"]) == {"river", "watercourse"}    # types merged
    assert found["ইছামতী"][0]["category_key"] == "River"
    assert found["নীলকুঠি"][0]["category_key"] == "Place"
    assert found["দোয়েল"][0]["category_key"] == "Animal"


@pytest.mark.parametrize("types,desc,key", [(["human"], "", "Person"), (["human settlement"], "", "Place"),
                                            (["power station"], "power plant in India", None), ([], "village in Nadia district", "Place"),
                                            (["taxon"], "species of flowering plant", "Plant")])
def test_classify(types, desc, key):
    assert wl.classify(types, desc) == key


def test_lookup_sends_only_words_caches_and_never_repeats(tmp_path):
    sent = []
    def fetch(query):
        sent.append(query)
        return FAKE
    db_path = tmp_path / "textencode.db"
    out = wl.lookup(["নীলকুঠির", "ইছামতী", "অচেনা"], db_path=db_path, fetch=fetch)
    assert len(sent) == 1
    assert out["নীলকুঠির"]["form"] == "নীলকুঠি" and out["নীলকুঠির"]["items"][0]["qid"] == "Q2"
    assert out["অচেনা"]["items"] == []                                    # not found is cached too
    assert (tmp_path / "anvaya_wikidata_cache.json").is_file()
    wl.lookup(["ইছামতী", "অচেনা"], db_path=db_path, fetch=fetch)
    assert len(sent) == 1                                                  # nothing looked up twice
    assert "plain_text" not in sent[0] and "।" not in sent[0]             # words only, no sentences


def test_failed_lookup_changes_nothing(tmp_path):
    def fetch(query):
        raise wl.LookupError_("offline")
    with pytest.raises(wl.LookupError_):
        wl.lookup(["ইছামতী"], db_path=tmp_path / "t.db", fetch=fetch)
    assert not (tmp_path / "anvaya_wikidata_cache.json").exists()


WRAPPER = '''
import sys, pathlib, json, streamlit as st
sys.path.insert(0, r"{root}")
from database import db
db.DB_PATH = pathlib.Path(r"{db}")
from modules import wikidata_lookup
_FAKE = json.loads(r"""{fake}""")
_CALLS = pathlib.Path(r"{calls}")
def _fake_fetch(query):
    _CALLS.write_text(_CALLS.read_text(encoding="utf-8") + "x" if _CALLS.exists() else "x", encoding="utf-8")
    return _FAKE
wikidata_lookup._fetch = _fake_fetch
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
    src = "# নদী\n\nইছামতী নদী শান্ত। নীলকুঠির মাঠ।\n\nইছামতী বয়ে চলে।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="নদী", original_filename="n.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cats = {r["name"]: r["category_id"] for r in db.get_categories(c, prof)}
        rows = []
        for p in db.get_passages(c, doc):
            text = p["plain_text"] or ""
            for word, cat in (("ইছামতী", "River or hydrological feature"), ("নীলকুঠির", "Place")):
                i = text.find(word)
                while i >= 0:
                    rows.append({"doc_id": doc, "passage_id": p["passage_id"], "surface_form": word, "char_start": i, "char_end": i + len(word),
                                 "suggested_category_id": cats[cat], "confidence_score": 0.9, "recognition_method": "named_place",
                                 "contextual_evidence": "", "created_at": db.utc_now()})
                    i = text.find(word, i + 1)
        db.bulk_save_candidates(c, rows)
    return path, doc, tmp_path / "calls.txt"


def _app(world, **state):
    from streamlit.testing.v1 import AppTest
    path, doc, calls = world
    state.setdefault("ai_review_view", "Review by word (recommended)")
    at = AppTest.from_string(WRAPPER.format(root=ROOT, db=path, app=ROOT / "app.py", fake=json.dumps(FAKE, ensure_ascii=False), calls=calls),
                             default_timeout=90)
    for k, v in state.items():
        at.session_state[k] = v
    at.run()
    assert not at.exception, at.exception
    return at


def test_lookup_is_off_by_default_when_recognition_runs(world):
    path, doc, calls = world
    at = _app(world)
    next(b for b in at.button if b.key == "run_ai_recognition_v2").click()
    at.run()
    assert not calls.exists()                       # nothing sent to Wikidata


def test_lookup_button_then_accept_records_identifier_and_coordinates(world):
    path, doc, calls = world
    at = _app(world)
    next(b for b in at.button if b.key == f"wd_lookup_{doc}").click()
    at.run()
    assert calls.read_text() == "x"
    at.selectbox(key=f"grp_word_{doc}").set_value("ইছামতী")
    at.run()
    assert at.radio(key=f"grp_wd_{doc}_ইছামতী").value == "Q1"      # agrees with River: preselected
    at.button(key=f"grp_apply_{doc}_ইছামতী").click()
    at.run()
    assert not at.exception, at.exception
    with db.get_connection(path) as c:
        e = c.execute("SELECT entity_id, latitude, longitude, coordinate_source FROM entities WHERE canonical_name='ইছামতী'").fetchone()
        ids = c.execute("SELECT external_identifier FROM entity_identifiers WHERE entity_id=?", (e["entity_id"],)).fetchall()
        linked = c.execute("SELECT COUNT(*) FROM mentions WHERE entity_id=?", (e["entity_id"],)).fetchone()[0]
    assert [r[0] for r in ids] == ["Q1"] and (round(e["latitude"], 1), round(e["longitude"], 1)) == (22.6, 88.9)
    assert "Wikidata Q1" in e["coordinate_source"] and linked == 2


def test_rejecting_never_records_wikidata(world):
    path, doc, calls = world
    at = _app(world)
    next(b for b in at.button if b.key == f"wd_lookup_{doc}").click()
    at.run()
    at.selectbox(key=f"grp_word_{doc}").set_value("ইছামতী")
    at.run()
    next(r for r in at.radio if r.key.startswith(f"grp_dec_{doc}_ইছামতী")).set_value("Reject (not an entity)")
    at.run()
    at.button(key=f"grp_apply_{doc}_ইছামতী").click()
    at.run()
    with db.get_connection(path) as c:
        assert c.execute("SELECT COUNT(*) FROM entity_candidates WHERE surface_form='ইছামতী' AND review_status='rejected'").fetchone()[0] == 2
        assert c.execute("SELECT COUNT(*) FROM entity_identifiers").fetchone()[0] == 0
        assert c.execute("SELECT COUNT(*) FROM entities").fetchone()[0] == 0


def test_bulk_accept_needs_confirmation_and_links_stems(world):
    path, doc, calls = world
    at = _app(world)
    next(b for b in at.button if b.key == f"wd_lookup_{doc}").click()
    at.run()
    go = at.button(key=f"wd_bulk_go_{doc}")
    assert go.disabled
    at.checkbox(key=f"wd_bulk_ok_{doc}").check()
    at.run()
    at.button(key=f"wd_bulk_go_{doc}").click()
    at.run()
    assert not at.exception, at.exception
    with db.get_connection(path) as c:
        names = {r[0] for r in c.execute("SELECT canonical_name FROM entities")}
        m = c.execute("SELECT surface_form FROM mentions WHERE surface_form LIKE 'নীলকুঠি%'").fetchall()
        pending = c.execute("SELECT COUNT(*) FROM entity_candidates WHERE review_status='pending'").fetchone()[0]
        ids = {r[0] for r in c.execute("SELECT external_identifier FROM entity_identifiers")}
    assert names == {"ইছামতী", "নীলকুঠি"} and [r[0] for r in m] == ["নীলকুঠি"]   # the case ending is left out
    assert pending == 0 and ids == {"Q1", "Q2"}
