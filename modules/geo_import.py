"""Read vector files into GeoJSON features: GeoJSON, CSV (lat/lon or WKT), KML/KMZ, GPX, zipped Shapefile, GeoPackage.

Everything is read locally. Coordinates must be longitude/latitude (WGS 84); projected files are refused with a
message saying how to convert them, because silently mis-placing features would be worse than not importing them.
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

EXTENSIONS = ("geojson", "json", "csv", "tsv", "kml", "kmz", "gpx", "zip", "gpkg")


class ImportProblem(ValueError):
    pass


def read(data: bytes, filename: str) -> list[dict]:
    ext = Path(filename).suffix.lower().lstrip(".")
    readers = {"geojson": _geojson, "json": _geojson, "csv": _csv, "tsv": _csv, "kml": _kml, "kmz": _kmz, "gpx": _gpx,
               "zip": _shapefile_zip, "gpkg": _gpkg}
    if ext not in readers:
        raise ImportProblem(f"Unsupported file type .{ext}. Use one of: " + ", ".join(f".{e}" for e in EXTENSIONS))
    feats = readers[ext](data, filename) if ext in ("csv", "tsv") else readers[ext](data)
    feats = [f for f in _explode(feats) if f.get("geometry")]
    if not feats:
        raise ImportProblem("No features with a location were found in the file.")
    return feats


def _explode(feats):
    """GeometryCollections become one feature per member, so every feature has a simple geometry."""
    for f in feats:
        g = f.get("geometry") or {}
        if g.get("type") == "GeometryCollection":
            for member in g.get("geometries") or []:
                yield {"type": "Feature", "geometry": member, "properties": dict(f.get("properties") or {})}
        else:
            yield f


# ------------------------------------------------------------------ GeoJSON

def _geojson(data: bytes) -> list[dict]:
    try:
        obj = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ImportProblem(f"Not valid JSON: {exc}") from exc
    crs = ((obj.get("crs") or {}).get("properties") or {}).get("name", "") if isinstance(obj, dict) else ""
    if crs and not re.search(r"(4326|CRS84)", str(crs)):
        raise ImportProblem(f"The file declares the coordinate system {crs}. Save it as WGS 84 (EPSG:4326) first.")
    if isinstance(obj, dict) and obj.get("type") == "FeatureCollection":
        return [f for f in obj.get("features") or [] if isinstance(f, dict)]
    if isinstance(obj, dict) and obj.get("type") == "Feature":
        return [obj]
    if isinstance(obj, dict) and "coordinates" in obj or (isinstance(obj, dict) and obj.get("type") == "GeometryCollection"):
        return [{"type": "Feature", "geometry": obj, "properties": {}}]
    raise ImportProblem("The JSON is not GeoJSON (no FeatureCollection, Feature or geometry).")


# ------------------------------------------------------------------ CSV

_LAT = ("lat", "latitude", "y", "অক্ষাংশ")
_LON = ("lon", "lng", "long", "longitude", "x", "দ্রাঘিমাংশ")
_WKT = ("wkt", "geometry", "geom", "the_geom")


def _csv(data: bytes, filename: str) -> list[dict]:
    text = data.decode("utf-8-sig", errors="replace")
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;")
    except csv.Error:
        dialect = csv.excel_tab if filename.lower().endswith(".tsv") else csv.excel
    rows = list(csv.DictReader(io.StringIO(text), dialect=dialect))
    if not rows:
        raise ImportProblem("The CSV has no rows.")
    cols = {c.strip().lower(): c for c in rows[0].keys() if c}
    lat = next((cols[c] for c in _LAT if c in cols), None)
    lon = next((cols[c] for c in _LON if c in cols), None)
    wkt = next((cols[c] for c in _WKT if c in cols), None)
    if not ((lat and lon) or wkt):
        raise ImportProblem("The CSV needs latitude and longitude columns (lat/lon) or a WKT geometry column.")
    out = []
    for r in rows:
        props = {k: v for k, v in r.items() if k not in (lat, lon, wkt) and k}
        try:
            if wkt and (r.get(wkt) or "").strip():
                geom = parse_wkt(r[wkt])
            else:
                geom = {"type": "Point", "coordinates": [float(str(r[lon]).replace(",", ".")), float(str(r[lat]).replace(",", "."))]}
        except (TypeError, ValueError):
            continue                                   # a row without usable coordinates is skipped
        out.append({"type": "Feature", "geometry": geom, "properties": props})
    return out


def parse_wkt(text: str) -> dict:
    """WKT POINT/LINESTRING/POLYGON and their MULTI forms (Z/M values dropped)."""
    s = text.strip()
    m = re.match(r"^\s*(MULTIPOLYGON|MULTILINESTRING|MULTIPOINT|POLYGON|LINESTRING|POINT)\s*(?:Z|M|ZM)?\s*(\(.*\))\s*$", s, re.I | re.S)
    if not m:
        raise ValueError("unsupported WKT")
    kind, body = m.group(1).upper(), m.group(2)
    nested = _wkt_nest(body)
    names = {"POINT": "Point", "LINESTRING": "LineString", "POLYGON": "Polygon", "MULTIPOINT": "MultiPoint",
             "MULTILINESTRING": "MultiLineString", "MULTIPOLYGON": "MultiPolygon"}
    if kind == "POINT":
        nested = nested[0]
    if kind == "MULTIPOINT":
        nested = [p[0] if p and isinstance(p[0], list) else p for p in nested]
    return {"type": names[kind], "coordinates": nested}


def _wkt_nest(body: str):
    """'((1 2, 3 4), (5 6))' -> nested lists of [x, y]."""
    tokens = re.findall(r"\(|\)|,|[-+0-9.eE]+(?:\s+[-+0-9.eE]+)+", body)
    stack, current = [], []
    for tok in tokens:
        if tok == "(":
            stack.append(current)
            current = []
        elif tok == ")":
            parent = stack.pop()
            parent.append(current)
            current = parent
        elif tok == ",":
            continue
        else:
            nums = [float(v) for v in tok.split()]
            current.append(nums[:2])
    return current[0] if len(current) == 1 else current


# ------------------------------------------------------------------ KML / GPX

def _local(tag) -> str:
    return tag.split("}", 1)[-1] if isinstance(tag, str) else ""


def _kml_coords(text: str) -> list[list[float]]:
    pts = []
    for chunk in (text or "").split():
        parts = chunk.split(",")
        if len(parts) >= 2:
            pts.append([float(parts[0]), float(parts[1])])
    return pts


def _kml_geometry(el):
    kind = _local(el.tag)
    if kind == "Point":
        c = _kml_coords(el.findtext(".//{*}coordinates"))
        return {"type": "Point", "coordinates": c[0]} if c else None
    if kind == "LineString":
        c = _kml_coords(el.findtext(".//{*}coordinates"))
        return {"type": "LineString", "coordinates": c} if len(c) >= 2 else None
    if kind == "Polygon":
        outer = _kml_coords(el.findtext("./{*}outerBoundaryIs//{*}coordinates"))
        inner = [_kml_coords(x.text) for x in el.findall("./{*}innerBoundaryIs//{*}coordinates")]
        return {"type": "Polygon", "coordinates": [outer] + inner} if len(outer) >= 3 else None
    if kind == "MultiGeometry":
        members = [g for g in (_kml_geometry(c) for c in el) if g]
        return {"type": "GeometryCollection", "geometries": members} if members else None
    return None


def _kml(data: bytes) -> list[dict]:
    try:
        root = etree.fromstring(data, parser=etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False))
    except etree.XMLSyntaxError as exc:
        raise ImportProblem(f"Not valid KML: {exc}") from exc
    out = []
    for pm in root.iter("{*}Placemark"):
        geom = None
        for child in pm.iter():
            if _local(child.tag) in ("Point", "LineString", "Polygon", "MultiGeometry"):
                geom = _kml_geometry(child)
                break
        if not geom:
            continue
        props = {"name": (pm.findtext("{*}name") or "").strip(), "description": (pm.findtext("{*}description") or "").strip()}
        for d in pm.iter("{*}Data", "{*}SimpleData"):
            key = d.get("name")
            if key:
                props[key] = (d.findtext("{*}value") if _local(d.tag) == "Data" else d.text) or ""
        ts = pm.find(".//{*}TimeSpan")
        if ts is not None:
            props["start"], props["end"] = ts.findtext("{*}begin") or "", ts.findtext("{*}end") or ""
        out.append({"type": "Feature", "geometry": geom, "properties": props})
    return out


def _kmz(data: bytes) -> list[dict]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            name = next((n for n in z.namelist() if n.lower().endswith(".kml")), None)
            if not name:
                raise ImportProblem("The KMZ contains no .kml file.")
            return _kml(z.read(name))
    except zipfile.BadZipFile as exc:
        raise ImportProblem("Not a valid KMZ (zip) file.") from exc


def _gpx(data: bytes) -> list[dict]:
    try:
        root = etree.fromstring(data, parser=etree.XMLParser(resolve_entities=False, no_network=True))
    except etree.XMLSyntaxError as exc:
        raise ImportProblem(f"Not valid GPX: {exc}") from exc
    pt = lambda e: [float(e.get("lon")), float(e.get("lat"))]
    out = []
    for w in root.iter("{*}wpt"):
        out.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": pt(w)},
                    "properties": {"name": w.findtext("{*}name") or "", "time": w.findtext("{*}time") or "",
                                   "description": w.findtext("{*}desc") or ""}})
    for kind in ("trk", "rte"):
        for t in root.iter("{*}" + kind):
            segs = [[pt(p) for p in seg.iter("{*}trkpt")] for seg in t.iter("{*}trkseg")] if kind == "trk" else \
                   [[pt(p) for p in t.iter("{*}rtept")]]
            segs = [s for s in segs if len(s) >= 2]
            if segs:
                geom = {"type": "LineString", "coordinates": segs[0]} if len(segs) == 1 else {"type": "MultiLineString", "coordinates": segs}
                out.append({"type": "Feature", "geometry": geom, "properties": {"name": t.findtext("{*}name") or ""}})
    return out


# ------------------------------------------------------------------ Shapefile (zip) and GeoPackage

def _shapefile_zip(data: bytes) -> list[dict]:
    try:
        import shapefile                     # pyshp
    except ImportError as exc:
        raise ImportProblem("Reading Shapefiles needs the pyshp package:  python -m pip install pyshp") from exc
    with tempfile.TemporaryDirectory() as tmp:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for name in z.namelist():
                    target = (Path(tmp) / Path(name).name)
                    if name.endswith("/") or not target.name:
                        continue
                    target.write_bytes(z.read(name))          # flattened: no paths from the archive are used
        except zipfile.BadZipFile as exc:
            raise ImportProblem("Not a valid zip file.") from exc
        shp = next(iter(sorted(Path(tmp).glob("*.shp"))), None)
        if shp is None:
            raise ImportProblem("The zip contains no .shp file.")
        prj = shp.with_suffix(".prj")
        if prj.exists():
            wkt = prj.read_text(errors="replace")
            if "PROJCS" in wkt.upper() or "PROJCRS" in wkt.upper():
                raise ImportProblem("The Shapefile is in a projected coordinate system. Save it as WGS 84 (EPSG:4326) first, "
                                    "for example in QGIS (Export → Save Features As → CRS EPSG:4326).")
        out = []
        for enc in ("utf-8", "latin-1"):
            try:
                with shapefile.Reader(str(shp), encoding=enc) as reader:
                    fields = [f[0] for f in reader.fields[1:]]
                    for sr in reader.iterShapeRecords():
                        geom = sr.shape.__geo_interface__
                        if not geom or not geom.get("coordinates"):
                            continue
                        geom = json.loads(json.dumps(geom))       # tuples -> lists
                        out.append({"type": "Feature", "geometry": geom,
                                    "properties": {k: (v if isinstance(v, (str, int, float)) or v is None else str(v))
                                                   for k, v in zip(fields, sr.record)}})
                return out
            except UnicodeDecodeError:
                out = []
        return out


def _gpkg(data: bytes) -> list[dict]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "in.gpkg"
        path.write_bytes(data)
        try:
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            cols = conn.execute("SELECT table_name, column_name, srs_id FROM gpkg_geometry_columns").fetchall()
        except sqlite3.DatabaseError as exc:
            raise ImportProblem("Not a GeoPackage (no gpkg_geometry_columns table).") from exc
        try:
            out = []
            for c in cols:
                if c["srs_id"] not in (4326, 0, -1):
                    raise ImportProblem(f"Layer {c['table_name']} uses EPSG:{c['srs_id']}. Save it as WGS 84 (EPSG:4326) first.")
                table, gcol = c["table_name"], c["column_name"]
                if not re.fullmatch(r"[A-Za-z0-9_]+", table) or not re.fullmatch(r"[A-Za-z0-9_]+", gcol):
                    continue
                for r in conn.execute(f'SELECT * FROM "{table}"'):
                    blob = r[gcol]
                    if not blob:
                        continue
                    geom = _gpkg_geometry(bytes(blob))
                    if geom:
                        props = {k: r[k] for k in r.keys() if k != gcol and not isinstance(r[k], bytes)}
                        props.setdefault("layer", table)
                        out.append({"type": "Feature", "geometry": geom, "properties": props})
            return out
        finally:
            conn.close()


def _gpkg_geometry(blob: bytes):
    if blob[:2] != b"GP":
        return None
    flags = blob[3]
    env = (flags >> 1) & 0b111
    size = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}.get(env, 0)
    return parse_wkb(blob[8 + size:])


def parse_wkb(b: bytes):
    geom, _ = _wkb(b, 0)
    return geom


def _wkb(b: bytes, i: int):
    order = "<" if b[i] == 1 else ">"
    kind = struct.unpack_from(order + "I", b, i + 1)[0]
    i += 5
    dims = 2
    if kind & 0x80000000 or kind & 0x40000000:          # EWKB-style Z/M flags
        dims += bool(kind & 0x80000000) + bool(kind & 0x40000000)
        kind &= 0x0FFFFFFF
    elif kind > 1000:
        dims = 3 if kind // 1000 in (1, 2) else 4
        kind %= 1000

    def point(j):
        vals = struct.unpack_from(order + "d" * dims, b, j)
        return [vals[0], vals[1]], j + 8 * dims

    def ring(j):
        n = struct.unpack_from(order + "I", b, j)[0]
        j += 4
        pts = []
        for _ in range(n):
            p, j = point(j)
            pts.append(p)
        return pts, j

    if kind == 1:
        p, i = point(i)
        return {"type": "Point", "coordinates": p}, i
    if kind == 2:
        r, i = ring(i)
        return {"type": "LineString", "coordinates": r}, i
    if kind == 3:
        n = struct.unpack_from(order + "I", b, i)[0]
        i += 4
        rings = []
        for _ in range(n):
            r, i = ring(i)
            rings.append(r)
        return {"type": "Polygon", "coordinates": rings}, i
    if kind in (4, 5, 6, 7):
        n = struct.unpack_from(order + "I", b, i)[0]
        i += 4
        parts = []
        for _ in range(n):
            g, i = _wkb(b, i)
            parts.append(g)
        if kind == 7:
            return {"type": "GeometryCollection", "geometries": parts}, i
        name = {4: "MultiPoint", 5: "MultiLineString", 6: "MultiPolygon"}[kind]
        return {"type": name, "coordinates": [p["coordinates"] for p in parts]}, i
    raise ImportProblem(f"Unsupported geometry type {kind} in the GeoPackage.")
