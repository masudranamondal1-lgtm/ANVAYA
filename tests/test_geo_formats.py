"""Vector types (Z, M, TIN) on import, value colours, TIN from points, and every spatial export format read back."""
import io
import json
import sqlite3
import zipfile
from pathlib import Path

import pytest
from lxml import etree

from database import db, entity_ops as ops
from modules import geo_export, geo_import, layers, locations, parser

ROOT = Path(__file__).resolve().parent.parent

FEATS = [
    {"type": "Feature", "geometry": {"type": "Point", "coordinates": [88.82, 23.04, 9.0]}, "properties": {"name": "বনগাঁ", "main": True}},
    {"type": "Feature", "geometry": {"type": "MultiLineString", "coordinates": [[[88.9, 22.6], [88.8, 22.9]], [[88.7, 23.0], [88.6, 23.1]]]},
     "properties": {"name": "ইছামতী", "valid_from": "1860", "valid_to": "1947"}},
    {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [[[88.7, 23.0], [88.9, 23.0], [88.9, 23.1], [88.7, 23.1], [88.7, 23.0]],
                                                                       [[88.75, 23.02], [88.8, 23.02], [88.8, 23.05], [88.75, 23.02]]]},
     "properties": {"name": "মহকুমা", "a very long property name": "x"}},
    {"type": "Feature", "geometry": {"type": "MultiPoint", "coordinates": [[88.0, 22.0], [89.0, 23.0]]}, "properties": {"name": "ঘাট"}},
]


# ------------------------------------------------------------------ reading Z, M and TIN

def test_wkt_keeps_z_carries_m_and_reads_surfaces():
    assert geo_import.parse_wkt("POINT Z (88.8 23.0 12)")["coordinates"] == [88.8, 23.0, 12.0]
    g = geo_import.parse_wkt("LINESTRING M (88.9 22.6 0, 88.8 22.9 35.2)")
    assert g["coordinates"] == [[88.9, 22.6], [88.8, 22.9]] and g["_m"] == [0.0, 35.2]
    g = geo_import.parse_wkt("LINESTRING ZM (88.9 22.6 5 0, 88.8 22.9 7 35.2)")
    assert g["coordinates"][1] == [88.8, 22.9, 7.0] and g["_m"] == [0.0, 35.2]
    tin = geo_import.parse_wkt("TIN Z (((0 0 1, 1 0 2, 0 1 3, 0 0 1)), ((1 0 2, 1 1 4, 0 1 3, 1 0 2)))")
    assert tin["type"] == "MultiPolygon" and len(tin["coordinates"]) == 2 and tin["_surface"] == "TIN"
    assert geo_import.parse_wkt("SRID=4326;MULTIPOINT ((88 22), (89 23))")["type"] == "MultiPoint"
    with pytest.raises(ValueError):
        geo_import.parse_wkt("SRID=32645;POINT (500000 2500000)")


def test_csv_with_m_values_keeps_them_as_a_property():
    data = 'name,wkt\nরুট,"LINESTRING M (88.9 22.6 0, 88.8 22.9 35.2)"\nজমি,"TIN Z (((88 22 1, 88.1 22 2, 88 22.1 3, 88 22 1)))"\n'.encode()
    feats = geo_import.read(data, "r.csv")
    assert feats[0]["properties"]["m_values"] == [0.0, 35.2] and "_m" not in feats[0]["geometry"]
    assert feats[1]["properties"]["surface"] == "TIN" and feats[1]["geometry"]["type"] == "MultiPolygon"


def test_wkb_z_m_and_tin():
    import struct
    # LineString ZM (ISO 3002): two points
    b = struct.pack("<BII", 1, 3002, 2) + struct.pack("<dddd", 88.9, 22.6, 5, 0) + struct.pack("<dddd", 88.8, 22.9, 7, 35.2)
    g = geo_import.parse_wkb(b)
    assert g["coordinates"] == [[88.9, 22.6, 5.0], [88.8, 22.9, 7.0]] and g["_m"] == [0.0, 35.2]
    tri = struct.pack("<BII", 1, 1017, 1) + struct.pack("<I", 4) + b"".join(struct.pack("<ddd", *p) for p in [(0, 0, 1), (1, 0, 2), (0, 1, 3), (0, 0, 1)])
    tin = struct.pack("<BII", 1, 1016, 1) + tri
    g = geo_import.parse_wkb(tin)
    assert g["type"] == "MultiPolygon" and g["_surface"] == "TIN" and g["coordinates"][0][0][1] == [1.0, 0.0, 2.0]


def test_kml_altitude_and_gpx_elevation_are_kept():
    kml = b'<kml xmlns="http://www.opengis.net/kml/2.2"><Placemark><name>a</name><Point><coordinates>88.8,23.0,15</coordinates></Point></Placemark></kml>'
    assert geo_import.read(kml, "a.kml")[0]["geometry"]["coordinates"] == [88.8, 23.0, 15.0]
    gpx = b'<gpx xmlns="http://www.topografix.com/GPX/1/1"><wpt lat="23.0" lon="88.8"><ele>7.5</ele><name>g</name></wpt></gpx>'
    assert geo_import.read(gpx, "a.gpx")[0]["geometry"]["coordinates"] == [88.8, 23.0, 7.5]


# ------------------------------------------------------------------ writing every format

@pytest.mark.parametrize("fmt", ["geojson", "gpkg", "shp", "kml", "gpx", "csv"])
def test_export_and_read_back(fmt):
    data, name, mime, notes = geo_export.write(fmt, FEATS, "anvaya_places")
    assert name.endswith(geo_export.FORMATS[fmt][1]) and mime == geo_export.FORMATS[fmt][2]
    back = geo_import.read(data, name if fmt != "shp" else "places.zip")
    names = {f["properties"].get("name") for f in back}
    if fmt == "gpx":
        assert names == {"বনগাঁ", "ইছামতী", "ঘাট"} and notes and "1 areas" in notes[0]
    else:
        assert {"বনগাঁ", "ইছামতী", "মহকুমা", "ঘাট"} <= names
    point = next(f for f in back if f["properties"].get("name") == "বনগাঁ")
    c = point["geometry"]["coordinates"]
    c = c[0] if isinstance(c[0], list) else c         # GeoPackage and Shapefile keep one type per table: points as one-part multipoints
    assert c[:2] == [88.82, 23.04] and c[2] == 9.0       # height kept
    if fmt == "shp":
        assert "a_very_lon" in json.dumps([f["properties"] for f in back]) and any("10 Latin characters" in n for n in notes)


def test_geopackage_is_a_valid_geopackage():
    data = geo_export.write("gpkg", FEATS)[0]
    path = Path(__import__("tempfile").mkdtemp()) / "p.gpkg"
    path.write_bytes(data)
    c = sqlite3.connect(path)
    assert c.execute("PRAGMA application_id").fetchone()[0] == 1196444487
    cols = c.execute("SELECT table_name, geometry_type_name, srs_id, z FROM gpkg_geometry_columns ORDER BY table_name").fetchall()
    assert [r[1] for r in cols] == ["POLYGON", "MULTILINESTRING", "MULTIPOINT"] and all(r[2] == 4326 for r in cols)
    assert dict((r[0], r[3]) for r in cols)["anvaya_places_points"] == 1
    assert c.execute("SELECT COUNT(*) FROM gpkg_contents WHERE srs_id = 4326").fetchone()[0] == 3


def test_shapefile_rings_follow_the_shapefile_rule():
    data = geo_export.write("shp", FEATS)[0]
    import shapefile
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = sorted(z.namelist())
        assert {"anvaya_places_areas.prj", "anvaya_places_areas.cpg"} <= set(names)
        r = shapefile.Reader(shp=io.BytesIO(z.read("anvaya_places_areas.shp")), shx=io.BytesIO(z.read("anvaya_places_areas.shx")),
                             dbf=io.BytesIO(z.read("anvaya_places_areas.dbf")), encoding="utf-8")
        shape = r.shape(0)
    parts = list(shape.parts) + [len(shape.points)]
    rings = [shape.points[a:b] for a, b in zip(parts, parts[1:])]
    assert geo_export._signed_area(rings[0]) < 0 < geo_export._signed_area(rings[1])   # outer clockwise, hole counter-clockwise


def test_gml_and_topojson_are_well_formed():
    data = geo_export.write("gml", FEATS)[0]
    root = etree.fromstring(data)
    gml = "{http://www.opengis.net/gml/3.2}"
    assert len(root) == 4 and root.find(f".//{gml}Point/{gml}pos").text == "88.82 23.04 9"
    assert root.find(f".//{gml}MultiCurve") is not None and root.find(f".//{gml}Polygon/{gml}interior") is not None
    ids = [e.get(f"{gml}id") for e in root.iter() if e.get(f"{gml}id")]
    assert len(ids) == len(set(ids))                                            # gml:id must be unique
    topo = json.loads(geo_export.write("topojson", FEATS)[0])
    assert topo["type"] == "Topology" and len(topo["objects"]["anvaya_places"]["geometries"]) == 4
    poly = next(g for g in topo["objects"]["anvaya_places"]["geometries"] if g["type"] == "Polygon")
    assert len(poly["arcs"]) == 2 and all(isinstance(a[0], int) for a in poly["arcs"])


def test_wkt_writer_round_trips():
    for f in FEATS:
        g = geo_import.parse_wkt(geo_export.to_wkt(f["geometry"]))
        assert g["type"] == f["geometry"]["type"] and g["coordinates"] == json.loads(json.dumps(f["geometry"]["coordinates"]))


def test_nothing_to_export_is_said_plainly():
    with pytest.raises(ValueError, match="Nothing to export"):
        geo_export.write("kml", [])


# ------------------------------------------------------------------ places, layers, TIN

@pytest.fixture()
def world(tmp_path):
    path = tmp_path / "textencode.db"
    db.init_db(path)
    src = "# x\n\nবনগাঁ শহর।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="x", original_filename="x.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cats = {r["name"]: r["category_id"] for r in db.get_categories(c, prof)}
        eid = ops.create_entity(c, prof, "বনগাঁ", cats["Place"])
    return path, eid


def test_place_features_every_shape_or_main_only(world):
    path, eid = world
    with db.get_connection(path) as c:
        locations.add_geometry(c, eid, locations.point(23.04, 88.82), role="settlement", source="test")
        locations.add_geometry(c, eid, FEATS[2]["geometry"], role="administrative", source="test", valid_from="1905")
        every = geo_export.place_features(c)
        main = geo_export.place_features(c, every_shape=False)
    assert [(f["properties"]["role"], f["properties"]["main"]) for f in every] == [("settlement", True), ("administrative", False)]
    assert len(main) == 1 and every[1]["properties"]["valid_from"] == "1905" and every[0]["properties"]["name"] == "বনগাঁ"


def test_colour_by_value_and_tin_from_points(world):
    path, eid = world
    pts = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [88.0 + i * 0.1, 22.0 + (i % 3) * 0.1]},
            "properties": {"name": f"p{i}", "depth": str(i * 2)}} for i in range(9)]
    with db.get_connection(path) as c:
        lid = layers.create_layer(c, "গভীরতা", licence="CC BY 4.0")
        layers.add_features(c, lid, pts)
        feats = layers.features(c, lid)
        assert layers.numeric_fields(feats) == ["depth"]
        fc = layers.feature_collection(c, lid)
        assert layers.colour_by(fc, "depth") == (0.0, 16.0)
        light, dark = fc["features"][0]["properties"]["_fill"], fc["features"][-1]["properties"]["_fill"]
        assert sum(light[:3]) > sum(dark[:3])                                    # low values light, high values dark
        tin = layers.tin_from_points(c, lid, "depth")
        t = layers.get_layer(c, tin)
        tri = layers.features(c, tin)
        with pytest.raises(ValueError):
            layers.tin_from_points(c, lid, "name")
    assert t["style"]["colour_by"] == "value" and t["licence"] == "CC BY 4.0" and "Delaunay" in t["source_detail"]
    assert len(tri) >= 7 and all(len(f["geometry"]["coordinates"][0]) == 4 and len(f["geometry"]["coordinates"][0][0]) == 3 for f in tri)


def test_linked_layer_features_become_candidates(world):
    path, eid = world
    with db.get_connection(path) as c:
        lid = layers.create_layer(c, "১৯১১ মানচিত্র", period_start="1911")
        layers.add_features(c, lid, [FEATS[2]])
        fid = layers.features(c, lid)[0]["feature_id"]
        layers.link_feature(c, fid, eid)
        assert layers.offer_as_locations(c, lid) == 1 and layers.offer_as_locations(c, lid) == 0
        cand = locations.candidates(c, eid)[0]
    assert cand["source"] == "layer" and cand["geometry_type"] == "Polygon" and "1911" in cand["description"]
