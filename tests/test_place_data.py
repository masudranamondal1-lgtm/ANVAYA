"""Place data from Wikidata (simulated API in the real response format)."""
import json
from pathlib import Path

import pytest
from lxml import etree

from database import db, entity_ops as ops
from modules import exporter, parser, place_data as pd_

APP = Path(__file__).resolve().parent.parent / "app.py"
WRAPPER = open(Path(__file__).with_name("test_review_safety_and_repair.py"), encoding="utf-8").read().split("WRAPPER = '''")[1].split("'''")[0]


def item(qid, bn=None, en=None, claims=None, desc_en=None, aliases_bn=(), sitelinks=None):
    return {"id": qid, "labels": {**({"bn": {"value": bn}} if bn else {}), **({"en": {"value": en}} if en else {})},
            "descriptions": {"en": {"value": desc_en}} if desc_en else {},
            "aliases": {"bn": [{"value": a} for a in aliases_bn]} if aliases_bn else {},
            "claims": claims or {}, "sitelinks": sitelinks or {}}


def ref(q, rank="normal"):
    return {"rank": rank, "mainsnak": {"datavalue": {"value": {"id": q}}}}


def val(v, rank="normal"):
    return {"rank": rank, "mainsnak": {"datavalue": {"value": v}}}


ITEMS = {
    "Q1001": item("Q1001", "মাজদিয়া", "Majdia", desc_en="town in Nadia district", aliases_bn=["মাজদিয়া বাজার"],
                  claims={"P31": [ref("Q3")], "P17": [ref("Q668")], "P131": [ref("Q100")],
                          "P625": [val({"latitude": 23.4, "longitude": 88.7}, "deprecated"), val({"latitude": 23.41, "longitude": 88.71})],
                          "P1082": [val({"amount": "+12345"})], "P1566": [val("1263999")]},
                  sitelinks={"bnwiki": {"title": "মাজদিয়া"}, "enwiki": {"title": "Majdia"}}),
    "Q1002": item("Q1002", "মাজদিয়া", "Majdia (film)", desc_en="2001 film", claims={"P31": [ref("Q11424")]}),
    "Q3": item("Q3", "শহর", "town"), "Q11424": item("Q11424", None, "film"),
    "Q100": item("Q100", "কৃষ্ণগঞ্জ ব্লক", "Krishnaganj", claims={"P131": [ref("Q101")]}),
    "Q101": item("Q101", "নদিয়া জেলা", "Nadia district", claims={"P131": [ref("Q1356")]}),
    "Q1356": item("Q1356", "পশ্চিমবঙ্গ", "West Bengal", claims={"P131": [ref("Q668")]}),
    "Q668": item("Q668", "ভারত", "India"),
}
CALLS = []


def fake_api(params, timeout=25):
    CALLS.append(params["action"])
    if params["action"] == "wbsearchentities":
        hits = [{"id": "Q1002"}, {"id": "Q1001"}] if params["search"] == "মাজদিয়া" else []
        return {"search": hits}
    ids = params["ids"].split("|")
    return {"entities": {i: ITEMS.get(i, {"id": i, "missing": ""}) for i in ids}}


def test_search_ranks_the_real_place_first(monkeypatch):
    monkeypatch.setattr(pd_, "_api", fake_api)
    res = pd_.search("মাজদিয়া")
    assert [r["qid"] for r in res] == ["Q1001", "Q1002"]     # coordinates + India beat the film
    assert res[0]["latitude"] == 23.41                       # the deprecated statement (listed first) is ignored
    assert "town" in pd_.describe(res[0]) or "শহর" in pd_.describe(res[0])


def test_fetch_builds_the_administrative_chain(monkeypatch):
    monkeypatch.setattr(pd_, "_api", fake_api)
    d = pd_.fetch("Q1001")
    assert [c["label"] for c in d["admin_chain"]] == ["কৃষ্ণগঞ্জ ব্লক", "নদিয়া জেলা", "পশ্চিমবঙ্গ", "ভারত"]
    assert d["population"] == 12345 and d["geonames_id"] == "1263999" and d["wikipedia_bn"] == "মাজদিয়া"
    with pytest.raises(pd_.PlaceDataError):
        pd_.fetch("Q404")


@pytest.fixture()
def world(tmp_path):
    path = tmp_path / "t.db"
    db.init_db(path)
    src = "# ক\n\nমাজদিয়া থেকে এল। মাজদিয়ার হাটে গেলাম।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="T", original_filename="t.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cats = {r["name"]: r["category_id"] for r in db.get_categories(c, prof)}
        sub = db.save_category(c, profile_id=prof, name="Hamlet", description="", parent_id=cats["Place"])
        eid = ops.create_entity(c, prof, "মাজদিয়া", sub)
        p = [x for x in db.get_passages(c, doc) if x["passage_type"] == "paragraph"][0]
        db.save_mention(c, entity_id=eid, doc_id=doc, passage_id=p["passage_id"], surface_form="মাজদিয়া", char_start=0, char_end=8)
        ops.create_entity(c, prof, "মেধা", cats["Person"])
    return path, doc, prof, cats, eid


def test_place_entities_include_subcategories_and_exclude_people(world):
    path, doc, prof, cats, eid = world
    with db.get_connection(path) as c:
        rows = ops.place_entities(c, prof)
    assert [r["canonical_name"] for r in rows] == ["মাজদিয়া"] and rows[0]["category_name"] == "Hamlet"


def test_save_place_data_sets_identifier_coordinates_names_description_and_snapshot(world, monkeypatch):
    path, doc, prof, cats, eid = world
    monkeypatch.setattr(pd_, "_api", fake_api)
    data = pd_.fetch("Q1001")
    with db.get_connection(path) as c:
        done = ops.save_place_data(c, eid, data)
        e = c.execute("SELECT * FROM entities WHERE entity_id=?", (eid,)).fetchone()
        assert done == {"identifier": True, "coordinates": True, "names": 2, "description": True}
        assert (e["latitude"], e["longitude"], e["coordinate_source"]) == (23.41, 88.71, "Wikidata Q1001 (P625)")
        assert e["alt_names"] == "Majdia, মাজদিয়া বাজার" and "নদিয়া জেলা" in e["description"]
        assert [i["external_identifier"] for i in db.get_external_identifiers(c, eid)] == ["Q1001"]
        assert ops.get_external_data(c, eid)["admin_chain"][1]["label"] == "নদিয়া জেলা"
        # re-matching to another item replaces the identifier, never duplicates it
        ops.save_place_data(c, eid, {**data, "qid": "Q9", "uri": "http://www.wikidata.org/entity/Q9"}, set_coordinates=False, add_names=False)
        assert [i["external_identifier"] for i in db.get_external_identifiers(c, eid)] == ["Q9"]
        ops.clear_place_data(c, eid)
        assert ops.get_external_data(c, eid) is None


def test_exports_carry_place_data(world, monkeypatch):
    path, doc, prof, cats, eid = world
    monkeypatch.setattr(pd_, "_api", fake_api)
    with db.get_connection(path) as c:
        ops.save_place_data(c, eid, pd_.fetch("Q1001"))
        tei = etree.fromstring(exporter.generate_tei_xml(c, doc).encode())
        js = json.loads(exporter.generate_json_export(c))
    ns = {"t": "http://www.tei-c.org/ns/1.0"}
    place = tei.find(".//t:place", ns)
    assert place.find("t:location/t:geo", ns).text == "23.41 88.71"
    assert [r.text for r in place.findall("t:region", ns)] == ["পশ্চিমবঙ্গ", "নদিয়া জেলা", "কৃষ্ণগঞ্জ ব্লক"]
    assert place.find("t:country", ns).text == "ভারত"
    assert "Majdia" in [n.text for n in place.findall("t:placeName", ns)]           # comma-separated aliases now reach TEI
    ent = next(e for e in js["entities"] if e["entity_id"] == eid)
    assert ent["place_data"]["qid"] == "Q1001"


def _app(path, page="Entity Catalogue"):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_string(WRAPPER.format(root=APP.parent, db=path, app=APP, page=page), default_timeout=90)
    at.run()
    assert [e.value for e in at.exception] == []
    return at


def test_place_data_tab_search_confirm_and_store(world, monkeypatch):
    path, doc, prof, cats, eid = world
    monkeypatch.setattr(pd_, "_api", fake_api)
    at = _app(path)
    next(b for b in at.button if b.key == "pd_search").click()
    at.run()
    sel = next(r for r in at.radio if r.key == f"pd_sel_{eid}")
    assert sel.value == "Q1001"                                   # strong match preselected
    next(b for b in at.button if b.key == "pd_save").click()
    at.run()
    assert [e.value for e in at.exception] == []
    assert any("Saved Wikidata data for 1" in s.value for s in at.success)
    with db.get_connection(path) as c:
        assert c.execute("SELECT latitude FROM entities WHERE entity_id=?", (eid,)).fetchone()[0] == 23.41
    at = _app(path)
    assert any("কৃষ্ণগঞ্জ ব্লক › নদিয়া জেলা" in str(d.value.to_dict()) for d in at.dataframe)


def test_none_of_these_saves_nothing_and_known_ids_can_be_fetched(world, monkeypatch):
    path, doc, prof, cats, eid = world
    monkeypatch.setattr(pd_, "_api", fake_api)
    at = _app(path)
    next(b for b in at.button if b.key == "pd_search").click()
    at.run()
    next(r for r in at.radio if r.key == f"pd_sel_{eid}").set_value("none")
    at.run()
    assert next(b for b in at.button if b.key == "pd_save").disabled
    with db.get_connection(path) as c:
        db.init_external_authorities(c)
        auth = c.execute("SELECT authority_id FROM external_authorities WHERE namespace='wikidata'").fetchone()[0]
        db.add_entity_identifier(c, eid, auth, "Q1001", "http://www.wikidata.org/entity/Q1001", "মাজদিয়া")
    at = _app(path)
    next(b for b in at.button if b.key == "pd_fetch_known").click()
    at.run()
    with db.get_connection(path) as c:
        assert ops.get_external_data(c, eid)["qid"] == "Q1001"


def test_offline_errors_are_reported_not_crashing(world, monkeypatch):
    path, doc, prof, cats, eid = world
    def down(params, timeout=25):
        raise pd_.PlaceDataError("Wikidata could not be reached: offline")
    monkeypatch.setattr(pd_, "_api", down)
    at = _app(path)
    next(b for b in at.button if b.key == "pd_search").click()
    at.run()
    assert [e.value for e in at.exception] == []
    assert any("could not be reached" in e.value for e in at.error)
