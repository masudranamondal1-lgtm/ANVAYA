"""WHG matching (against real, trimmed WHG responses), IDs from Wikidata, OpenStreetMap, geoBoundaries and Natural Earth layers.
No test touches the network."""
import json
from pathlib import Path

import pytest

from database import db, entity_ops as ops
from modules import gazetteers as gz, layers, parser
from utils import app_settings

ROOT = Path(__file__).resolve().parent.parent
FIX = json.loads((ROOT / "tests" / "fixtures" / "whg_bangaon.json").read_text(encoding="utf-8"))


def _ok(obj, status=200, headers=None):
    return status, headers or {}, json.dumps(obj).encode("utf-8")


@pytest.fixture()
def world(tmp_path):
    path = tmp_path / "textencode.db"
    db.init_db(path)
    src = "# ক\n\nবনগাঁ আর ইছামতী।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="ক", original_filename="k.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cats = {r["name"]: r["category_id"] for r in db.get_categories(c, prof)}
        ids = {"বনগাঁ": ops.create_entity(c, prof, "বনগাঁ", cats["Place"]), "ইছামতী": ops.create_entity(c, prof, "ইছামতী", cats["River or hydrological feature"])}
        p = next(x for x in db.get_passages(c, doc) if x["passage_type"] == "paragraph")
        for n, eid in ids.items():
            i = p["plain_text"].index(n)
            db.save_mention(c, entity_id=eid, doc_id=doc, passage_id=p["passage_id"], surface_form=n, char_start=i, char_end=i + len(n))
    return path, doc, ids


# ------------------------------------------------------------------ WHG

def test_whg_query_respects_the_api_limits():
    q = gz.whg_query("বনগাঁ", countries=["IN"], lat=23.04, lng=88.82, radius_km=900, start=1850, end=1900)
    assert q == {"query": "বনগাঁ", "mode": "fuzzy", "limit": 8, "countries": ["IN"], "lat": 23.04, "lng": 88.82, "radius": 500, "start": 1850, "end": 1900}
    assert "lat" not in gz.whg_query("x", lat=23, lng=88)                # a circle needs a radius


def test_whg_reconcile_parses_real_results_and_batches_by_fifty():
    calls = []

    def post(url, json_body=None, data=None):
        calls.append((url, json_body))
        return _ok({k: FIX["reconcile"]["q0"] for k in json_body["queries"]})
    queries = {f"q{i}": gz.whg_query("বনগাঁ") for i in range(120)}
    res = gz.whg_reconcile(queries, "TOKEN", post=post)
    assert [len(c[1]["queries"]) for c in calls] == [50, 50, 20]
    assert calls[0][0].endswith("/reconcile?token=TOKEN")
    first = res["q0"]
    assert [c["id"] for c in first] == ["place:osm:n1731369807", "place:wd:Q622612", "place:gn:1277324"]
    assert first[1]["place_types"] == ["Q18918041", "Q1549591"] and "বনগাঁ" in first[2]["alt_names"] and first[2]["point"] == [88.83084, 23.04553]


def test_whg_errors_and_one_retry_on_429():
    sleeps, n = [], {"i": 0}

    def busy_then_ok(url, json_body=None, data=None):
        n["i"] += 1
        return (429, {"Retry-After": "2"}, b"") if n["i"] == 1 else _ok({"q0": {"result": []}})
    assert gz.whg_reconcile({"q0": gz.whg_query("x")}, "T", post=busy_then_ok, sleep=sleeps.append) == {"q0": []}
    assert sleeps == [2.0]
    for status, code in ((401, "whg_unauthorised"), (503, "whg_unavailable"), (400, "whg_http_400")):
        with pytest.raises(gz.SourceError, match=code):
            gz.whg_reconcile({"q0": gz.whg_query("x")}, "T", post=lambda *a, s=status, **k: (s, {}, b""), sleep=lambda s: None)
    with pytest.raises(gz.SourceError, match="whg_token"):
        gz.whg_reconcile({"q0": gz.whg_query("x")}, "")


def test_whg_record_summary_from_a_real_record():
    s = gz.summarise_whg(FIX["record"])
    assert s["title"] == "Bangaon" and s["point"] == [88.83084, 23.04553] and s["ccodes"] == ["IN"]
    assert {"toponym": "বনগাঁ", "lang": "bn", "when": ""} in s["names"] and {"toponym": "Bongaon", "lang": "", "when": ""} in s["names"]
    assert "GeoNames" in s["attribution"] and s["licence"] == "CC-BY-4.0" and s["types"] == ["P.PPL"]
    rec = {"properties": {"title": "Nadia"}, "names": [{"toponym": "Nuddea", "lang": "en", "when": {"timespans": [{"start": {"earliest": "1787"}, "end": {"latest": "1947"}}]}}],
           "geometry": {"type": "GeometryCollection", "geometries": [{"type": "Point", "coordinates": [88.5, 23.4]}]}}
    s = gz.summarise_whg(rec)
    assert s["names"][0]["when"] == "1787–1947" and s["point"] == [88.5, 23.4]


def test_whg_place_url_and_statuses():
    seen = []

    def get(url, params=None, timeout=60):
        seen.append((url, params))
        return _ok(FIX["record"])
    gz.whg_place("gn:1277324", "T", get=get)
    assert seen[0] == ("https://whgazetteer.org/entity/place:gn:1277324/api", {"token": "T"})
    for status, code in ((404, "whg_not_found"), (451, "whg_restricted"), (401, "whg_unauthorised")):
        with pytest.raises(gz.SourceError, match=code):
            gz.whg_place("place:1", "T", get=lambda *a, s=status, **k: (s, {}, b""))


def test_saving_a_whg_match(world):
    path, doc, ids = world
    s = gz.summarise_whg(FIX["record"])
    with db.get_connection(path) as c:
        done = gz.save_whg(c, ids["বনগাঁ"], "place:gn:1277324", s, names=["বনগাঁ", "Bangaon", "Bongaon"], take_point=True)
        e = c.execute("SELECT alt_names, latitude, longitude, location_status, coordinate_source FROM entities WHERE entity_id = ?", (ids["বনগাঁ"],)).fetchone()
        have = gz.existing_ids(c, ids["বনগাঁ"])
        stored = json.loads(c.execute("SELECT data_json FROM entity_external_data WHERE entity_id = ? AND authority = 'whg'", (ids["বনগাঁ"],)).fetchone()[0])
    assert done == {"identifier": True, "names": 2, "point": True, "native": "geonames:1277324"}
    assert ("whg", "place:gn:1277324") in have and ("geonames", "1277324") in have
    assert e["alt_names"] == "Bangaon, Bongaon"                                   # the canonical name is not repeated
    assert (e["latitude"], e["longitude"], e["location_status"]) == (23.04553, 88.83084, "Historical")
    assert stored["title"] == "Bangaon"


def test_a_whg_match_never_moves_a_location_or_adds_a_second_wikidata_id(world):
    path, doc, ids = world
    with db.get_connection(path) as c:
        c.execute("UPDATE entities SET latitude = 1, longitude = 2 WHERE entity_id = ?", (ids["বনগাঁ"],))
        gz.add_identifier(c, ids["বনগাঁ"], "wikidata", "Q1")
        rec = dict(FIX["record"], properties={"title": "Bangaon"})
        done = gz.save_whg(c, ids["বনগাঁ"], "place:wd:Q622612", gz.summarise_whg(rec), take_point=True)
        assert done["point"] is False and done["native"] is None
        assert c.execute("SELECT latitude FROM entities WHERE entity_id = ?", (ids["বনগাঁ"],)).fetchone()[0] == 1
        assert {i for ns, i in gz.existing_ids(c, ids["বনগাঁ"]) if ns == "wikidata"} == {"Q1"}


def test_native_ids():
    assert gz.native_id("place:osm:r123") == ("osm", "relation/123")
    assert gz.native_id("place:tgn:7010731") == ("tgn", "7010731")
    assert gz.native_id("place:169687") is None and gz.native_id("garbage") is None


# ------------------------------------------------------------------ Wikidata as the hub

def test_hub_ids_and_authorities(world):
    path, doc, ids = world
    offers = gz.hub_ids({"geonames_id": "1277324", "osm_relation": "1949112", "wof_id": "102031007", "tgn_id": None})
    assert [(o["namespace"], o["identifier"]) for o in offers] == [("geonames", "1277324"), ("osm", "relation/1949112"), ("wof", "102031007")]
    with db.get_connection(path) as c:
        assert gz.add_identifier(c, ids["ইছামতী"], "wof", "102031007") is True
        assert gz.add_identifier(c, ids["ইছামতী"], "wof", "102031007") is False
        names = {r[0] for r in c.execute("SELECT namespace FROM external_authorities")}
        assert {"whg", "osm", "wof", "tgn", "wikidata", "geonames"} <= names
        assert c.execute("SELECT COUNT(*) FROM audit_log WHERE operation = 'identifier_added'").fetchone()[0] == 1


def test_wikidata_summary_reads_the_new_identifiers():
    from modules import place_data
    ent = {"id": "Q1", "claims": {p: [{"mainsnak": {"datavalue": {"value": v}}}] for p, v in (("P6766", "85632469"), ("P1667", "7001234"))}}
    s = place_data.summarise(ent, {})
    assert s["wof_id"] == "85632469" and s["tgn_id"] == "7001234"


# ------------------------------------------------------------------ OpenStreetMap

OVERPASS = {"elements": [
    {"type": "node", "id": 1, "lat": 23.0, "lon": 88.8, "tags": {"place": "village", "name": "Village", "name:bn": "গ্রাম"}},
    {"type": "way", "id": 2, "tags": {"waterway": "river", "name": "Ichamati"}, "geometry": [{"lat": 22.6, "lon": 88.9}, {"lat": 23.2, "lon": 88.8}]},
    {"type": "way", "id": 3, "tags": {"natural": "water"}, "geometry": [{"lat": 23, "lon": 88}, {"lat": 23, "lon": 88.1}, {"lat": 23.1, "lon": 88.1}, {"lat": 23, "lon": 88}]},
    {"type": "relation", "id": 4, "tags": {"natural": "wood"}, "members": [
        {"role": "outer", "geometry": [{"lat": 22, "lon": 88}, {"lat": 22, "lon": 88.2}, {"lat": 22.2, "lon": 88.2}, {"lat": 22, "lon": 88}]}]},
    {"type": "way", "id": 5, "tags": {"highway": "primary"}, "geometry": [{"lat": 22, "lon": 88}]}]}


def test_overpass_query_and_parsing():
    q = gz.overpass_query(["waterways", "ghats"], (22.5, 88.5, 23.2, 89.0))
    assert q.startswith("[out:json]") and 'way["waterway"~"^(river|stream|canal|drain)$"](22.5,88.5,23.2,89.0);' in q
    assert 'node["name"~"ঘাট|[Gg]hat"](22.5,88.5,23.2,89.0);' in q and q.endswith("out tags geom 4000;")
    feats = gz.parse_overpass(OVERPASS)
    kinds = [(f["properties"]["osm_id"], f["geometry"]["type"]) for f in feats]
    assert kinds == [("node/1", "Point"), ("way/2", "LineString"), ("way/3", "Polygon"), ("relation/4", "MultiPolygon")]
    assert feats[0]["properties"]["name"] == "গ্রাম"                      # the Bengali name first


def test_osm_refuses_large_areas_and_reports_busy():
    with pytest.raises(gz.SourceError, match="osm_area_too_large"):
        gz.fetch_osm(["waterways"], (20, 85, 25, 92), post=lambda *a, **k: _ok(OVERPASS))
    with pytest.raises(gz.SourceError, match="osm_busy"):
        gz.fetch_osm(["waterways"], (22.5, 88.5, 23.2, 89.0), post=lambda *a, **k: (429, {}, b""))
    sent = {}

    def post(url, data=None, json_body=None):
        sent.update(url=url, data=data)
        return _ok(OVERPASS)
    feats, query = gz.fetch_osm(["settlements"], (22.5, 88.5, 23.2, 89.0), post=post)
    assert sent["url"] == gz.OVERPASS and sent["data"] == {"data": query} and len(feats) == 4


def test_area_and_clip():
    area = gz.area_of([(88.8, 23.0), (88.9, 23.1)], pad=0.1)
    s, w, n, e = area
    assert s < 23.0 and n > 23.1 and w < 88.8 and e > 88.9
    near = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [88.85, 23.05]}}
    far = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [77, 28]}}
    big = {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [[[80, 15], [95, 15], [95, 30], [80, 15]]]}}
    assert gz.clip([near, far, big], area) == [near, big]


# ------------------------------------------------------------------ geoBoundaries and Natural Earth

def test_geoboundaries_metadata_licence_and_clipping():
    meta = {"boundaryName": "India", "boundaryLicense": "CC BY 4.0", "licenseDetail": "", "boundarySource": "Survey of X",
            "boundaryYearRepresented": "2021", "simplifiedGeometryGeoJSON": "https://example.org/simple.geojson"}
    fc = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"shapeName": "North 24 Parganas"}, "geometry": {"type": "Polygon", "coordinates": [[[88.4, 22.5], [89.1, 22.5], [89.1, 23.3], [88.4, 22.5]]]}},
        {"type": "Feature", "properties": {"shapeName": "Far away"}, "geometry": {"type": "Polygon", "coordinates": [[[77, 28], [78, 28], [78, 29], [77, 28]]]}}]}
    urls = []

    def get(url, params=None, timeout=60):
        urls.append(url)
        return _ok(meta if "geoboundaries.org" in url else fc)
    feats, info = gz.fetch_geoboundaries("ind", "adm2", (22.8, 88.6, 23.2, 89.0), get=get)
    assert urls[0] == "https://www.geoboundaries.org/api/current/gbOpen/IND/ADM2/" and urls[1] == meta["simplifiedGeometryGeoJSON"]
    assert [f["properties"]["name"] for f in feats] == ["North 24 Parganas"]
    assert info["licence"] == "CC BY 4.0" and info["source"] == "Survey of X" and info["year"] == "2021"


def test_natural_earth_keeps_names_and_drops_clutter():
    fc = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"name": "Ichamati", "scalerank": 9, "ne_id": 1, "wikidataid": "Q"},
                                                     "geometry": {"type": "LineString", "coordinates": [[88.9, 22.6], [88.8, 23.2]]}}]}
    feats, url = gz.fetch_natural_earth("rivers", None, get=lambda *a, **k: _ok(fc))
    assert url.endswith("/ne_10m_rivers_lake_centerlines.geojson")
    assert feats[0]["properties"] == {"name": "Ichamati", "scalerank": 9}
    assert gz.NATURAL_EARTH_LAYERS["countries_india_view"] == "ne_10m_admin_0_countries_ind"


# ------------------------------------------------------------------ settings and pages

def test_whg_token_setting_is_validated(tmp_path):
    assert app_settings._clean({"whg_token": "  abc_DEF-123.x  "})["whg_token"] == "abc_DEF-123.x"
    assert app_settings._clean({"whg_token": "bad token<script>"})["whg_token"] == ""
    db_path = tmp_path / "textencode.db"
    app_settings.save({"whg_token": "tok-1"}, db_path)
    assert app_settings.load(db_path)["whg_token"] == "tok-1"


WRAPPER = '''
import sys, pathlib, streamlit as st
sys.path.insert(0, r"{root}")
from database import db
db.DB_PATH = pathlib.Path(r"{db}")
st.session_state["_settings_loaded"] = True
st.session_state["language"] = "{lang}"
{state}
_pages = []
st.Page = lambda fn, title=None, **kw: _pages.append((title, fn))
class _Nav:
    def run(self):
        dict(_pages)["{page}"]()
st.navigation = lambda *a, **k: _Nav()
exec(compile(open(r"{app}", encoding="utf-8").read(), "app.py", "exec"))
'''


@pytest.mark.parametrize("lang,page,token", [("en", "Spatial Analysis", ""), ("en", "Spatial Analysis", "tok"), ("bn", "স্থানিক বিশ্লেষণ", "tok")])
def test_gazetteers_tab_and_online_sources(world, lang, page, token):
    from streamlit.testing.v1 import AppTest
    path, doc, ids = world
    with db.get_connection(path) as c:
        c.execute("UPDATE entities SET latitude = 23.04, longitude = 88.82 WHERE entity_id = ?", (ids["বনগাঁ"],))
    state = f'st.session_state["whg_token"] = "{token}"'
    at = AppTest.from_string(WRAPPER.format(root=ROOT, db=path, app=ROOT / "app.py", lang=lang, page=page, state=state), default_timeout=90)
    at.run()
    assert not at.exception, at.exception
    keys = {b.key for b in at.button}
    assert ("gz_whg_go" in keys) == bool(token)
    assert {"src_osm_go", "src_gb_go", "src_ne_go"} <= keys


def test_clip_looks_at_each_part_of_a_multipart_shape():
    area = (22.5, 88.5, 23.2, 89.2)
    spread = {"type": "Feature", "properties": {"name": "far islands"}, "geometry": {"type": "MultiPolygon", "coordinates": [
        [[[-170, 10], [-160, 10], [-160, 20], [-170, 10]]], [[[150, 10], [160, 10], [160, 20], [150, 10]]]]}}
    near = {"type": "Feature", "properties": {"name": "near"}, "geometry": {"type": "MultiPolygon", "coordinates": [
        [[[100, 10], [101, 10], [101, 11], [100, 10]]], [[[88.6, 22.6], [88.7, 22.6], [88.7, 22.7], [88.6, 22.6]]]]}}
    assert gz.clip([spread, near], area) == [near]


def test_review_saves_only_the_chosen_candidate(world, monkeypatch):
    """Candidates are shown with their distance; nothing is saved until a candidate is chosen and Save is pressed."""
    from streamlit.testing.v1 import AppTest
    path, doc, ids = world
    eid = ids["বনগাঁ"]
    cands = gz.whg_reconcile({"q": {}}, "T", post=lambda *a, **k: _ok({"q": FIX["reconcile"]["q0"]}))["q"]
    calls = []
    monkeypatch.setattr(gz, "whg_place", lambda pid, token, get=None: calls.append(pid) or FIX["record"])
    payload = json.dumps({eid: cands}, ensure_ascii=False)
    state = (f'import json\nst.session_state["whg_token"] = "T"\nst.session_state["gz_whg_results"] = json.loads({payload!r})\n'
             f'st.session_state["sp_tabs"] = "Gazetteers"')
    at = AppTest.from_string(WRAPPER.format(root=ROOT, db=path, app=ROOT / "app.py", lang="en", page="Spatial Analysis", state=state),
                             default_timeout=90)
    at.run()
    assert not at.exception, at.exception
    save = next(b for b in at.button if b.key == "gz_whg_save")
    assert save.disabled                                                  # "No match" is the default
    radio = at.radio(key=f"gz_pick_{eid}")
    assert radio.value is None and len(radio.options) == 4
    radio.set_value(2).run()
    next(b for b in at.button if b.key == "gz_whg_save").click().run()
    assert calls == ["place:gn:1277324"]
    with db.get_connection(path) as c:
        assert ("whg", "place:gn:1277324") in gz.existing_ids(c, eid)
        assert c.execute("SELECT latitude FROM entities WHERE entity_id = ?", (eid,)).fetchone()[0] == 23.04553
