"""Lexicon: Wikidata seed (simulated network), text proposals, import, recognition and review."""
from pathlib import Path

import pytest

from database import db, entity_ops as ops, lexicon
from modules import lexicon_text, lexicon_wikidata as wd, parser
from modules.bengali_nlp import extract_candidates

APP = Path(__file__).resolve().parent.parent / "app.py"
WRAPPER = open(Path(__file__).with_name("test_review_safety_and_repair.py"), encoding="utf-8").read().split("WRAPPER = '''")[1].split("'''")[0]

LABELS = {"Q5113": "Aves", "Q127282": "Actinopterygii", "Q25371": "something else", "Q668": "India", "Q902": "Bangladesh"}
SPARQL = {"results": {"bindings": [
    {"item": {"value": "http://www.wikidata.org/entity/Q25221"}, "bnLabel": {"value": "দোয়েল"}, "sciName": {"value": "Copsychus saularis"},
     "alts": {"value": "দইয়াল, দোয়েল পাখি"}},
    {"item": {"value": "http://www.wikidata.org/entity/Q1"}, "bnTitle": {"value": "কই (মাছ)"}, "sciName": {"value": "Anabas testudineus"}},
    {"item": {"value": "http://www.wikidata.org/entity/Q2"}},
]}}


def fake_get(url, params, timeout=30):
    if params.get("action") == "wbgetentities":
        q = params["ids"]
        return {"entities": {q: {"labels": {"en": {"value": LABELS.get(q, "x")}}}}}
    if params.get("action") == "wbsearchentities":
        return {"search": [{"id": "Q999", "label": params["search"]}]} if params["search"] == "Chondrichthyes" else {"search": []}
    fake_get.queries.append(params["query"])
    return SPARQL


fake_get.queries = []


def test_parse_results_strips_disambiguation_and_collects_variants():
    rows = wd.parse_results(SPARQL)
    assert rows[0] == {"term": "দোয়েল", "variants": "দইয়াল, দোয়েল পাখি", "scientific_name": "Copsychus saularis", "wikidata_id": "Q25221"}
    assert rows[1]["term"] == "কই" and rows[1]["wikidata_id"] == "Q1"
    assert len(rows) == 2                                   # an item without any Bengali name is skipped


def test_ids_are_checked_and_corrected_by_name(monkeypatch):
    monkeypatch.setattr(wd, "_get", fake_get)
    out = wd.verify_ids([("Q5113", "Aves"), ("Q25371", "Chondrichthyes")])
    assert out[0] == ("Q5113", "Aves", "checked")
    assert out[1][0] == "Q999" and "corrected" in out[1][2]
    with pytest.raises(wd.WikidataError):
        wd.verify_ids([("Q1", "Nonexistentia")])


def test_queries_use_the_right_strategy():
    birds = wd.query_for(wd.PRESETS["Birds"], [("Q5113", "Aves")])
    plants = wd.query_for(wd.PRESETS["Plants"], [("Q756", "Plantae")])
    places = wd.query_for(wd.PRESETS["Settlements in India & Bangladesh"], [("Q486972", "human settlement")], [("Q668", "India")])
    assert "wdt:P171* ?root" in birds and "optimizer" not in birds
    assert 'hint:Query hint:optimizer "None"' in plants and "bn.wikipedia.org" in plants
    assert "wdt:P17 ?country" in places and "wd:Q668" in places


def test_download_end_to_end_with_simulated_wikidata(monkeypatch):
    monkeypatch.setattr(wd, "_get", fake_get)
    rows, query, roots = wd.download("Birds")
    assert [r["term"] for r in rows] == ["দোয়েল", "কই"] and roots[0][0] == "Q5113" and "Q5113" in query


@pytest.fixture()
def world(tmp_path):
    path = tmp_path / "t.db"
    db.init_db(path)
    src = "# ক\n\nদোয়েলের শিস। আমরা কই মাছ খেলাম। সোঁদালি গাছের তলায় বসলাম। সোঁদালি গাছ ফুলে ভরা।\n\nমেধা বলল, দোয়েল ডাকছে।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="T", original_filename="t.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cats = {r["name"]: r["category_id"] for r in db.get_categories(c, prof)}
    return path, doc, prof, cats


def test_entries_keep_provenance_dedupe_and_round_trip(world):
    path, doc, prof, cats = world
    with db.get_connection(path) as c:
        assert lexicon.add_entries(c, prof, cats["Animal"], wd.parse_results(SPARQL), "wikidata", "test") == (2, 0)
        assert lexicon.add_entries(c, prof, cats["Animal"], wd.parse_results(SPARQL), "wikidata", "test") == (0, 2)
        e = lexicon.lookup(c, prof, "দইয়াল")                # found through a variant
        assert e["term"] == "দোয়েল" and e["wikidata_id"] == "Q25221" and e["source"] == "wikidata"
        ids = [r["entry_id"] for r in lexicon.list_entries(c, prof)]
        lexicon.set_enabled(c, ids[:1], False)
        assert len(lexicon.active_lexicon(c, prof)) == 1
        csv_text = lexicon.export_csv(c, prof)
        back = lexicon.parse_import(csv_text.encode(), "x.csv")
        assert {r["term"] for r in back} == {"দোয়েল", "কই"}
        assert lexicon.delete_entries(c, ids) == 2


def test_import_plain_text_and_wdqs_csv():
    txt = "# comment\nরুই, রোহিত\nকাতলা\n".encode()
    assert lexicon.parse_import(txt, "fish.txt") == [{"term": "রুই", "variants": "রোহিত"}, {"term": "কাতলা", "variants": ""}]
    wdqs = "item,bnLabel,bnTitle,sciName,alts\nhttp://www.wikidata.org/entity/Q5,শালিক,,Acridotheres tristis,গো-শালিক\n".encode()
    r = lexicon.parse_import(wdqs.replace(b"bnLabel", b"bn"), "query.csv")[0]
    assert r["term"] == "শালিক" and r["wikidata_id"] == "Q5"


def test_recognition_uses_the_lexicon_in_any_form_and_respects_entities_and_grammar():
    lex = [{"term": "দোয়েল", "variants": "দইয়াল", "category_id": 20, "group_label": "Birds", "source": "wikidata"},
           {"term": "আম", "variants": "", "category_id": 2, "source": "text"},
           {"term": "মেধা", "variants": "", "category_id": 2, "source": "wikidata"}]
    text = "দোয়েলের শিস, দইয়াল ডাকে। আমরা আমগাছে উঠলাম। মেধা বলল।"
    found = extract_candidates([{"doc_id": "D", "passage_id": "P", "plain_text": text}], {"person": 1, "other": 9},
                               [{"canonical_name": "মেধা", "category_id": 1, "alt_names": None}], lexicon=lex)
    got = [(c["surface_form"], c["recognition_method"]) for c in found]
    assert ("দোয়েল", "lexicon") in got and ("দইয়াল", "lexicon") in got and ("আম", "lexicon") in got
    assert ("মেধা", "dictionary") in got                    # an entity name wins over a lexicon word
    assert not any(s.startswith("আমরা") for s, _ in got)
    for c in found:
        assert text[c["char_start"]:c["char_end"]] == c["surface_form"]


def test_text_proposals(world):
    path, doc, prof, cats = world
    with db.get_connection(path) as c:
        rows = {r["term"]: r for r in lexicon_text.propose([dict(p) for p in db.get_passages(c, doc)])}
    assert rows["সোঁদালি"]["cls"] == "plant" and rows["সোঁদালি"]["count"] == 2 and rows["সোঁদালি"]["share"] == 1.0
    assert rows["কই"]["cls"] == "fish"
    assert "আমরা" not in rows


def _app(path, page):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_string(WRAPPER.format(root=APP.parent, db=path, app=APP, page=page), default_timeout=90)
    at.session_state["ai_review_view"] = "Review by word (recommended)"
    at.run()
    assert [e.value for e in at.exception] == []
    return at


def test_lexicon_page_seeds_from_wikidata_into_a_new_bird_category(world, monkeypatch):
    path, doc, prof, cats = world
    monkeypatch.setattr(wd, "_get", fake_get)
    at = _app(path, "Lexicon")
    next(b for b in at.button if b.key == "wd_go_Birds").click()
    at.run()
    assert [e.value for e in at.exception] == []
    assert any("Received 2" in s.value for s in at.success)
    next(b for b in at.button if b.key == "wd_save_Birds").click()
    at.run()
    with db.get_connection(path) as c:
        bird = c.execute("SELECT category_id, parent_id FROM entity_categories WHERE name='Bird'").fetchone()
        assert bird and bird["parent_id"] == cats["Animal"]
        assert {r["term"] for r in lexicon.list_entries(c, prof)} == {"দোয়েল", "কই"}
        assert lexicon.downloads(c, prof)[0]["rows_saved"] == 2


def test_lexicon_page_adds_ticked_words_from_texts(world):
    path, doc, prof, cats = world
    at = _app(path, "Lexicon")
    next(b for b in at.button if b.key == "lt_add").click()
    at.run()
    with db.get_connection(path) as c:
        terms = {r["term"]: r["category_name"] for r in lexicon.list_entries(c, prof)}
    assert terms.get("সোঁদালি") == "Plant" and terms.get("কই") == "Fish"


def test_recognition_run_and_create_entity_record_the_wikidata_identifier(world, monkeypatch):
    path, doc, prof, cats = world
    with db.get_connection(path) as c:
        lexicon.add_entries(c, prof, cats["Animal"], wd.parse_results(SPARQL), "wikidata", "test")
    at = _app(path, "Candidate Review")
    next(b for b in at.button if b.label == "Run Entity Recognition").click()
    at.run()
    with db.get_connection(path) as c:
        assert c.execute("SELECT COUNT(*) FROM entity_candidates WHERE recognition_method='lexicon' AND surface_form='দোয়েল'").fetchone()[0] == 2
    at = _app(path, "Candidate Review")
    next(s for s in at.selectbox if s.key == f"grp_word_{doc}").set_value("দোয়েল")
    at.run()
    next(b for b in at.button if b.key == f"grp_apply_{doc}_দোয়েল").click()
    at.run()
    assert [e.value for e in at.exception] == []
    with db.get_connection(path) as c:
        e = c.execute("SELECT entity_id, description FROM entities WHERE canonical_name='দোয়েল'").fetchone()
        assert "Copsychus saularis" in e["description"]
        assert c.execute("SELECT external_identifier FROM entity_identifiers WHERE entity_id=?", (e["entity_id"],)).fetchone()[0] == "Q25221"
        assert c.execute("SELECT COUNT(*) FROM mentions WHERE entity_id=?", (e["entity_id"],)).fetchone()[0] == 2
