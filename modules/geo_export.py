"""Spatial exports: places (main or every approved shape) and layers in the formats GIS tools read.

GeoJSON, KML, GPX, CSV with WKT, zipped Shapefile, GeoPackage, GML 3.2 and TopoJSON — all written locally,
in longitude/latitude (WGS 84). Z values are kept where the format can hold them; M values, which GeoJSON
cannot hold, travel in a property. Nothing here needs GDAL.
"""
from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
import struct
import tempfile
import zipfile
from pathlib import Path

from lxml import etree

FORMATS = {
    "geojson": ("GeoJSON", "geojson", "application/geo+json"),
    "gpkg": ("GeoPackage", "gpkg", "application/geopackage+sqlite3"),
    "shp": ("Shapefile (zip)", "zip", "application/zip"),
    "kml": ("KML (Google Earth)", "kml", "application/vnd.google-earth.kml+xml"),
    "gpx": ("GPX (points and lines)", "gpx", "application/gpx+xml"),
    "csv": ("CSV with WKT", "csv", "text/csv"),
    "gml": ("GML 3.2", "gml", "application/gml+xml"),
    "topojson": ("TopoJSON", "topojson", "application/json"),
}
WGS84_PRJ = ('GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",SPHEROID["WGS_1984",6378137.0,298.257223563]],'
             'PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]]')
KINDS = {"Point": "points", "MultiPoint": "points", "LineString": "lines", "MultiLineString": "lines", "Polygon": "areas",
         "MultiPolygon": "areas"}


# ------------------------------------------------------------------ what to export

def place_features(conn, *, entity_ids: list[str] | None = None, every_shape: bool = True) -> list[dict]:
    """Located places as GeoJSON features. With every_shape, one feature per approved shape (role, certainty,
    period, main or not); otherwise the main location only."""
    from modules import locations
    q = """SELECT e.entity_id, e.canonical_name, e.alt_names, e.transliteration, c.name AS category,
                  (SELECT COUNT(*) FROM mentions m WHERE m.entity_id = e.entity_id AND m.deleted_at IS NULL) AS mentions,
                  (SELECT GROUP_CONCAT(ei.external_uri, ' ') FROM entity_identifiers ei WHERE ei.entity_id = e.entity_id) AS links
           FROM entities e JOIN entity_categories c ON c.category_id = e.category_id
           WHERE e.deleted_at IS NULL AND (e.latitude IS NOT NULL OR (e.geometry_json IS NOT NULL AND e.geometry_json <> ''))"""
    args: list = []
    if entity_ids is not None:
        if not entity_ids:
            return []
        q += f" AND e.entity_id IN ({', '.join('?' for _ in entity_ids)})"
        args = list(entity_ids)
    try:
        rows = conn.execute(q + " ORDER BY e.canonical_name", args).fetchall()
    except sqlite3.OperationalError:                     # a database without the identifier table
        rows = conn.execute(q.replace(",\n                  (SELECT GROUP_CONCAT(ei.external_uri, ' ') FROM entity_identifiers ei WHERE ei.entity_id = e.entity_id) AS links", ", '' AS links")
                            + " ORDER BY e.canonical_name", args).fetchall()
    out = []
    for r in rows:
        base = {"entity_id": r["entity_id"], "name": r["canonical_name"], "alt_names": r["alt_names"] or "",
                "transliteration": r["transliteration"] or "", "category": r["category"], "mentions": r["mentions"],
                "links": r["links"] or ""}
        shapes = locations.geometries(conn, r["entity_id"])
        if not every_shape:
            shapes = shapes[:1]
        for g in shapes:
            out.append({"type": "Feature", "geometry": g["geometry"],
                        "properties": {**base, "role": g["role"], "main": bool(g["is_primary"]), "certainty": g["certainty"] or "",
                                       "valid_from": g["valid_from"] or "", "valid_to": g["valid_to"] or "", "source": g["source"] or ""}})
    return out


# ------------------------------------------------------------------ shared helpers

def _positions(c):
    if c and isinstance(c[0], (int, float)):
        yield c
    else:
        for x in c or []:
            yield from _positions(x)


def has_z(geom: dict) -> bool:
    return any(len(p) >= 3 for p in _positions(geom.get("coordinates")))


def bbox(features: list[dict]) -> tuple[float, float, float, float] | None:
    pts = [p for f in features for p in _positions(f["geometry"]["coordinates"])]
    if not pts:
        return None
    return min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)


def _scalar(v):
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    return json.dumps(v, ensure_ascii=False)


def _fmt(v: float) -> str:
    return repr(round(float(v), 8)).rstrip("0").rstrip(".") if isinstance(v, float) else str(v)


def to_wkt(geom: dict) -> str:
    t, c = geom["type"], geom["coordinates"]
    z = " Z" if has_z(geom) else ""

    def pt(p):
        return " ".join(_fmt(v) for v in p[:3])

    def seq(ps):
        return "(" + ", ".join(pt(p) for p in ps) + ")"

    def poly(rings):
        return "(" + ", ".join(seq(r) for r in rings) + ")"
    if t == "Point":
        return f"POINT{z} ({pt(c)})"
    if t == "MultiPoint":
        return f"MULTIPOINT{z} (" + ", ".join(f"({pt(p)})" for p in c) + ")"
    if t == "LineString":
        return f"LINESTRING{z} {seq(c)}"
    if t == "MultiLineString":
        return f"MULTILINESTRING{z} (" + ", ".join(seq(l) for l in c) + ")"
    if t == "Polygon":
        return f"POLYGON{z} {poly(c)}"
    if t == "MultiPolygon":
        return f"MULTIPOLYGON{z} (" + ", ".join(poly(p) for p in c) + ")"
    raise ValueError(t)


def to_wkb(geom: dict) -> bytes:
    """ISO WKB, little-endian; Z kept (type + 1000)."""
    z = has_z(geom)
    codes = {"Point": 1, "LineString": 2, "Polygon": 3, "MultiPoint": 4, "MultiLineString": 5, "MultiPolygon": 6}

    def head(kind):
        return struct.pack("<BI", 1, codes[kind] + (1000 if z else 0))

    def pt(p):
        return struct.pack("<ddd", p[0], p[1], p[2] if len(p) > 2 else 0.0) if z else struct.pack("<dd", p[0], p[1])

    def seq(ps):
        return struct.pack("<I", len(ps)) + b"".join(pt(p) for p in ps)

    def poly(rings):
        return struct.pack("<I", len(rings)) + b"".join(seq(r) for r in rings)
    t, c = geom["type"], geom["coordinates"]
    if t == "Point":
        return head(t) + pt(c)
    if t == "LineString":
        return head(t) + seq(c)
    if t == "Polygon":
        return head(t) + poly(c)
    single = {"MultiPoint": "Point", "MultiLineString": "LineString", "MultiPolygon": "Polygon"}[t]
    return head(t) + struct.pack("<I", len(c)) + b"".join(to_wkb({"type": single, "coordinates": part}) for part in c)


# ------------------------------------------------------------------ writers

def write(fmt: str, features: list[dict], name: str = "anvaya_places") -> tuple[bytes, str, str, list[str]]:
    """(data, file name, MIME type, notes about what the format could not hold)."""
    if fmt not in FORMATS:
        raise ValueError(fmt)
    if not features:
        raise ValueError("Nothing to export: no feature has a location.")
    label, ext, mime = FORMATS[fmt]
    data, notes = {"geojson": geojson, "kml": kml, "gpx": gpx, "csv": csv_wkt, "shp": shapefile_zip, "gpkg": geopackage,
                   "gml": gml, "topojson": topojson}[fmt](features, name)
    return data, f"{name}.{ext}", mime, notes


def geojson(features, name):
    fc = {"type": "FeatureCollection", "name": name, "features": [
        {"type": "Feature", "geometry": f["geometry"], "properties": {k: _scalar(v) if k != "m_values" else v for k, v in f["properties"].items()}}
        for f in features]}
    return json.dumps(fc, ensure_ascii=False, indent=1).encode("utf-8"), []


def csv_wkt(features, name):
    from modules import locations
    keys = list(dict.fromkeys(k for f in features for k in f["properties"]))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(keys + ["latitude", "longitude", "wkt"])
    for f in features:
        lat, lon = locations.representative_point(f["geometry"]) or (None, None)
        w.writerow([_scalar(f["properties"].get(k)) for k in keys] + [lat, lon, to_wkt(f["geometry"])])
    return ("﻿" + buf.getvalue()).encode("utf-8"), []


KML_NS = "http://www.opengis.net/kml/2.2"


def kml(features, name):
    E = lambda tag, text=None, **a: _el(f"{{{KML_NS}}}{tag}", text, **a)
    root = etree.Element(f"{{{KML_NS}}}kml", nsmap={None: KML_NS})
    doc = etree.SubElement(root, f"{{{KML_NS}}}Document")
    doc.append(E("name", name))

    def coords(ps):
        return " ".join(",".join(_fmt(v) for v in p[:3]) for p in ps)

    def geom_el(g):
        t, c = g["type"], g["coordinates"]
        z = has_z(g)
        if t == "Point":
            el = E("Point")
            if z:
                el.append(E("altitudeMode", "absolute"))
            el.append(E("coordinates", coords([c])))
            return el
        if t == "LineString":
            el = E("LineString")
            if z:
                el.append(E("altitudeMode", "absolute"))
            el.append(E("coordinates", coords(c)))
            return el
        if t == "Polygon":
            el = E("Polygon")
            if z:
                el.append(E("altitudeMode", "absolute"))
            for i, ring in enumerate(c):
                b = E("outerBoundaryIs" if i == 0 else "innerBoundaryIs")
                lr = E("LinearRing")
                lr.append(E("coordinates", coords(ring)))
                b.append(lr)
                el.append(b)
            return el
        multi = E("MultiGeometry")
        single = {"MultiPoint": "Point", "MultiLineString": "LineString", "MultiPolygon": "Polygon"}[t]
        for part in c:
            multi.append(geom_el({"type": single, "coordinates": part}))
        return multi
    for f in features:
        pm = E("Placemark")
        p = f["properties"]
        pm.append(E("name", str(p.get("name") or "")))
        ext = E("ExtendedData")
        for k, v in p.items():
            d = E("Data", name=str(k))
            d.append(E("value", "" if v is None else str(_scalar(v))))
            ext.append(d)
        pm.append(ext)
        if p.get("valid_from") or p.get("valid_to"):
            span = E("TimeSpan")
            if p.get("valid_from"):
                span.append(E("begin", str(p["valid_from"])))
            if p.get("valid_to"):
                span.append(E("end", str(p["valid_to"])))
            pm.append(span)
        pm.append(geom_el(f["geometry"]))
        doc.append(pm)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True), []


def _el(tag, text=None, **attrs):
    el = etree.Element(tag, **attrs)
    if text is not None:
        el.text = text
    return el


GPX_NS = "http://www.topografix.com/GPX/1/1"


def gpx(features, name):
    root = etree.Element(f"{{{GPX_NS}}}gpx", nsmap={None: GPX_NS}, version="1.1", creator="ANVAYA")
    skipped = 0

    def wpt(p, nm, desc):
        el = etree.SubElement(root, f"{{{GPX_NS}}}wpt", lat=_fmt(p[1]), lon=_fmt(p[0]))
        if len(p) > 2:
            etree.SubElement(el, f"{{{GPX_NS}}}ele").text = _fmt(p[2])
        etree.SubElement(el, f"{{{GPX_NS}}}name").text = nm
        if desc:
            etree.SubElement(el, f"{{{GPX_NS}}}desc").text = desc
    tracks = []
    for f in features:
        g, p = f["geometry"], f["properties"]
        nm, desc = str(p.get("name") or ""), str(p.get("role") or p.get("category") or "")
        if g["type"] == "Point":
            wpt(g["coordinates"], nm, desc)
        elif g["type"] == "MultiPoint":
            for c in g["coordinates"]:
                wpt(c, nm, desc)
        elif g["type"] in ("LineString", "MultiLineString"):
            tracks.append((nm, desc, [g["coordinates"]] if g["type"] == "LineString" else g["coordinates"]))
        else:
            skipped += 1
    for nm, desc, segs in tracks:                    # the GPX schema puts every wpt before the tracks
        trk = etree.SubElement(root, f"{{{GPX_NS}}}trk")
        etree.SubElement(trk, f"{{{GPX_NS}}}name").text = nm
        if desc:
            etree.SubElement(trk, f"{{{GPX_NS}}}desc").text = desc
        for seg in segs:
            s = etree.SubElement(trk, f"{{{GPX_NS}}}trkseg")
            for c in seg:
                tp = etree.SubElement(s, f"{{{GPX_NS}}}trkpt", lat=_fmt(c[1]), lon=_fmt(c[0]))
                if len(c) > 2:
                    etree.SubElement(tp, f"{{{GPX_NS}}}ele").text = _fmt(c[2])
    notes = [f"{skipped} areas left out: GPX holds only points and lines."] if skipped else []
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True), notes


GML_NS = "http://www.opengis.net/gml/3.2"
OGR_NS = "http://ogr.maptools.org/"
CRS84 = "http://www.opengis.net/def/crs/OGC/1.3/CRS84"


def gml(features, name):
    layer = re.sub(r"[^A-Za-z0-9_]", "_", name) or "features"
    root = etree.Element(f"{{{OGR_NS}}}FeatureCollection", nsmap={"ogr": OGR_NS, "gml": GML_NS})
    counter = iter(range(1, 10 ** 9))

    def gid():
        return f"{layer}.g{next(counter)}"

    def pos_list(ps, dim):
        return " ".join(" ".join(_fmt(v) for v in (list(p[:3]) + [0.0] * (dim - len(p[:3])))[:dim]) for p in ps)

    def geom_el(g):
        t, c = g["type"], g["coordinates"]
        dim = 3 if has_z(g) else 2
        attrs = {f"{{{GML_NS}}}id": gid(), "srsName": CRS84, "srsDimension": str(dim)}
        if t == "Point":
            el = etree.Element(f"{{{GML_NS}}}Point", **attrs)
            etree.SubElement(el, f"{{{GML_NS}}}pos").text = pos_list([c], dim)
            return el
        if t == "LineString":
            el = etree.Element(f"{{{GML_NS}}}LineString", **attrs)
            etree.SubElement(el, f"{{{GML_NS}}}posList").text = pos_list(c, dim)
            return el
        if t == "Polygon":
            el = etree.Element(f"{{{GML_NS}}}Polygon", **attrs)
            for i, ring in enumerate(c):
                b = etree.SubElement(el, f"{{{GML_NS}}}{'exterior' if i == 0 else 'interior'}")
                lr = etree.SubElement(b, f"{{{GML_NS}}}LinearRing")
                etree.SubElement(lr, f"{{{GML_NS}}}posList").text = pos_list(ring, dim)
            return el
        single = {"MultiPoint": "Point", "MultiLineString": "LineString", "MultiPolygon": "Polygon"}[t]
        names = {"MultiPoint": ("MultiPoint", "pointMember"), "MultiLineString": ("MultiCurve", "curveMember"),
                 "MultiPolygon": ("MultiSurface", "surfaceMember")}[t]
        el = etree.Element(f"{{{GML_NS}}}{names[0]}", **attrs)
        for part in c:
            m = etree.SubElement(el, f"{{{GML_NS}}}{names[1]}")
            m.append(geom_el({"type": single, "coordinates": part}))
        return el
    for i, f in enumerate(features, 1):
        member = etree.SubElement(root, f"{{{OGR_NS}}}featureMember")
        feat = etree.SubElement(member, f"{{{OGR_NS}}}{layer}", **{f"{{{GML_NS}}}id": f"{layer}.{i}"})
        gp = etree.SubElement(feat, f"{{{OGR_NS}}}geometryProperty")
        gp.append(geom_el(f["geometry"]))
        for k, v in f["properties"].items():
            tag = re.sub(r"[^A-Za-z0-9_]", "_", str(k))
            if not tag or tag[0].isdigit():
                tag = "p_" + tag
            etree.SubElement(feat, f"{{{OGR_NS}}}{tag}").text = "" if v is None else str(_scalar(v))
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True), []


def topojson(features, name):
    """A valid, unquantised TopoJSON topology (arcs are not shared between features)."""
    arcs: list = []

    def arc(ps):
        arcs.append([list(p[:2]) for p in ps])
        return len(arcs) - 1
    geoms = []
    for f in features:
        g, t = f["geometry"], f["geometry"]["type"]
        c = g["coordinates"]
        if t == "Point":
            obj = {"type": "Point", "coordinates": list(c[:2])}
        elif t == "MultiPoint":
            obj = {"type": "MultiPoint", "coordinates": [list(p[:2]) for p in c]}
        elif t == "LineString":
            obj = {"type": "LineString", "arcs": [arc(c)]}
        elif t == "MultiLineString":
            obj = {"type": "MultiLineString", "arcs": [[arc(l)] for l in c]}
        elif t == "Polygon":
            obj = {"type": "Polygon", "arcs": [[arc(r)] for r in c]}
        else:
            obj = {"type": "MultiPolygon", "arcs": [[[arc(r)] for r in poly] for poly in c]}
        obj["properties"] = {k: _scalar(v) for k, v in f["properties"].items()}
        geoms.append(obj)
    key = re.sub(r"[^A-Za-z0-9_]", "_", name) or "features"
    topo = {"type": "Topology", "bbox": list(bbox(features)), "objects": {key: {"type": "GeometryCollection", "geometries": geoms}},
            "arcs": arcs}
    return json.dumps(topo, ensure_ascii=False).encode("utf-8"), []


# ------------------------------------------------------------------ Shapefile and GeoPackage

def _fields(features) -> list[tuple[str, str]]:
    """(property key, unique Shapefile/GeoPackage-safe field name of at most 10 characters)."""
    seen, out = set(), []
    for k in dict.fromkeys(k for f in features for k in f["properties"]):
        base = re.sub(r"[^A-Za-z0-9_]", "_", str(k))[:10] or "field"
        n, i = base, 1
        while n.lower() in seen:
            i += 1
            n = f"{base[:10 - len(str(i))]}{i}"
        seen.add(n.lower())
        out.append((k, n))
    return out


def _signed_area(ring) -> float:
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:]))


def _shp_rings(polys):
    """Shapefile wants outer rings clockwise and holes counter-clockwise."""
    out = []
    for poly in polys:
        for i, ring in enumerate(poly):
            cw = _signed_area(ring) < 0
            want_cw = i == 0
            out.append(ring if cw == want_cw else list(reversed(ring)))
    return out


def shapefile_zip(features, name):
    import shapefile
    groups: dict[str, list[dict]] = {}
    for f in features:
        groups.setdefault(KINDS[f["geometry"]["type"]], []).append(f)
    fields = _fields(features)
    out = io.BytesIO()
    notes = []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for kind, feats in groups.items():
            zed = any(has_z(f["geometry"]) for f in feats)
            multi = any(f["geometry"]["type"] == "MultiPoint" for f in feats)
            if kind == "points":
                stype = (shapefile.MULTIPOINTZ if zed else shapefile.MULTIPOINT) if multi else (shapefile.POINTZ if zed else shapefile.POINT)
            elif kind == "lines":
                stype = shapefile.POLYLINEZ if zed else shapefile.POLYLINE
            else:
                stype = shapefile.POLYGONZ if zed else shapefile.POLYGON
            shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
            w = shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=stype, encoding="utf-8")
            for _, fname in fields:
                w.field(fname, "C", size=254)
            for f in feats:
                g, c = f["geometry"], f["geometry"]["coordinates"]
                z3 = lambda ps: [list(p[:2]) + [p[2] if len(p) > 2 else 0.0] for p in ps]
                if kind == "points":
                    pts = [c] if g["type"] == "Point" else c
                    if multi:
                        (w.multipointz if zed else w.multipoint)(z3(pts) if zed else [p[:2] for p in pts])
                    elif zed:
                        w.pointz(c[0], c[1], c[2] if len(c) > 2 else 0.0)
                    else:
                        w.point(c[0], c[1])
                elif kind == "lines":
                    parts = [c] if g["type"] == "LineString" else c
                    (w.linez if zed else w.line)([z3(p) if zed else [q[:2] for q in p] for p in parts])
                else:
                    rings = _shp_rings([c] if g["type"] == "Polygon" else c)
                    (w.polyz if zed else w.poly)([z3(r) if zed else [q[:2] for q in r] for r in rings])
                w.record(*[("" if f["properties"].get(k) is None else str(_scalar(f["properties"].get(k))))[:254] for k, _ in fields])
            w.close()
            stem = f"{name}_{kind}"
            z.writestr(f"{stem}.shp", shp.getvalue())
            z.writestr(f"{stem}.shx", shx.getvalue())
            z.writestr(f"{stem}.dbf", dbf.getvalue())
            z.writestr(f"{stem}.prj", WGS84_PRJ)
            z.writestr(f"{stem}.cpg", "UTF-8")
        renamed = [f"{k} → {n}" for k, n in fields if str(k) != n]
        if renamed:
            notes.append("Shapefile field names are limited to 10 Latin characters: " + "; ".join(renamed))
    return out.getvalue(), notes


def _gpkg_header(geom: dict) -> bytes:
    pts = list(_positions(geom["coordinates"]))
    minx, maxx = min(p[0] for p in pts), max(p[0] for p in pts)
    miny, maxy = min(p[1] for p in pts), max(p[1] for p in pts)
    return b"GP" + bytes([0, 0b00000011]) + struct.pack("<i", 4326) + struct.pack("<dddd", minx, maxx, miny, maxy)


def geopackage(features, name):
    fields = _fields(features)
    groups: dict[str, list[dict]] = {}
    for f in features:
        groups.setdefault(KINDS[f["geometry"]["type"]], []).append(f)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "out.gpkg"
        conn = sqlite3.connect(path)
        try:
            conn.execute("PRAGMA application_id = 1196444487")
            conn.execute("PRAGMA user_version = 10300")
            conn.execute("""CREATE TABLE gpkg_spatial_ref_sys (srs_name TEXT NOT NULL, srs_id INTEGER NOT NULL PRIMARY KEY,
                            organization TEXT NOT NULL, organization_coordsys_id INTEGER NOT NULL, definition TEXT NOT NULL, description TEXT)""")
            conn.executemany("INSERT INTO gpkg_spatial_ref_sys VALUES (?, ?, ?, ?, ?, ?)", [
                ("WGS 84 geodetic", 4326, "EPSG", 4326, 'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563]],'
                 'PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433],AUTHORITY["EPSG","4326"]]', "longitude/latitude"),
                ("Undefined cartesian SRS", -1, "NONE", -1, "undefined", None), ("Undefined geographic SRS", 0, "NONE", 0, "undefined", None)])
            conn.execute("""CREATE TABLE gpkg_contents (table_name TEXT NOT NULL PRIMARY KEY, data_type TEXT NOT NULL, identifier TEXT UNIQUE,
                            description TEXT DEFAULT '', last_change DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
                            min_x DOUBLE, min_y DOUBLE, max_x DOUBLE, max_y DOUBLE, srs_id INTEGER REFERENCES gpkg_spatial_ref_sys(srs_id))""")
            conn.execute("""CREATE TABLE gpkg_geometry_columns (table_name TEXT NOT NULL, column_name TEXT NOT NULL, geometry_type_name TEXT NOT NULL,
                            srs_id INTEGER NOT NULL, z TINYINT NOT NULL, m TINYINT NOT NULL, PRIMARY KEY (table_name, column_name))""")
            for kind, feats in groups.items():
                table = re.sub(r"[^A-Za-z0-9_]", "_", f"{name}_{kind}")
                zed = 1 if any(has_z(f["geometry"]) for f in feats) else 0
                multi = any(f["geometry"]["type"].startswith("Multi") for f in feats)
                gtype = {"points": "POINT", "lines": "LINESTRING", "areas": "POLYGON"}[kind]
                if multi:                                # single parts become one-part multi shapes, so the table has one type
                    gtype = "MULTI" + gtype
                    feats = [f if f["geometry"]["type"].startswith("Multi") else
                             {**f, "geometry": {"type": "Multi" + f["geometry"]["type"], "coordinates": [f["geometry"]["coordinates"]]}}
                             for f in feats]
                cols = ", ".join(f'"{n}" TEXT' for _, n in fields)
                conn.execute(f'CREATE TABLE "{table}" (fid INTEGER PRIMARY KEY AUTOINCREMENT, geom {gtype}, {cols})')
                for f in feats:
                    blob = _gpkg_header(f["geometry"]) + to_wkb(f["geometry"])
                    vals = [None if f["properties"].get(k) is None else str(_scalar(f["properties"].get(k))) for k, _ in fields]
                    conn.execute(f'INSERT INTO "{table}" (geom, {", ".join(chr(34) + n + chr(34) for _, n in fields)}) '
                                 f'VALUES (?, {", ".join("?" for _ in fields)})', [blob] + vals)
                b = bbox(feats)
                conn.execute("INSERT INTO gpkg_contents (table_name, data_type, identifier, min_x, min_y, max_x, max_y, srs_id) "
                             "VALUES (?, 'features', ?, ?, ?, ?, ?, 4326)", (table, table, *b))
                conn.execute("INSERT INTO gpkg_geometry_columns VALUES (?, 'geom', ?, 4326, ?, 0)", (table, gtype, zed))
            conn.commit()
        finally:
            conn.close()
        return path.read_bytes(), []
