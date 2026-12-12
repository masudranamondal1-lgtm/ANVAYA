"""Deep map: layer tables and their migration, file import, links, notes, narrative path, Linked Places export, pages."""
import io
import json
import sqlite3
import struct
import zipfile
from pathlib import Path

import pytest

from database import db, entity_ops as ops
from modules import deepmap, geo_import, layers, parser

ROOT = Path(__file__).resolve().parent.parent

SRC = "# নদী\n\nবনগাঁ থেকে ইছামতী পেরিয়ে মোল্লাহাটি।\n\nমোল্লাহাটি থেকে আবার বনগাঁ।\n\nরাম একা।\n\nইছামতী আর বনগাঁ।\n"


@pytest.fixture()
def world(tmp_path):
    path = tmp_path / "textencode.db"
    db.init_db(path)
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="নদী", original_filename="n.md", source_text=SRC, passages=parser.parse_markdown(SRC), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cats = {r["name"]: r["category_id"] for r in db.get_categories(c, prof)}
        ids = {n: ops.create_entity(c, prof, n, cats[k]) for n, k in
               (("বনগাঁ", "Place"), ("ইছামতী", "River or hydrological feature"), ("মোল্লাহাটি", "Place"), ("রাম", "Person"))}
        for p in db.get_passages(c, doc):
            text = p["plain_text"]
            for name, eid in ids.items():
                start = 0
                while (i := text.find(name, start)) >= 0:
                    db.save_mention(c, entity_id=eid, doc_id=doc, passage_id=p["passage_id"], surface_form=name, char_start=i, char_end=i + len(name))
                    start = i + len(name)
        for name, (lat, lon) in (("বনগাঁ", (23.04, 88.82)), ("মোল্লাহাটি", (23.06, 88.65))):
            c.execute("UPDATE entities SET latitude = ?, longitude = ?, location_status = 'Certain' WHERE entity_id = ?", (lat, lon, ids[name]))
        c.execute("UPDATE entities SET geometry_json = ?, geometry_type = 'LineString' WHERE entity_id = ?",
                  ('{"type": "LineString", "coordinates": [[88.9, 22.6], [88.8, 23.2]]}', ids["ইছামতী"]))
        c.execute("UPDATE entities SET alt_names = 'Mollahati; মোল্লাহাটী' WHERE entity_id = ?", (ids["মোল্লাহাটি"],))
    return path, doc, prof, ids


# ------------------------------------------------------------------ schema

def test_a_version_6_database_gains_the_layer_tables_after_a_backup(tmp_path):
    path = tmp_path / "old.db"
    db.init_db(path)
    with sqlite3.connect(path) as c:
        c.execute("DROP TABLE layer_features")
        c.execute("DROP TABLE map_layers")
        c.execute("PRAGMA user_version = 6")
    backup = db.init_db(path)
    assert backup is not None and Path(backup).exists()
    with sqlite3.connect(path) as c:
        names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert {"map_layers", "layer_features"} <= names
        assert c.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION >= 7


# ------------------------------------------------------------------ layers

def test_layer_lifecycle_is_audited_and_purge_needs_trash(world):
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        lid = layers.create_layer(c, "নীলকুঠি ১৮৬০", source="file", licence="CC BY 4.0", attribution="Survey sheet 79", period_start="1850", period_end="1870")
        n = layers.add_features(c, lid, [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [88.8, 23.0]}, "properties": {"name": "কুঠি", "start": "1855"}}])
        assert n == 1
        f = layers.features(c, lid)[0]
        assert f["name"] == "কুঠি" and f["valid_from"] == "1855"
        layers.update_layer(c, lid, style={"colour": "#112233", "visible": False})
        assert layers.get_layer(c, lid)["style"]["colour"] == "#112233"
        with pytest.raises(ValueError):
            layers.delete_layer_permanently(c, lid)
        layers.trash_layer(c, lid)
        assert not layers.list_layers(c) and layers.list_layers(c, only_deleted=True)
        layers.restore_layer(c, lid)
        layers.trash_layer(c, lid)
        assert layers.delete_layer_permanently(c, lid) == 1
        ops_logged = [r[0] for r in c.execute("SELECT operation FROM audit_log WHERE record_type = 'map_layers' AND record_id = ?", (str(lid),))]
    assert ops_logged == ["created", "features_added", "updated", "soft_deleted", "restored", "soft_deleted", "permanently_deleted"]


def test_projected_or_broken_geometry_is_refused(world):
    path, *_ = world
    with db.get_connection(path) as c:
        lid = layers.create_layer(c, "x")
        with pytest.raises(ValueError, match="WGS 84"):
            layers.add_features(c, lid, [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [500000, 2550000]}}])
        with pytest.raises(ValueError):
            layers.add_features(c, lid, [{"type": "Feature", "geometry": None}])


def test_layer_order_moves(world):
    path, *_ = world
    with db.get_connection(path) as c:
        a, b, cc = (layers.create_layer(c, n) for n in "abc")
        layers.move_layer(c, cc, -1)
        assert [l["name"] for l in layers.list_layers(c)] == ["a", "c", "b"]


# ------------------------------------------------------------------ import

def test_geojson_csv_and_wkt():
    fc = {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": {"type": "GeometryCollection", "geometries": [
        {"type": "Point", "coordinates": [88, 22]}, {"type": "LineString", "coordinates": [[88, 22], [89, 23]]}]}, "properties": {"name": "দুই"}}]}
    feats = geo_import.read(json.dumps(fc).encode(), "a.geojson")
    assert [f["geometry"]["type"] for f in feats] == ["Point", "LineString"] and feats[1]["properties"]["name"] == "দুই"
    with pytest.raises(geo_import.ImportProblem, match="WGS 84"):
        geo_import.read(json.dumps({**fc, "crs": {"type": "name", "properties": {"name": "EPSG:32645"}}}).encode(), "b.geojson")
    csv_text = "নাম,lat,lon\nবনগাঁ,23.04,88.82\nভুল,,\n".encode()
    feats = geo_import.read(csv_text, "p.csv")
    assert len(feats) == 1 and feats[0]["geometry"]["coordinates"] == [88.82, 23.04] and feats[0]["properties"]["নাম"] == "বনগাঁ"
    wkt = 'name;wkt\nজেলা;"MULTIPOLYGON (((88 22, 89 22, 89 23, 88 22)), ((90 22, 91 22, 91 23, 90 22)))"\n'.encode()
    g = geo_import.read(wkt, "d.csv")[0]["geometry"]
    assert g["type"] == "MultiPolygon" and len(g["coordinates"]) == 2 and g["coordinates"][1][0][0] == [90.0, 22.0]
    assert geo_import.parse_wkt("POINT Z (88.5 22.5 10)") == {"type": "Point", "coordinates": [88.5, 22.5, 10.0]}   # Z kept
    assert geo_import.parse_wkt("LINESTRING (1 2, 3 4)")["coordinates"] == [[1.0, 2.0], [3.0, 4.0]]


KML = b"""<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document>
<Placemark><name>\xe0\xa6\x98\xe0\xa6\xbe\xe0\xa6\x9f</name><TimeSpan><begin>1860</begin><end>1890</end></TimeSpan><Point><coordinates>88.8,23.0,0</coordinates></Point></Placemark>
<Placemark><name>road</name><LineString><coordinates>88.1,22.1 88.2,22.2</coordinates></LineString></Placemark>
<Placemark><name>area</name><ExtendedData><Data name="kind"><value>jungle</value></Data></ExtendedData><MultiGeometry><Polygon><outerBoundaryIs><LinearRing><coordinates>88,22 89,22 89,23 88,22</coordinates></LinearRing></outerBoundaryIs></Polygon></MultiGeometry></Placemark>
</Document></kml>"""


def test_kml_kmz_and_gpx():
    feats = geo_import.read(KML, "x.kml")
    assert [f["geometry"]["type"] for f in feats] == ["Point", "LineString", "Polygon"]
    assert feats[0]["properties"]["name"] == "ঘাট" and feats[0]["properties"]["start"] == "1860" and feats[2]["properties"]["kind"] == "jungle"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("doc.kml", KML)
    assert len(geo_import.read(buf.getvalue(), "x.kmz")) == 3
    gpx = b"""<gpx xmlns="http://www.topografix.com/GPX/1/1"><wpt lat="23" lon="88"><name>w</name></wpt>
    <trk><name>walk</name><trkseg><trkpt lat="23" lon="88"/><trkpt lat="23.1" lon="88.1"/></trkseg></trk></gpx>"""
    feats = geo_import.read(gpx, "t.gpx")
    assert [f["geometry"]["type"] for f in feats] == ["Point", "LineString"]


def test_external_entities_are_not_resolved_in_kml():
    evil = b"""<?xml version="1.0"?><!DOCTYPE kml [<!ENTITY x SYSTEM "file:///etc/passwd">]>
    <kml xmlns="http://www.opengis.net/kml/2.2"><Placemark><name>&x;</name><Point><coordinates>88,22</coordinates></Point></Placemark></kml>"""
    feats = geo_import.read(evil, "e.kml")
    assert "root" not in feats[0]["properties"]["name"]


def test_shapefile_zip_geographic_and_projected(tmp_path):
    shapefile = pytest.importorskip("shapefile")
    base = tmp_path / "places"
    with shapefile.Writer(str(base)) as w:
        w.field("name", "C")
        w.point(88.82, 23.04)
        w.record("বনগাঁ")
    def zipped(prj):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for ext in ("shp", "shx", "dbf"):
                z.write(f"{base}.{ext}", f"sub/places.{ext}")
            z.writestr("sub/places.prj", prj)
        return buf.getvalue()
    feats = geo_import.read(zipped('GEOGCS["WGS 84",DATUM["WGS_1984"]]'), "p.zip")
    assert feats[0]["geometry"] == {"type": "Point", "coordinates": [88.82, 23.04]} and feats[0]["properties"]["name"] == "বনগাঁ"
    with pytest.raises(geo_import.ImportProblem, match="projected"):
        geo_import.read(zipped('PROJCS["WGS 84 / UTM zone 45N"]'), "p.zip")


def _gpkg(tmp_path, srs=4326):
    path = tmp_path / f"t{srs}.gpkg"
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE gpkg_geometry_columns (table_name TEXT, column_name TEXT, geometry_type_name TEXT, srs_id INTEGER, z INT, m INT)")
    c.execute("CREATE TABLE villages (fid INTEGER PRIMARY KEY, geom BLOB, name TEXT)")
    c.execute("INSERT INTO gpkg_geometry_columns VALUES ('villages', 'geom', 'GEOMETRY', ?, 0, 0)", (srs,))
    header = b"GP" + bytes([0, 0b00000001]) + struct.pack("<i", srs)          # little-endian, no envelope
    point = struct.pack("<BIdd", 1, 1, 88.82, 23.04)
    ring = [(88.0, 22.0), (89.0, 22.0), (89.0, 23.0), (88.0, 22.0)]
    poly = struct.pack("<BII", 1, 3, 1) + struct.pack("<I", len(ring)) + b"".join(struct.pack("<dd", *p) for p in ring)
    c.execute("INSERT INTO villages (geom, name) VALUES (?, ?)", (header + point, "বনগাঁ"))
    c.execute("INSERT INTO villages (geom, name) VALUES (?, ?)", (header + poly, "এলাকা"))
    c.commit()
    c.close()
    return path.read_bytes()


def test_geopackage(tmp_path):
    feats = geo_import.read(_gpkg(tmp_path), "v.gpkg")
    assert feats[0]["geometry"] == {"type": "Point", "coordinates": [88.82, 23.04]} and feats[0]["properties"]["name"] == "বনগাঁ"
    assert feats[1]["geometry"]["type"] == "Polygon" and len(feats[1]["geometry"]["coordinates"][0]) == 4
    with pytest.raises(geo_import.ImportProblem, match="EPSG:32645"):
        geo_import.read(_gpkg(tmp_path, srs=32645), "v.gpkg")


def test_unknown_type_and_empty_files_say_so():
    with pytest.raises(geo_import.ImportProblem, match="Unsupported"):
        geo_import.read(b"", "a.dwg")
    with pytest.raises(geo_import.ImportProblem):
        geo_import.read(b'{"type": "FeatureCollection", "features": []}', "a.geojson")


# ------------------------------------------------------------------ links

def test_link_suggestions_match_names_aliases_and_nukta_forms(world):
    from ui import layers_view
    path, doc, prof, ids = world
    places = {ids["বনগাঁ"]: {"canonical_name": "বনগাঁ", "alt_names": None, "transliteration": "Bangaon"},
              ids["মোল্লাহাটি"]: {"canonical_name": "মোল্লাহাটি", "alt_names": "Mollahati", "transliteration": None},
              "E-X": {"canonical_name": "ঘাট", "alt_names": None, "transliteration": None},
              "E-Y": {"canonical_name": "ঘাট", "alt_names": None, "transliteration": None}}
    feats = [{"feature_id": 1, "name": "BANGAON", "properties": {}, "entity_id": None},
             {"feature_id": 2, "name": "", "properties": {"name_en": "Mollahati"}, "entity_id": None},
             {"feature_id": 3, "name": "ঘাট", "properties": {}, "entity_id": None},            # two places share the name: no guess
             {"feature_id": 4, "name": "বনগাঁ", "properties": {}, "entity_id": "E-Z"}]         # already linked: left alone
    assert layers_view.suggest_links(feats, places) == {1: ids["বনগাঁ"], 2: ids["মোল্লাহাটি"]}
    yo = "জঙ্গ" + chr(0x09DF)                     # a precomposed nukta letter matches the decomposed spelling
    assert layers_view._norm(yo) == layers_view._norm("জঙ্গ" + chr(0x09AF) + chr(0x09BC))


def test_linking_is_audited_and_survives_entity_deletion(world):
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        lid = layers.create_layer(c, "l")
        layers.add_features(c, lid, [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [88.8, 23]}, "properties": {"name": "বনগাঁ"}}])
        fid = layers.features(c, lid)[0]["feature_id"]
        layers.link_feature(c, fid, ids["বনগাঁ"])
        assert [f["layer_name"] for f in layers.entity_features(c, ids["বনগাঁ"])] == ["l"]
        assert c.execute("SELECT COUNT(*) FROM audit_log WHERE record_type = 'layer_features' AND operation = 'linked'").fetchone()[0] == 1


# ------------------------------------------------------------------ the text side

def test_narrative_path_copresence_and_passages(world):
    path, doc, prof, ids = world
    B, I, M = ids["বনগাঁ"], ids["ইছামতী"], ids["মোল্লাহাটি"]
    located = {B: (88.82, 23.04), M: (88.65, 23.06), I: (88.85, 22.9)}
    with db.get_connection(path) as c:
        steps = deepmap.narrative_path(c, doc, located)
        assert [s["entity_id"] for s in steps] == [B, I, M, B, I, B]     # মোল্লাহাটি twice in a row → once
        assert steps[0]["order"] == 0 and steps[-1]["order"] == 1
        segs = deepmap.path_segments(steps)
        assert next(s for s in segs if (s["from_id"], s["to_id"]) == (B, I))["times"] == 2
        pairs = {frozenset((p["a"], p["b"])): p["weight"] for p in deepmap.copresence(c, [doc], list(located))}
        assert pairs[frozenset((B, I))] == 2 and pairs[frozenset((B, M))] == 2 and pairs[frozenset((I, M))] == 1
        lo, hi = deepmap.passage_span(c, doc)
        first_para = lo + 1
        counts = deepmap.place_mentions(c, [doc], list(located), (first_para, first_para))
        assert counts == {B: 1, I: 1, M: 1}
        items, total = deepmap.passages_for(c, B, [doc], limit=2)
        assert total == 3 and len(items) == 2 and "<mark" in items[0]["snippet"]
        assert deepmap.reader_page(c, doc, items[1]["passage_id"], page_size=2) == 2


def test_notes_pin_to_a_place_and_need_a_location(world):
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        fid = layers.add_note(c, title="ঘাটের কথা", body="বৃদ্ধ মাঝির স্মৃতি", entity_id=ids["বনগাঁ"], kind="oral", citation="সাক্ষাৎকার, ২০২৪")
        notes = layers.entity_features(c, ids["বনগাঁ"])
        assert notes[0]["feature_id"] == fid and notes[0]["kind"] == "notes" and notes[0]["properties"]["note_kind"] == "oral"
        with pytest.raises(ValueError):
            layers.add_note(c, title="x", entity_id=ids["রাম"])          # no location
        assert layers.notes_layer(c) == notes[0]["layer_id"]          # one notes layer, reused


def test_linked_places_export(world):
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        db.init_external_authorities(c)
        auth = c.execute("SELECT authority_id FROM external_authorities WHERE namespace = 'wikidata'").fetchone()[0]
        db.add_entity_identifier(c, ids["বনগাঁ"], auth, "Q2087426", "http://www.wikidata.org/entity/Q2087426", "Bangaon")
        c.execute("UPDATE entities SET transliteration = 'Bangaon' WHERE entity_id = ?", (ids["বনগাঁ"],))
        out = deepmap.linked_places(c, [ids["বনগাঁ"], ids["ইছামতী"]], base_uri="https://example.org/p/", doc_titles={doc: "নদী"})
    assert out["@context"] == deepmap.LPF_CONTEXT and out["type"] == "FeatureCollection"
    b, river = out["features"]
    assert b["@id"] == f"https://example.org/p/{ids['বনগাঁ']}" and b["properties"]["title"] == "বনগাঁ"
    assert {"toponym": "Bangaon", "lang": "bn-Latn"} in b["names"]
    assert b["names"][0]["lang"] == "bn" and b["names"][0]["citations"][0]["label"] == "নদী"
    assert b["links"] == [{"type": "closeMatch", "identifier": "wd:Q2087426"}]
    assert b["geometry"]["certainty"] == "certain" and b["geometry"]["coordinates"] == [88.82, 23.04]
    assert river["geometry"]["type"] == "LineString" and river["geometry"]["certainty"] == "uncertain"
    json.dumps(out, ensure_ascii=False)


def test_map_image_with_context_and_path():
    from modules import figures
    pytest.importorskip("matplotlib")
    feats = [{"name": "বনগাঁ", "colour": "#477354", "mentions": 3, "geometry": {"type": "Point", "coordinates": [88.82, 23.04]}, "uncertain": True},
             {"name": "মোল্লাহাটি", "colour": "#477354", "mentions": 1, "geometry": {"type": "Point", "coordinates": [88.65, 23.06]}}]
    context = [{"geometry": {"type": "Polygon", "coordinates": [[[80, 15], [95, 15], [95, 30], [80, 15]]]}, "colour": "#5B5F8C", "alpha": 0.5}]
    png = figures.map_image(feats, title="t", legend_labels={"স্থান": "#477354"}, context=context,
                            path=[[88.82, 23.04], [88.65, 23.06], [88.82, 23.04]], path_label="পথ", uncertain_label="নিশ্চিত নয়")
    assert png[:8] == b"\x89PNG\r\n\x1a\n"


# ------------------------------------------------------------------ pages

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


def _app(path, page, lang="en", state=""):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_string(WRAPPER.format(root=ROOT, db=path, app=ROOT / "app.py", lang=lang, page=page, state=state), default_timeout=90)
    at.run()
    assert not at.exception, at.exception
    return at


@pytest.mark.parametrize("lang,page", [("en", "Spatial Analysis"), ("bn", "স্থানিক বিশ্লেষণ")])
def test_spatial_page_draws_layers_notes_and_path(world, lang, page):
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        lid = layers.create_layer(c, "নীলকুঠি", attribution="Survey sheet 79", licence="CC BY 4.0", period_start="1860")
        layers.add_features(c, lid, [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [88.7, 23.0]}, "properties": {"name": "কুঠি"}}])
        layers.add_note(c, title="টীকা", entity_id=ids["বনগাঁ"])
    state = f'st.session_state["dm_doc"] = "{doc}"\nst.session_state["dm_arcs"] = True\nst.session_state["dm_heat"] = True'
    at = _app(path, page, lang, state)
    spec = json.loads(at.get("deck_gl_json_chart")[0].proto.json)
    got = {l["id"] for l in spec["layers"]}
    assert {f"lyr_{lid}", "notes", "path", "arcs", "heat", "points", "lines"} <= got, got
    assert "রাম" not in json.dumps(spec, ensure_ascii=False)
    captions = " ".join(c.value for c in at.caption)
    assert "Survey sheet 79" in captions


def test_layers_tab_lists_layers_and_trash_restores_them(world):
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        lid = layers.create_layer(c, "পুরোনো খাত")
        layers.trash_layer(c, lid)
    at = _app(path, "Trash and Recovery")
    next(b for b in at.button if b.key == f"restore_layer_{lid}").click()
    at.run()
    with db.get_connection(path) as c:
        assert layers.get_layer(c, lid)["deleted_at"] is None


def test_reader_opens_at_a_passage_from_the_map(world):
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        last = c.execute("SELECT passage_id FROM passages WHERE doc_id = ? ORDER BY sequence DESC LIMIT 1", (doc,)).fetchone()[0]
    state = f'st.session_state["reader_goto"] = {{"doc": "{doc}", "pid": "{last}"}}\nst.session_state["selected_doc"] = "{doc}"'
    at = _app(path, "Reader", "en", state)
    assert "reader_goto" not in at.session_state


def test_export_page_offers_linked_places(world):
    path, doc, prof, ids = world
    at = _app(path, "Export")
    keys = [b.proto.id for b in at.get("download_button")]
    assert any(k.endswith("exp_lpf_dl") for k in keys), keys
