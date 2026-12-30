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
from utils import safe_zip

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
    feats = [take_extras(f) for f in _explode(feats) if f.get("geometry")]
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
        out.append(take_extras({"type": "Feature", "geometry": geom, "properties": props}))
    return out


def parse_wkt(text: str) -> dict:
    """WKT (and EWKT with SRID=4326) POINT, LINESTRING, POLYGON, their MULTI forms, TRIANGLE, TIN and POLYHEDRALSURFACE.
    Z values are kept as the third coordinate. M values are not part of GeoJSON: they are returned under the
    geometry's "_m" key (flat, in vertex order) for the caller to keep as a property. TIN, TRIANGLE and
    POLYHEDRALSURFACE become a MultiPolygon of their faces with "_surface" set."""
    s = text.strip()
    m = re.match(r"^\s*(?:SRID=(\d+);)?\s*(MULTIPOLYGON|MULTILINESTRING|MULTIPOINT|POLYGON|LINESTRING|POINT|TRIANGLE|TIN|POLYHEDRALSURFACE)"
                 r"\s*(ZM|Z|M)?\s*(\(.*\))\s*$", s, re.I | re.S)
    if not m:
        raise ValueError("unsupported WKT")
    srid, kind, dims, body = m.group(1), m.group(2).upper(), (m.group(3) or "").upper(), m.group(4)
    if srid and srid != "4326":
        raise ValueError(f"The WKT is in SRID {srid}; use longitude/latitude (EPSG:4326).")
    flat_m: list[float] = []
    nested = _wkt_nest(body, dims, flat_m)
    names = {"POINT": "Point", "LINESTRING": "LineString", "POLYGON": "Polygon", "MULTIPOINT": "MultiPoint",
             "MULTILINESTRING": "MultiLineString", "MULTIPOLYGON": "MultiPolygon"}
    out: dict
    if kind == "POINT":
        out = {"type": "Point", "coordinates": nested[0] if nested and isinstance(nested[0], list) else nested}
    elif kind == "MULTIPOINT":
        out = {"type": "MultiPoint", "coordinates": [p[0] if p and isinstance(p[0], list) else p for p in nested]}
    elif kind == "TRIANGLE":
        out = {"type": "MultiPolygon", "coordinates": [nested if isinstance(nested[0][0], list) else [nested]], "_surface": "TIN"}
    elif kind in ("TIN", "POLYHEDRALSURFACE"):
        faces = nested if isinstance(nested[0][0][0], list) else [nested]
        out = {"type": "MultiPolygon", "coordinates": faces, "_surface": "TIN" if kind == "TIN" else "PolyhedralSurface"}
    else:
        out = {"type": names[kind], "coordinates": nested}
    if flat_m:
        out["_m"] = flat_m
    return out


def _wkt_nest(body: str, dims: str = "", flat_m: list | None = None):
    """'((1 2, 3 4), (5 6))' -> nested lists of [x, y] or [x, y, z]; M values go to flat_m."""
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
            if dims == "M":
                pos, mval = nums[:2], (nums[2] if len(nums) > 2 else None)
            elif dims == "ZM" or len(nums) >= 4:
                pos, mval = nums[:3], (nums[3] if len(nums) > 3 else None)
            else:
                pos, mval = nums[:3], None
            if mval is not None and flat_m is not None:
                flat_m.append(mval)
            current.append(pos)
    return current[0] if len(current) == 1 else current


def take_extras(feature: dict) -> dict:
    """Move the non-GeoJSON parts of a parsed geometry ("_m", "_surface") into the feature's properties."""
    g = feature.get("geometry") or {}
    props = feature.setdefault("properties", {}) or {}
    if "_m" in g:
        props["m_values"] = g.pop("_m")
    if "_surface" in g:
        props["surface"] = g.pop("_surface")
    feature["properties"] = props
    return feature


# ------------------------------------------------------------------ KML / GPX

def _local(tag) -> str:
    return tag.split("}", 1)[-1] if isinstance(tag, str) else ""


def _kml_coords(text: str) -> list[list[float]]:
    pts = []
    for chunk in (text or "").split():
        parts = chunk.split(",")
        if len(parts) >= 2:
            pt = [float(parts[0]), float(parts[1])]
            if len(parts) >= 3 and parts[2].strip() and float(parts[2]) != 0.0:
                pt.append(float(parts[2]))            # altitude (metres) kept as Z
            pts.append(pt)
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
            return _kml(safe_zip.read(z, name))
    except zipfile.BadZipFile as exc:
        raise ImportProblem("Not a valid KMZ (zip) file.") from exc
    except ValueError as exc:
        raise ImportProblem(str(exc)) from exc


def _gpx(data: bytes) -> list[dict]:
    try:
        root = etree.fromstring(data, parser=etree.XMLParser(resolve_entities=False, no_network=True))
    except etree.XMLSyntaxError as exc:
        raise ImportProblem(f"Not valid GPX: {exc}") from exc
    def pt(e):
        p = [float(e.get("lon")), float(e.get("lat"))]
        ele = e.findtext("{*}ele")
        if ele:
            try:
                p.append(float(ele))                  # elevation (metres) kept as Z
            except ValueError:
                pass
        return p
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
                safe_zip.check(z)
                for name in z.namelist():
                    target = (Path(tmp) / Path(name).name)
                    if name.endswith("/") or not target.name:
                        continue
                    target.write_bytes(safe_zip.read(z, name))          # flattened: no paths from the archive are used
        except zipfile.BadZipFile as exc:
            raise ImportProblem("Not a valid zip file.") from exc
        except ValueError as exc:
            raise ImportProblem(str(exc)) from exc
        shps = sorted(Path(tmp).glob("*.shp"))
        if not shps:
            raise ImportProblem("The zip contains no .shp file.")
        out = []
        for shp in shps:                                  # a zip may hold several Shapefiles (points, lines, areas)
            out += _one_shapefile(shapefile, shp)
        return out


def _one_shapefile(shapefile, shp: Path) -> list[dict]:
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
                    props = {k: (v if isinstance(v, (str, int, float)) or v is None else str(v)) for k, v in zip(fields, sr.record)}
                    _shape_zm(sr.shape, geom, props)
                    out.append({"type": "Feature", "geometry": geom, "properties": props})
            return out
        except UnicodeDecodeError:
            out = []
    return out


def _shape_zm(shape, geom: dict, props: dict) -> None:
    """pyshp keeps Z and M apart from the x/y points: put Z back as the third coordinate, M into the properties."""
    z = list(getattr(shape, "z", []) or [])
    m = [v for v in (getattr(shape, "m", []) or [])]
    if hasattr(shape, "z") and not z and getattr(shape, "shapeType", 0) in (11, 18):      # PointZ / MultiPointZ keep z on the shape
        z = [shape.z] if isinstance(shape.z, (int, float)) else z
    if z:
        it = iter(z)

        def add(c):
            if c and isinstance(c[0], (int, float)):
                v = next(it, None)
                return list(c[:2]) + ([v] if v is not None else [])
            return [add(x) for x in c]
        geom["coordinates"] = add(geom["coordinates"])
    if m and any(v is not None for v in m):
        props["m_values"] = [v for v in m]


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
                        out.append(take_extras({"type": "Feature", "geometry": geom, "properties": props}))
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


def _wkb(b: bytes, i: int, m_out: list | None = None):
    """ISO WKB and EWKB; Z kept, M collected, Triangle (17), TIN (16) and PolyhedralSurface (15) as MultiPolygon faces."""
    order = "<" if b[i] == 1 else ">"
    kind = struct.unpack_from(order + "I", b, i + 1)[0]
    i += 5
    has_z = has_m = False
    if kind & 0x80000000 or kind & 0x40000000:          # EWKB-style Z/M flags
        has_z, has_m = bool(kind & 0x80000000), bool(kind & 0x40000000)
        if kind & 0x20000000:                            # EWKB SRID follows
            i += 4
        kind &= 0x0FFFFFFF
    elif kind > 1000:
        has_z, has_m = kind // 1000 in (1, 3), kind // 1000 in (2, 3)
        kind %= 1000
    dims = 2 + has_z + has_m
    top = m_out is None
    m_out = [] if m_out is None else m_out

    def point(j):
        vals = struct.unpack_from(order + "d" * dims, b, j)
        p = [vals[0], vals[1]] + ([vals[2]] if has_z else [])
        if has_m:
            m_out.append(vals[-1])
        return p, j + 8 * dims

    def ring(j):
        n = struct.unpack_from(order + "I", b, j)[0]
        j += 4
        pts = []
        for _ in range(n):
            p, j = point(j)
            pts.append(p)
        return pts, j

    def polygon(j):
        n = struct.unpack_from(order + "I", b, j)[0]
        j += 4
        rings = []
        for _ in range(n):
            r, j = ring(j)
            rings.append(r)
        return rings, j

    def done(g, j):
        if top and m_out:
            g["_m"] = list(m_out)
        return g, j

    if kind == 1:
        p, i = point(i)
        return done({"type": "Point", "coordinates": p}, i)
    if kind == 2:
        r, i = ring(i)
        return done({"type": "LineString", "coordinates": r}, i)
    if kind in (3, 17):
        rings, i = polygon(i)
        g = {"type": "Polygon", "coordinates": rings} if kind == 3 else {"type": "MultiPolygon", "coordinates": [rings], "_surface": "TIN"}
        return done(g, i)
    if kind in (4, 5, 6, 7, 15, 16):
        n = struct.unpack_from(order + "I", b, i)[0]
        i += 4
        parts = []
        for _ in range(n):
            g, i = _wkb(b, i, m_out)
            parts.append(g)
        if kind == 7:
            return done({"type": "GeometryCollection", "geometries": parts}, i)
        if kind in (15, 16):
            faces = []
            for g in parts:
                faces += g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
            return done({"type": "MultiPolygon", "coordinates": faces, "_surface": "TIN" if kind == 16 else "PolyhedralSurface"}, i)
        name = {4: "MultiPoint", 5: "MultiLineString", 6: "MultiPolygon"}[kind]
        return done({"type": name, "coordinates": [p["coordinates"] for p in parts]}, i)
    raise ImportProblem(f"Unsupported geometry type {kind} in the file.")
