"""Spatial analysis: only places, point/line/area kinds, shapes from OpenStreetMap (network mocked)."""
import json
from pathlib import Path

import pytest

from database import db, entity_ops as ops
from modules import parser, spatial
from ui import spatial_view

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("cat,kind", [("River or hydrological feature", "LineString"), ("Settlement (village / town)", "Polygon"),
                                      ("Administrative region", "Polygon"), ("Ghat / crossing / route", "LineString"),
                                      ("Place", "Point"), ("Building / built structure", "Point"), ("Country", "Polygon")])
def test_default_kind(cat, kind):
    assert spatial.default_kind(cat) == kind


def test_only_places_are_places():
    assert spatial.is_place("Place") and spatial.is_place("River or hydrological feature") and spatial.is_place("Settlement (village / town)")
    assert not spatial.is_place("Person") and not spatial.is_place("Fish") and not spatial.is_place("Kinship term")


def test_simplify_and_centroid():
    line = {"type": "LineString", "coordinates": [[88 + i / 1000, 22 + i / 1000] for i in range(5000)]}
    small = spatial.simplify(line, max_points=500)
    assert len(small["coordinates"]) <= 501 and small["coordinates"][0] == line["coordinates"][0] and small["coordinates"][-1] == line["coordinates"][-1]
    lat, lon = spatial.centroid({"type": "Polygon", "coordinates": [[[88, 22], [89, 22], [89, 23], [88, 23]]]})
    assert (lat, lon) == (22.5, 88.5)


def test_osm_shape_by_relation_then_by_name():
    calls = []
    def fetch(url, params):
        calls.append((url, params))
        return {"features": [{"geometry": {"type": "LineString", "coordinates": [[88.9, 22.6], [88.8, 22.9]]}}]}
    got = spatial.osm_shape(osm_relation="123", fetch=fetch)
    assert calls[-1][0].endswith("/lookup") and calls[-1][1]["osm_ids"] == "R123" and "relation 123" in got["source"]
    spatial.osm_shape(name="ইছামতী", fetch=fetch)
    assert calls[-1][0].endswith("/search") and calls[-1][1]["q"] == "ইছামতী" and calls[-1][1]["countrycodes"] == "in,bd"


@pytest.fixture()
def world(tmp_path):
    path = tmp_path / "textencode.db"
    db.init_db(path)
    src = "# নদী\n\nইছামতী নদী, বনগাঁ শহর, রাম মাঝি, ঘাট।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="নদী", original_filename="n.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cats = {r["name"]: r["category_id"] for r in db.get_categories(c, prof)}
        para = next(p for p in db.get_passages(c, doc) if p["passage_type"] == "paragraph")
        text = para["plain_text"]
        ids = {}
        for name, cat in (("ইছামতী", "River or hydrological feature"), ("বনগাঁ", "Place"), ("রাম", "Person")):
            eid = ops.create_entity(c, prof, name, cats[cat])
            i = text.index(name)
            db.save_mention(c, entity_id=eid, doc_id=doc, passage_id=para["passage_id"], surface_form=name, char_start=i, char_end=i + len(name))
            ids[name] = eid
        db.init_external_authorities(c)
        auth = c.execute("SELECT authority_id FROM external_authorities WHERE namespace='wikidata'").fetchone()[0]
        db.add_entity_identifier(c, ids["ইছামতী"], auth, "Q1", "http://www.wikidata.org/entity/Q1", "ইছামতী")
    return path, doc, prof, ids


def test_place_rows_exclude_people(world):
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        rows = spatial_view.place_rows(c, prof, [doc])
    assert {r["canonical_name"] for r in rows} == {"ইছামতী", "বনগাঁ"}
    assert {r["canonical_name"]: r["kind"] for r in rows} == {"ইছামতী": "LineString", "বনগাঁ": "Point"}


def test_fetch_for_river_takes_point_from_wikidata_and_line_from_osm(world):
    path, doc, prof, ids = world
    wd = lambda qid: {"latitude": 22.6, "longitude": 88.9, "osm_relation": "456"}
    seen = []
    def osm(url, params):
        seen.append(params)
        return {"features": [{"geometry": {"type": "MultiLineString", "coordinates": [[[88.9, 22.6], [88.8, 22.9]], [[88.7, 23.0], [88.6, 23.1]]]}}]}
    with db.get_connection(path) as c:
        row = next(r for r in spatial_view.place_rows(c, prof, [doc]) if r["canonical_name"] == "ইছামতী")
        assert spatial.fetch_for(c, row, wd_fetch=wd, osm_fetch=osm, pause=0) == "shape"
        e = c.execute("SELECT latitude, longitude, geometry_type, geometry_json, coordinate_source FROM entities WHERE entity_id=?", (ids["ইছামতী"],)).fetchone()
    assert seen[0]["osm_ids"] == "R456"
    assert e["geometry_type"] == "MultiLineString" and json.loads(e["geometry_json"])["type"] == "MultiLineString"
    assert (e["latitude"], e["longitude"]) == (22.6, 88.9) and "Wikidata Q1" in e["coordinate_source"]


def test_existing_coordinates_are_never_overwritten(world):
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        c.execute("UPDATE entities SET latitude=1.5, longitude=2.5, coordinate_source='researcher' WHERE entity_id=?", (ids["ইছামতী"],))
        row = next(r for r in spatial_view.place_rows(c, prof, [doc]) if r["canonical_name"] == "ইছামতী")
        spatial.fetch_for(c, row, wd_fetch=lambda q: {"latitude": 22.6, "longitude": 88.9, "osm_relation": None},
                          osm_fetch=lambda u, p: {"features": [{"geometry": {"type": "LineString", "coordinates": [[88, 22], [89, 23]]}}]}, pause=0)
        e = c.execute("SELECT latitude, longitude, coordinate_source FROM entities WHERE entity_id=?", (ids["ইছামতী"],)).fetchone()
    assert (e["latitude"], e["longitude"], e["coordinate_source"]) == (1.5, 2.5, "researcher")


def test_point_place_without_wikidata_is_found_by_name(world):
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        row = next(r for r in spatial_view.place_rows(c, prof, [doc]) if r["canonical_name"] == "বনগাঁ")
        got = spatial.fetch_for(c, row, wd_fetch=lambda q: None, pause=0,
                                osm_fetch=lambda u, p: {"features": [{"geometry": {"type": "Point", "coordinates": [88.82, 23.04]}}]})
        e = c.execute("SELECT latitude, longitude FROM entities WHERE entity_id=?", (ids["বনগাঁ"],)).fetchone()
    assert got == "point" and (e["latitude"], e["longitude"]) == (23.04, 88.82)


WRAPPER = '''
import sys, pathlib, streamlit as st
sys.path.insert(0, r"{root}")
from database import db
db.DB_PATH = pathlib.Path(r"{db}")
st.session_state["_settings_loaded"] = True
st.session_state["language"] = "{lang}"
_pages = []
st.Page = lambda fn, title=None, **kw: _pages.append((title, fn))
class _Nav:
    def run(self):
        dict(_pages)["{page}"]()
st.navigation = lambda *a, **k: _Nav()
exec(compile(open(r"{app}", encoding="utf-8").read(), "app.py", "exec"))
'''


@pytest.mark.parametrize("lang,page", [("en", "Spatial Analysis"), ("bn", "স্থানিক বিশ্লেষণ")])
def test_spatial_page_draws_shapes(world, lang, page):
    from streamlit.testing.v1 import AppTest
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        spatial.save_shape(c, ids["ইছামতী"], {"type": "LineString", "coordinates": [[88.9, 22.6], [88.8, 22.9]]}, "test")
        spatial.save_point(c, ids["বনগাঁ"], 23.04, 88.82, "test")
    at = AppTest.from_string(WRAPPER.format(root=ROOT, db=path, app=ROOT / "app.py", lang=lang, page=page), default_timeout=90)
    at.run()
    assert not at.exception, at.exception
    deck = at.get("deck_gl_json_chart")[0].proto
    spec = json.loads(deck.json)
    layer_ids = {layer["id"] for layer in spec["layers"]}
    assert {"lines", "points"} <= layer_ids
    names = json.dumps(spec, ensure_ascii=False)
    assert "রাম" not in names                                   # people are never drawn


def test_kind_choice_is_kept_beside_the_database(world):
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        assert spatial.set_kind(c, ids["ইছামতী"], "Point")
        rows = {r["canonical_name"]: r["kind"] for r in spatial_view.place_rows(c, prof, [doc])}
    assert rows["ইছামতী"] == "Point"
    assert (path.parent / spatial.KINDS_FILE).exists()


@pytest.mark.parametrize("name,kind", [("ইছামতী নদী", "LineString"), ("চরপাড়া", "Polygon"), ("বনগাঁ", "Point"), ("নূরপুর", "Polygon"),
                                       ("যশোর রোড", "LineString"), ("ভাজনঘাট", "Point")])
def test_plain_place_kind_from_name(name, kind):
    assert spatial.default_kind("Place", name) == kind


def test_name_ending_does_not_override_a_specific_category():
    assert spatial.default_kind("Building / built structure", "চরপাড়া") == "Point"
