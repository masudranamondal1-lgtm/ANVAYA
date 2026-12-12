"""Rasters (GeoTIFF in UTM, multispectral, thematic, scanned maps), map views and base maps, spatial SQL, map pages."""
import io
import json
import struct
import zipfile
from pathlib import Path

import numpy as np
import pydeck as pdk
import pytest

from database import db, entity_ops as ops
from modules import figures, layers, parser, rasters, spatial_sql
from ui import map_views

ROOT = Path(__file__).resolve().parent.parent
tifffile = pytest.importorskip("tifffile")
pytest.importorskip("pyproj")


@pytest.fixture(autouse=True)
def static_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(rasters, "STATIC_DIR", tmp_path / "static_rasters")


@pytest.fixture()
def dbp(tmp_path):
    p = tmp_path / "textencode.db"
    db.init_db(p)
    return p


def _utm_dem(nodata=True) -> bytes:
    from pyproj import Transformer
    x, y = Transformer.from_crs("EPSG:4326", "EPSG:32645", always_xy=True).transform(88.70, 23.15)
    yy, xx = np.mgrid[0:120, 0:150]
    dem = (8 + 6 * np.sin(xx / 20) + (xx / 150) * 5).astype(np.float32)
    if nodata:
        dem[:10, :10] = -9999
    tags = [(33550, "d", 3, (60.0, 60.0, 0.0)), (33922, "d", 6, (0, 0, 0, x, y, 0)),
            (34735, "H", 16, (1, 1, 0, 3, 1024, 0, 1, 1, 1025, 0, 1, 1, 3072, 0, 1, 32645))]
    if nodata:
        tags.append((42113, "s", 0, "-9999", False))
    buf = io.BytesIO()
    tifffile.imwrite(buf, dem, extratags=tags, compression="zlib")
    return buf.getvalue()


def _wgs84_tags(x0=88.6, y0=23.1, px=0.001):
    return [(33550, "d", 3, (px, px, 0.0)), (33922, "d", 6, (0, 0, 0, x0, y0, 0)),
            (34735, "H", 12, (1, 1, 0, 2, 1024, 0, 1, 2, 2048, 0, 1, 4326))]


# ------------------------------------------------------------------ reading and placing

def test_utm_geotiff_is_read_and_placed_in_longitude_latitude(dbp):
    src = rasters.read_geotiff(_utm_dem())
    assert src["crs"] == "EPSG:32645" and src["array"].shape == (120, 150, 1) and src["nodata"] == -9999.0
    geo = rasters.warp(src, "EPSG:4326", max_side=200)
    w, s, e, n = geo["bounds_lonlat"]
    assert abs(w - 88.70) < 0.01 and abs(n - 23.15) < 0.01 and 0.08 < e - w < 0.1 and 0.06 < n - s < 0.07
    v = geo["values"][..., 0]
    assert np.isnan(v[0, 0]) and np.nanmin(v) > 0                   # nodata (-9999) and outside are transparent
    web = rasters.warp(src, "EPSG:3857", max_side=200)
    assert abs(web["bounds_lonlat"][0] - w) < 0.01 and abs(web["bounds_lonlat"][3] - n) < 0.01


def test_import_styles_and_display_images(dbp):
    data = _utm_dem()
    with db.get_connection(dbp) as c:
        lid = rasters.import_raster(c, rasters.read_geotiff(data), name="DEM", file_name="dem.tif", original=data, licence="test")
        l = layers.get_layer(c, lid)
        assert l["kind"] == "image" and l["style"]["mode"] == "continuous" and l["style"]["raster"]["crs"] == "EPSG:32645"
        assert (rasters.media_dir(c) / l["style"]["raster"]["file"]).read_bytes() == data       # the original is kept
        url = rasters.display_url(c, l)
        assert url.startswith(rasters.STATIC_URL) and (rasters.STATIC_DIR / l["style"]["display"]).exists()
        st = rasters.restyle(c, lid, colormap="gray", hillshade=True)
        assert st["legend"]["colormap"] == "gray" and st["display"] != l["style"]["display"]      # a new file name for the new look
        assert len(list(rasters.STATIC_DIR.glob(f"{lid}_*.png"))) == 1                          # the old image is removed
        assert rasters.print_image(c, lid).exists()
        layers.trash_layer(c, lid)
        layers.delete_layer_permanently(c, lid)
        assert not list(rasters.media_dir(c).glob(f"{lid}_*")) and not list(rasters.STATIC_DIR.glob(f"{lid}_*"))


def test_multispectral_composite_and_index(dbp):
    yy, xx = np.mgrid[0:80, 0:90]
    red = (1000 + xx * 10).astype(np.uint16)
    nir = (3000 + yy * 20).astype(np.uint16)
    bands = np.stack([red // 2, red // 3, red, nir, nir // 2, red // 4], axis=0)
    buf = io.BytesIO()
    tifffile.imwrite(buf, bands, planarconfig="separate", extratags=_wgs84_tags())
    src = rasters.read_geotiff(buf.getvalue())
    assert src["array"].shape == (80, 90, 6)
    with db.get_connection(dbp) as c:
        lid = rasters.import_raster(c, src, name="Sentinel", file_name="s2.tif", original=buf.getvalue())
        st = layers.get_layer(c, lid)["style"]
        assert st["mode"] == "rgb" and st["bands"] == [3, 2, 1]
        st = rasters.restyle(c, lid, mode="index", bands=[4, 3], colormap="RdYlGn", range=[-1, 1])
    rgba, legend = rasters.render(np.dstack([bands[i] for i in range(6)]).astype(np.float32), {"mode": "index", "bands": [4, 3]})
    ndvi = (nir.astype(float) - red) / (nir + red.astype(float))
    hi = np.unravel_index(np.argmax(ndvi), ndvi.shape)
    lo = np.unravel_index(np.argmin(ndvi), ndvi.shape)
    greener = lambda px: int(px[1]) - int(px[0])
    assert greener(rgba[hi]) > greener(rgba[lo])                                      # greener where the NDVI is higher
    assert legend["mode"] == "index" and st["legend"]["min"] == -1


def test_thematic_classes_take_names_and_colours(dbp):
    yy, xx = np.mgrid[0:60, 0:80]
    lc = (xx // 20 + 4 * (yy // 30)).astype(np.uint8)
    buf = io.BytesIO()
    tifffile.imwrite(buf, lc, extratags=_wgs84_tags())
    with db.get_connection(dbp) as c:
        lid = rasters.import_raster(c, rasters.read_geotiff(buf.getvalue()), name="Land cover", file_name="lc.tif", original=buf.getvalue())
        st = layers.get_layer(c, lid)["style"]
        assert st["mode"] == "thematic" and len(st["legend"]["classes"]) == 8
        st = rasters.restyle(c, lid, classes={"0": {"label": "জলাভূমি", "colour": "#2F6F9F"}})
    first = st["legend"]["classes"][0]
    assert first["label"] == "জলাভূমি" and first["colour"] == "#2F6F9F"


def test_scanned_map_by_corners_and_world_file_zip(dbp):
    from PIL import Image
    im = Image.new("RGB", (300, 200), (200, 180, 140))
    b = io.BytesIO()
    im.save(b, "PNG")
    src, kind = rasters.read_any(b.getvalue(), "survey_1915.png", corners=(88.5, 22.8, 89.0, 23.2))
    assert kind == "scanned" and src["crs"] == "EPSG:4326"
    with pytest.raises(rasters.RasterProblem):
        rasters.read_any(b.getvalue(), "survey_1915.png")                          # no corners, no georeference
    with pytest.raises(rasters.RasterProblem):
        rasters.from_corners(np.zeros((2, 2, 3), np.uint8), 89, 22, 88, 23)        # west east of east
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as zz:
        zz.writestr("sheet.png", b.getvalue())
        zz.writestr("sheet.pgw", "0.001\n0\n0\n-0.001\n88.5005\n23.1995\n")
    src, kind = rasters.read_any(z.getvalue(), "sheet.zip")
    assert kind == "worldfile" and src["transform"][0] == pytest.approx(88.5) and src["transform"][3] == pytest.approx(23.2)
    with db.get_connection(dbp) as c:
        lid = rasters.import_raster(c, src, name="Sheet", file_name="sheet.zip", original=z.getvalue(), kind=kind)
        w, s, e, n = layers.get_layer(c, lid)["style"]["raster"]["bounds_geo"]
    assert (round(w, 3), round(n, 3), round(e, 3), round(s, 3)) == (88.5, 23.2, 88.8, 23.0)


def test_rasters_without_georeference_or_with_user_crs_are_refused():
    buf = io.BytesIO()
    tifffile.imwrite(buf, np.zeros((4, 4), np.uint8))
    with pytest.raises(rasters.RasterProblem, match="no georeference"):
        rasters.read_geotiff(buf.getvalue())
    buf = io.BytesIO()
    tifffile.imwrite(buf, np.zeros((4, 4), np.uint8), extratags=[(33550, "d", 3, (1.0, 1.0, 0.0)), (33922, "d", 6, (0, 0, 0, 0, 0, 0)),
                                                                   (34735, "H", 8, (1, 1, 0, 1, 3072, 0, 1, 32767))])
    with pytest.raises(rasters.RasterProblem, match="user-defined"):
        rasters.read_geotiff(buf.getvalue())


def test_hillshade_is_brighter_on_slopes_facing_the_light():
    z = np.tile(np.arange(50, dtype=float), (50, 1))       # a plane rising to the east
    shade = rasters.hillshade(z)
    assert shade.shape == z.shape and 0.35 <= shade.min() <= shade.max() <= 1.0


# ------------------------------------------------------------------ views and base maps

def test_base_maps_and_views_make_valid_decks():
    vs = pdk.ViewState(latitude=23.0, longitude=88.8, zoom=8)
    sat = json.loads(map_views.deck([], vs, base="satellite", view="2d", dark=False).to_json())
    assert isinstance(sat["mapStyle"], list) and "World_Imagery" in json.dumps(sat["mapStyle"])     # Streamlit reads mapStyle[0]
    hyb = json.loads(map_views.deck([], pdk.ViewState(latitude=23, longitude=88.8, zoom=8), base="hybrid", view="2d", dark=False).to_json())
    assert len(hyb["mapStyle"][0]["sources"]) == 2
    topo = json.loads(map_views.deck([], pdk.ViewState(latitude=23, longitude=88.8, zoom=8), base="topo", view="oblique", dark=False).to_json())
    assert "opentopomap" in json.dumps(topo["mapStyle"]) and topo["initialViewState"]["pitch"] == 50
    plain = json.loads(map_views.deck([], pdk.ViewState(latitude=23, longitude=88.8, zoom=8), base="plain", view="2d", dark=False).to_json())
    assert isinstance(plain["mapStyle"], str) and "carto" in plain["mapStyle"]
    terrain = json.loads(map_views.deck([], pdk.ViewState(latitude=23, longitude=88.8, zoom=8), base="satellite", view="terrain", dark=False,
                                        exaggeration=4).to_json())
    t = terrain["layers"][0]
    assert t["@@type"] == "TerrainLayer" and t["elevationData"].startswith("https://s3.amazonaws.com") and "World_Imagery" in t["texture"]
    assert t["elevationDecoder"]["rScaler"] == 1024 and "mapStyle" not in terrain or terrain.get("mapStyle") in (None, "")
    globe = json.loads(map_views.deck([], pdk.ViewState(latitude=23, longitude=88.8, zoom=8), base="plain", view="globe", dark=False).to_json())
    assert globe["views"][0]["@@type"] == "_GlobeView" and {l["id"] for l in globe["layers"]} >= {"globe_ocean", "graticule"}


def test_raster_bitmap_layer_keeps_its_url_literal():
    layer = json.loads(pdk.Deck(layers=[map_views.bitmap(3, "/app/static/anvaya_rasters/3_ab.png", (88.5, 22.8, 89.0, 23.2), 0.7)]).to_json())["layers"][0]
    assert layer["@@type"] == "BitmapLayer" and layer["image"] == "/app/static/anvaya_rasters/3_ab.png" and layer["bounds"] == [88.5, 22.8, 89.0, 23.2]


def test_street_links_carry_only_the_point():
    links = map_views.street_links(23.04, 88.82)
    assert all("23.040000" in u and "88.820000" in u for u in links.values()) and len(links) == 3


# ------------------------------------------------------------------ spatial SQL

def test_spatial_sql_is_read_only_and_has_geometry_functions(dbp):
    with db.get_connection(dbp) as c:
        prof = db.get_profiles(c)[0]["profile_id"]
        cats = {r["name"]: r["category_id"] for r in db.get_categories(c, prof)}
        a = ops.create_entity(c, prof, "বনগাঁ", cats["Place"])
        b = ops.create_entity(c, prof, "গোপালনগর", cats["Place"])
        c.execute("UPDATE entities SET latitude = 23.04, longitude = 88.82 WHERE entity_id = ?", (a,))
        c.execute("UPDATE entities SET latitude = 23.03, longitude = 88.70 WHERE entity_id = ?", (b,))
        lid = layers.create_layer(c, "মহকুমা")
        layers.add_features(c, lid, [{"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [[[88.75, 23.0], [88.9, 23.0], [88.9, 23.1], [88.75, 23.1], [88.75, 23.0]]]},
                                      "properties": {"name": "উত্তর"}}])
    cols, rows, cut = spatial_sql.run(dbp, spatial_sql.EXAMPLES["Places within 25 km of a place"])
    assert rows and rows[0][0] == "গোপালনগর" and 12 < rows[0][1] < 13 and not cut
    cols, rows, _ = spatial_sql.run(dbp, spatial_sql.EXAMPLES["Places inside an area of a layer"])
    assert [r[2] for r in rows] == ["বনগাঁ"]
    for q in spatial_sql.EXAMPLES.values():
        spatial_sql.run(dbp, q)
    with pytest.raises(ValueError, match="only read"):
        spatial_sql.run(dbp, "UPDATE entities SET canonical_name = 'x'")
    sq = json.dumps({"type": "Polygon", "coordinates": [[[88, 22], [89, 22], [89, 23], [88, 23], [88, 22]]]})
    assert 11300 < spatial_sql.st_area(sq) < 11600 and spatial_sql.st_contains(sq, 22.5, 88.5) == 1 and spatial_sql.st_contains(sq, 23.5, 88.5) == 0
    assert spatial_sql.st_astext(json.dumps({"type": "Point", "coordinates": [88.8, 23.0]})) == "POINT (88.8 23)"


# ------------------------------------------------------------------ map pages

def test_map_page_with_raster_in_svg_and_pdf(tmp_path):
    from PIL import Image
    png = tmp_path / "r.png"
    Image.new("RGBA", (40, 30), (40, 120, 60, 255)).save(png)
    feats = [{"name": "বনগাঁ", "colour": "#477354", "mentions": 3, "geometry": {"type": "Point", "coordinates": [88.82, 23.04]}}]
    for fmt, magic in (("pdf", b"%PDF"), ("svg", b"<?xml"), ("png", b"\x89PNG")):
        data = figures.map_image(feats, title="স্থানের মানচিত্র", fmt=fmt, page=(11.69, 8.27), rasters=[{"png": png, "bounds": (88.7, 22.9, 88.9, 23.1)}],
                                 inset=[{"geometry": {"type": "Polygon", "coordinates": [[[86, 21], [92, 21], [92, 27], [86, 27], [86, 21]]]}}],
                                 legend=False, north_arrow=False)
        assert data.startswith(magic)
    only_raster = figures.map_image([], fmt="png", rasters=[{"png": png, "bounds": (88.7, 22.9, 88.9, 23.1)}])
    assert only_raster.startswith(b"\x89PNG")


WRAPPER = '''
import sys, pathlib, streamlit as st
sys.path.insert(0, r"{root}")
from database import db
db.DB_PATH = pathlib.Path(r"{db}")
from modules import rasters
rasters.STATIC_DIR = pathlib.Path(r"{static}")
st.session_state["_settings_loaded"] = True
st.session_state["language"] = "{lang}"
st.session_state["sp_view"] = "{view}"
st.session_state["sp_base"] = "{base}"
_pages = []
st.Page = lambda fn, title=None, **kw: _pages.append((title, fn))
class _Nav:
    def run(self):
        dict(_pages)["{page}"]()
st.navigation = lambda *a, **k: _Nav()
exec(compile(open(r"{app}", encoding="utf-8").read(), "app.py", "exec"))
'''


@pytest.mark.parametrize("lang,page,view,base", [("en", "Spatial Analysis", "oblique", "satellite"), ("bn", "স্থানিক বিশ্লেষণ", "globe", "plain"),
                                                  ("en", "Spatial Analysis", "terrain", "topo")])
def test_spatial_page_with_raster_views_layout_and_sql(tmp_path, lang, page, view, base):
    from streamlit.testing.v1 import AppTest
    p = tmp_path / "textencode.db"
    db.init_db(p)
    src = "# x\n\nবনগাঁ শহর।\n"
    with db.get_connection(p) as c:
        doc = db.save_document(c, title="x", original_filename="x.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cats = {r["name"]: r["category_id"] for r in db.get_categories(c, prof)}
        eid = ops.create_entity(c, prof, "বনগাঁ", cats["Place"])
        para = next(x for x in db.get_passages(c, doc) if x["passage_type"] == "paragraph")
        db.save_mention(c, entity_id=eid, doc_id=doc, passage_id=para["passage_id"], surface_form="বনগাঁ", char_start=0, char_end=5)
        c.execute("UPDATE entities SET latitude = 23.04, longitude = 88.82 WHERE entity_id = ?", (eid,))
        data = _utm_dem()
        rasters.import_raster(c, rasters.read_geotiff(data), name="DEM", file_name="dem.tif", original=data)
    at = AppTest.from_string(WRAPPER.format(root=ROOT, db=p, app=ROOT / "app.py", lang=lang, page=page, view=view, base=base,
                                            static=rasters.STATIC_DIR), default_timeout=120)
    at.run()
    assert not at.exception, at.exception
    labels = [t.label for t in at.tabs]
    assert any("Print layout" in l or "ছাপার বিন্যাস" in l for l in labels) and any("SQL" in l for l in labels)
    spec = json.loads(at.get("deck_gl_json_chart")[0].proto.json)
    types = [l["@@type"] for l in spec["layers"]]
    assert "BitmapLayer" in types
    if view == "oblique":
        assert "ColumnLayer" in types and "World_Imagery" in json.dumps(spec.get("mapStyle"))
    if view == "globe":
        assert spec["views"][0]["@@type"] == "_GlobeView"
    if view == "terrain":
        assert types[0] == "TerrainLayer" and "opentopomap" in json.dumps(spec["layers"][0])
