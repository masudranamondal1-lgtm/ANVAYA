"""Location candidates, approval, several shapes per place, editing and separating namesakes (network mocked)."""
import json
import sqlite3
from pathlib import Path

import pytest

from database import db, entity_ops as ops
from modules import gazetteers, locations, parser, spatial
from ui import spatial_view

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def world(tmp_path):
    path = tmp_path / "textencode.db"
    db.init_db(path)
    src = "# নদী\n\nইছামতী নদী, বনগাঁ শহর, গোপালনগর।\n\nবনগাঁ হাট, বনগাঁ মহকুমা।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="নদী", original_filename="n.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cats = {r["name"]: r["category_id"] for r in db.get_categories(c, prof)}
        paras = [p for p in db.get_passages(c, doc) if p["passage_type"] == "paragraph"]
        ids = {}
        for name, cat in (("ইছামতী", "River or hydrological feature"), ("বনগাঁ", "Place"), ("গোপালনগর", "Place")):
            ids[name] = ops.create_entity(c, prof, name, cats[cat])
        mention_ids = []
        for p in paras:
            text = p["plain_text"]
            for name, eid in ids.items():
                start = 0
                while (i := text.find(name, start)) >= 0:
                    db.save_mention(c, entity_id=eid, doc_id=doc, passage_id=p["passage_id"], surface_form=name, char_start=i, char_end=i + len(name))
                    start = i + len(name)
        c.execute("UPDATE entities SET latitude = 23.03, longitude = 88.80 WHERE entity_id = ?", (ids["গোপালনগর"],))
    return path, doc, prof, ids


LINE = {"type": "LineString", "coordinates": [[88.9, 22.6], [88.8, 22.9]]}
AREA = {"type": "Polygon", "coordinates": [[[88.7, 23.0], [88.9, 23.0], [88.9, 23.1], [88.7, 23.1], [88.7, 23.0]]]}


# ------------------------------------------------------------------ geometry helpers

def test_check_accepts_every_vector_type_and_refuses_bad_ones():
    for g in (LINE, AREA, {"type": "MultiPoint", "coordinates": [[88, 22], [89, 23]]},
              {"type": "MultiLineString", "coordinates": [LINE["coordinates"]]}, {"type": "MultiPolygon", "coordinates": [AREA["coordinates"]]},
              {"type": "Point", "coordinates": [88.8, 23.0, 12.5]}):
        assert locations.check(g) is g
    with pytest.raises(ValueError, match="range"):
        locations.check({"type": "Point", "coordinates": [500000, 2500000]})
    with pytest.raises(ValueError, match="end where it starts"):
        locations.check({"type": "Polygon", "coordinates": [[[88, 22], [89, 22], [89, 23], [88, 23]]]})
    with pytest.raises(ValueError):
        locations.check({"type": "GeometryCollection", "geometries": []})


def test_parse_text_reads_lat_lon_wkt_and_geojson():
    assert locations.parse_text("23.04, 88.82") == {"type": "Point", "coordinates": [88.82, 23.04]}
    assert locations.parse_text("LINESTRING (88.9 22.6, 88.8 22.9)")["type"] == "LineString"
    feat = {"type": "Feature", "geometry": AREA, "properties": {}}
    assert locations.parse_text(json.dumps(feat)) == AREA
    with pytest.raises(ValueError):
        locations.parse_text("{not json")


def test_converters():
    c = locations.circle(23.0, 88.8, 2)
    assert c["type"] == "Polygon" and c["coordinates"][0][0] == c["coordinates"][0][-1]
    lat, lon = locations.representative_point(c)
    assert abs(lat - 23.0) < 0.01 and abs(lon - 88.8) < 0.01
    assert locations.bbox_area(LINE)["type"] == "Polygon"
    multi = locations.join_parts([LINE, {"type": "LineString", "coordinates": [[88.7, 23.0], [88.6, 23.1]]}])
    assert multi["type"] == "MultiLineString" and len(locations.parts(multi)) == 2
    with pytest.raises(ValueError):
        locations.join_parts([LINE, AREA])
    assert round(locations.distance_km((23.04, 88.82), (22.57, 88.36))) in range(68, 72)


# ------------------------------------------------------------------ approved shapes

def test_a_place_located_before_this_version_is_taken_over(world):
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        c.execute("UPDATE entities SET latitude = 22.6, longitude = 88.9, geometry_json = ?, geometry_type = 'LineString', "
                  "coordinate_source = 'Wikidata Q1', location_status = 'Authority' WHERE entity_id = ?", (json.dumps(LINE), ids["ইছামতী"]))
        shapes = locations.geometries(c, ids["ইছামতী"])
        assert [g["geometry_type"] for g in shapes] == ["LineString", "Point"] and shapes[0]["is_primary"] == 1
        assert locations.geometries(c, ids["ইছামতী"]) == shapes                    # taken over once
        locations.sync_primary(c, ids["ইছামতী"])
        e = c.execute("SELECT latitude, longitude, geometry_type FROM entities WHERE entity_id = ?", (ids["ইছামতী"],)).fetchone()
    assert (e["latitude"], e["longitude"], e["geometry_type"]) == (22.6, 88.9, "LineString")   # the point stays the anchor


def test_several_shapes_one_main_and_the_mirror_follows(world):
    path, doc, prof, ids = world
    eid = ids["বনগাঁ"]
    with db.get_connection(path) as c:
        town = locations.add_geometry(c, eid, locations.point(23.04, 88.82), role="settlement", source="test", certainty="Certain")
        sub = locations.add_geometry(c, eid, AREA, role="administrative", source="test")
        assert [g["geometry_id"] for g in locations.geometries(c, eid)] == [town, sub]
        e = c.execute("SELECT latitude, geometry_type, location_status FROM entities WHERE entity_id = ?", (eid,)).fetchone()
        assert (e["latitude"], e["geometry_type"], e["location_status"]) == (23.04, "Point", "Certain")
        locations.set_primary(c, sub)
        e = c.execute("SELECT latitude, longitude, geometry_type, geometry_json FROM entities WHERE entity_id = ?", (eid,)).fetchone()
        assert e["geometry_type"] == "Polygon" and json.loads(e["geometry_json"]) == AREA
        assert (e["latitude"], e["longitude"]) == (23.04, 88.82)                    # the town point anchors the area
        assert locations.add_geometry(c, eid, AREA, source="again") == sub          # no duplicate
        locations.update_geometry(c, sub, role="historical", valid_from="1905", valid_to="1911", certainty="Historical")
        g = next(x for x in locations.geometries(c, eid) if x["geometry_id"] == sub)
        assert (g["role"], g["valid_from"], g["certainty"]) == ("historical", "1905", "Historical")
        with pytest.raises(ValueError):
            locations.update_geometry(c, sub, role="castle")
        locations.delete_geometry(c, sub)
        assert c.execute("SELECT geometry_type FROM entities WHERE entity_id = ?", (eid,)).fetchone()[0] == "Point"
        locations.delete_geometry(c, town)
        e = c.execute("SELECT latitude, geometry_json FROM entities WHERE entity_id = ?", (eid,)).fetchone()
        assert e["latitude"] is None and e["geometry_json"] is None
        ops_ = [r[0] for r in c.execute("SELECT operation FROM audit_log WHERE record_type = 'entity_geometries'")]
    assert {"add", "set_primary", "update", "delete"} <= set(ops_)


# ------------------------------------------------------------------ candidates

def _osm_namesakes(path_, params):
    """Two places called Bongaon: the town near the text's places and a village far away."""
    return {"features": [
        {"geometry": {"type": "Point", "coordinates": [85.10, 25.60]},
         "properties": {"name": "বনগাঁ", "osm_type": "node", "osm_id": 2, "category": "place", "type": "village",
                        "address": {"state": "Bihar", "country": "India", "country_code": "in"}, "display_name": "Bongaon, Bihar"}},
        {"geometry": AREA, "properties": {"name": "বনগাঁ", "osm_type": "relation", "osm_id": 1, "category": "boundary", "type": "administrative",
                                           "address": {"county": "North 24 Parganas", "state": "West Bengal", "country": "India", "country_code": "in"},
                                           "display_name": "Bongaon subdivision"}},
        {"geometry": {"type": "Point", "coordinates": [88.82, 23.04]},
         "properties": {"name": "বনগাঁ", "osm_type": "node", "osm_id": 3, "category": "place", "type": "town",
                        "address": {"county": "North 24 Parganas", "country": "India", "country_code": "in"}, "display_name": "Bongaon town"}}]}


def test_find_ranks_namesakes_by_the_text_and_approves_nothing(world):
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        e = dict(c.execute("SELECT * FROM entities WHERE entity_id = ?", (ids["বনগাঁ"],)).fetchone())
        n = locations.find(c, e, sources=("osm",), osm_fetch=_osm_namesakes, pause=0)
        assert n == 3 and locations.find(c, e, sources=("osm",), osm_fetch=_osm_namesakes, pause=0) == 0   # not twice
        cands = locations.candidates(c, ids["বনগাঁ"])
        assert c.execute("SELECT latitude FROM entities WHERE entity_id = ?", (ids["বনগাঁ"],)).fetchone()[0] is None
    far = next(x for x in cands if x["source_id"] == "node/2")
    town = next(x for x in cands if x["source_id"] == "node/3")
    assert town["score"] > far["score"] and "km from the text's other places" in town["description"]
    assert far["description"].startswith(str(round(locations.distance_km((23.03, 88.80), (25.6, 85.1)))))
    sub = next(x for x in cands if x["source_id"] == "relation/1")
    assert locations.guess_role(sub["place_type"], "Polygon") == "administrative" and locations.guess_role(town["place_type"]) == "settlement"


def test_approve_reject_and_rejected_is_not_offered_again(world):
    path, doc, prof, ids = world
    eid = ids["বনগাঁ"]
    with db.get_connection(path) as c:
        e = dict(c.execute("SELECT * FROM entities WHERE entity_id = ?", (eid,)).fetchone())
        locations.find(c, e, sources=("osm",), osm_fetch=_osm_namesakes, pause=0)
        by = {x["source_id"]: x["candidate_id"] for x in locations.candidates(c, eid)}
        locations.approve(c, by["node/3"], role="settlement", primary=True)
        locations.approve(c, by["relation/1"], role="administrative")
        assert locations.reject(c, by["node/2"]) == 1
        with pytest.raises(ValueError):
            locations.approve(c, by["node/2"])
        assert locations.candidates(c, eid) == []
        locations.find(c, e, sources=("osm",), osm_fetch=_osm_namesakes, pause=0)
        assert locations.candidates(c, eid) == []                                     # the rejected namesake stays rejected
        shapes = locations.geometries(c, eid)
        e2 = c.execute("SELECT latitude, longitude, location_status, coordinate_source FROM entities WHERE entity_id = ?", (eid,)).fetchone()
    assert [(g["role"], g["is_primary"]) for g in shapes] == [("settlement", 1), ("administrative", 0)]
    assert (e2["latitude"], e2["longitude"], e2["location_status"]) == (23.04, 88.82, "Authority") and "OpenStreetMap" in e2["coordinate_source"]


def test_separating_a_namesake_moves_its_mentions(world):
    path, doc, prof, ids = world
    eid = ids["বনগাঁ"]
    with db.get_connection(path) as c:
        e = dict(c.execute("SELECT * FROM entities WHERE entity_id = ?", (eid,)).fetchone())
        locations.find(c, e, sources=("osm",), osm_fetch=_osm_namesakes, pause=0)
        sub = next(x for x in locations.candidates(c, eid) if x["source_id"] == "relation/1")
        moving = [r[0] for r in c.execute("""SELECT m.mention_id FROM mentions m JOIN passages p ON p.passage_id = m.passage_id
                                             WHERE m.entity_id = ? AND p.plain_text LIKE '%মহকুমা%'""", (eid,))]
        assert len(moving) == 2
        new = locations.separate(c, sub["candidate_id"], name="বনগাঁ মহকুমা", mention_ids=moving[1:], role="administrative")
        row = c.execute("SELECT canonical_name, category_id, alt_names, geometry_type FROM entities WHERE entity_id = ?", (new,)).fetchone()
        old_cat = c.execute("SELECT category_id FROM entities WHERE entity_id = ?", (eid,)).fetchone()[0]
        n_new = c.execute("SELECT COUNT(*) FROM mentions WHERE entity_id = ?", (new,)).fetchone()[0]
        with pytest.raises(ValueError):
            locations.separate(c, sub["candidate_id"], name="x", mention_ids=[])
    assert row["canonical_name"] == "বনগাঁ মহকুমা" and row["category_id"] == old_cat and row["alt_names"] == "বনগাঁ"
    assert row["geometry_type"] == "Polygon" and n_new == 1


def test_review_table_decisions_apply_main_first(world):
    from ui import locations_view
    path, doc, prof, ids = world
    eid = ids["বনগাঁ"]
    with db.get_connection(path) as c:
        e = dict(c.execute("SELECT * FROM entities WHERE entity_id = ?", (eid,)).fetchone())
        locations.find(c, e, sources=("osm",), osm_fetch=_osm_namesakes, pause=0)
        by = {x["source_id"]: x["candidate_id"] for x in locations.candidates(c, eid)}
        done = locations_view.apply_decisions(c, [(by["relation/1"], "extra", "administrative"), (by["node/2"], "reject", "settlement"),
                                                  (by["node/3"], "main", "settlement")])
        shapes = locations.geometries(c, eid)
    assert done == {"main": 1, "extra": 1, "reject": 1, "separate": 0}
    assert [(g["geometry_type"], g["role"], g["is_primary"]) for g in shapes] == [("Point", "settlement", 1), ("Polygon", "administrative", 0)]


def test_single_matches_are_offered_for_bulk_approval(world):
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        locations.add_candidate(c, ids["বনগাঁ"], source="osm", source_id="node/3", label="বনগাঁ", geometry=locations.point(23.04, 88.82))
        locations.add_candidate(c, ids["ইছামতী"], source="osm", source_id="way/1", label="Ichamati", geometry=LINE)    # name differs
        single = locations.single_matches(c)
    assert [s["entity_id"] for s in single] == [ids["বনগাঁ"]]


def test_whg_and_wikidata_never_replace_an_approved_location(world):
    path, doc, prof, ids = world
    eid = ids["গোপালনগর"]                         # already located by the fixture
    with db.get_connection(path) as c:
        gazetteers.ensure_authorities(c)
        done = gazetteers.save_whg(c, eid, "place:wd:Q123", {"title": "Gopalnagar", "point": [88.5, 23.5]}, take_point=True)
        assert done["point"] is False
        e = c.execute("SELECT latitude, longitude FROM entities WHERE entity_id = ?", (eid,)).fetchone()
        assert (e["latitude"], e["longitude"]) == (23.03, 88.80)
        cand = locations.candidates(c, eid)
        assert len(cand) == 1 and cand[0]["source"] == "whg" and cand[0]["geometry"]["coordinates"] == [88.5, 23.5]
        # an unlocated place takes the WHG point as its main, historical location
        done = gazetteers.save_whg(c, ids["বনগাঁ"], "place:wd:Q9", {"title": "Bongaon", "point": [88.82, 23.04]}, take_point=True)
        e = c.execute("SELECT latitude, location_status FROM entities WHERE entity_id = ?", (ids["বনগাঁ"],)).fetchone()
    assert done["point"] and (e["latitude"], e["location_status"]) == (23.04, "Historical")


def test_a_version_7_database_gains_the_location_tables_after_a_backup(tmp_path):
    path = tmp_path / "old.db"
    db.init_db(path)
    with sqlite3.connect(path) as c:
        c.execute("DROP TABLE location_candidates")
        c.execute("DROP TABLE entity_geometries")
        c.execute("PRAGMA user_version = 7")
    backup = db.init_db(path)
    assert backup is not None and Path(backup).exists()
    with sqlite3.connect(path) as c:
        names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert {"location_candidates", "entity_geometries"} <= names
        assert c.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION == 8


# ------------------------------------------------------------------ the page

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
def test_review_tab_and_every_shape_on_the_map(world, lang, page):
    from streamlit.testing.v1 import AppTest
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        locations.add_geometry(c, ids["বনগাঁ"], locations.point(23.04, 88.82), role="settlement", source="test")
        locations.add_geometry(c, ids["বনগাঁ"], AREA, role="administrative", source="test")
        locations.add_candidate(c, ids["ইছামতী"], source="osm", source_id="way/1", label="Ichamati", place_type="waterway / river", geometry=LINE)
    at = AppTest.from_string(WRAPPER.format(root=ROOT, db=path, app=ROOT / "app.py", lang=lang, page=page), default_timeout=90)
    at.run()
    assert not at.exception, at.exception
    labels = [t.label for t in at.tabs]
    assert any(("Review locations" in l or "অবস্থান পর্যালোচনা" in l) and ("(1)" in l or "(১)" in l) for l in labels), labels
    decks = [json.loads(d.proto.json) for d in at.get("deck_gl_json_chart")]
    main_ids = {layer["id"] for layer in decks[0]["layers"]}
    assert {"points", "extra_areas"} <= main_ids
    review = [d for d in decks if any(l["id"].startswith("loc_") for l in d["layers"])]
    assert review                                                               # the candidate map is drawn
