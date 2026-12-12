"""Spatial SQL on the ANVAYA database: read-only, with geometry functions added to SQLite.

The functions work on GeoJSON text (the geometry_json columns) or on latitude/longitude numbers:
ST_GeometryType, ST_X, ST_Y, ST_AsText, ST_NumPoints, ST_Length_km, ST_Area_km2, ST_Contains(area, lat, lon),
ST_Distance_km(lat1, lon1, lat2, lon2), ST_DWithin_km(lat1, lon1, lat2, lon2, km), ST_InBBox(lat, lon, s, w, n, e).
The connection is opened read-only, so a query can never change the research data.
"""
from __future__ import annotations

import json
import math
import sqlite3
import time
from pathlib import Path

MAX_ROWS = 5000
TIME_LIMIT = 8.0

EXAMPLES = {
    "Places with a location, most mentioned first": """SELECT e.entity_id, e.canonical_name, c.name AS category, e.latitude, e.longitude,
       ST_GeometryType(COALESCE(e.geometry_json, json_object('type', 'Point', 'coordinates', json_array(e.longitude, e.latitude)))) AS shape,
       (SELECT COUNT(*) FROM mentions m WHERE m.entity_id = e.entity_id AND m.deleted_at IS NULL) AS mentions
FROM entities e JOIN entity_categories c ON c.category_id = e.category_id
WHERE e.deleted_at IS NULL AND e.latitude IS NOT NULL
ORDER BY mentions DESC""",
    "Places within 25 km of a place": """-- change the name in the last line
SELECT b.canonical_name, ROUND(ST_Distance_km(a.latitude, a.longitude, b.latitude, b.longitude), 1) AS km, b.latitude, b.longitude
FROM entities a, entities b
WHERE a.deleted_at IS NULL AND b.deleted_at IS NULL AND b.entity_id != a.entity_id AND b.latitude IS NOT NULL
  AND ST_DWithin_km(a.latitude, a.longitude, b.latitude, b.longitude, 25)
  AND a.canonical_name = 'বনগাঁ'
ORDER BY km""",
    "Approved shapes: length and area by role": """SELECT e.canonical_name, g.role, g.geometry_type, g.is_primary,
       ROUND(ST_Length_km(g.geometry_json), 2) AS length_km, ROUND(ST_Area_km2(g.geometry_json), 2) AS area_km2, g.latitude, g.longitude
FROM entity_geometries g JOIN entities e ON e.entity_id = g.entity_id
WHERE e.deleted_at IS NULL
ORDER BY g.role, e.canonical_name""",
    "Places inside an area of a layer": """-- every located place that lies inside a polygon feature of any layer
SELECT f.name AS area, l.name AS layer, e.canonical_name AS place, e.latitude, e.longitude
FROM layer_features f JOIN map_layers l ON l.layer_id = f.layer_id, entities e
WHERE l.deleted_at IS NULL AND e.deleted_at IS NULL AND e.latitude IS NOT NULL
  AND ST_GeometryType(f.geometry_json) IN ('Polygon', 'MultiPolygon')
  AND ST_Contains(f.geometry_json, e.latitude, e.longitude)
ORDER BY area, place""",
    "Candidate locations waiting, by source": """SELECT source, COUNT(*) AS waiting, COUNT(DISTINCT entity_id) AS places
FROM location_candidates WHERE status = 'pending' GROUP BY source ORDER BY waiting DESC""",
    "Layers and their features": """SELECT l.layer_id, l.name, l.kind, l.period_start, l.period_end, COUNT(f.feature_id) AS features,
       SUM(f.entity_id IS NOT NULL) AS linked
FROM map_layers l LEFT JOIN layer_features f ON f.layer_id = l.layer_id
WHERE l.deleted_at IS NULL GROUP BY l.layer_id ORDER BY l.sort_order""",
}


def _geom(text):
    if text is None:
        return None
    try:
        g = json.loads(text) if isinstance(text, str) else None
    except ValueError:
        return None
    return g if isinstance(g, dict) and "type" in g else None


def _positions(c):
    if c and isinstance(c[0], (int, float)):
        yield c
    else:
        for x in c or []:
            yield from _positions(x)


def _hav(lat1, lon1, lat2, lon2):
    if None in (lat1, lon1, lat2, lon2):
        return None
    la1, lo1, la2, lo2 = map(math.radians, (lat1, lon1, lat2, lon2))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371.0088 * 2 * math.asin(min(1.0, math.sqrt(h)))


def _line_km(line):
    return sum(_hav(a[1], a[0], b[1], b[0]) for a, b in zip(line, line[1:]))


def _ring_km2(ring):
    """Area of a ring on the sphere (spherical excess approximation, good for regional shapes)."""
    if len(ring) < 4:
        return 0.0
    R = 6371.0088
    total = 0.0
    for (x1, y1, *_), (x2, y2, *_) in zip(ring, ring[1:]):
        total += math.radians(x2 - x1) * (2 + math.sin(math.radians(y1)) + math.sin(math.radians(y2)))
    return abs(total * R * R / 2.0)


def st_type(text):
    g = _geom(text)
    return g["type"] if g else None


def st_x(text):
    from modules import locations
    g = _geom(text)
    p = locations.representative_point(g) if g else None
    return p[1] if p else None


def st_y(text):
    from modules import locations
    g = _geom(text)
    p = locations.representative_point(g) if g else None
    return p[0] if p else None


def st_astext(text):
    from modules import geo_export
    g = _geom(text)
    try:
        return geo_export.to_wkt(g) if g else None
    except (ValueError, KeyError):
        return None


def st_numpoints(text):
    g = _geom(text)
    return sum(1 for _ in _positions(g["coordinates"])) if g else None


def st_length(text):
    g = _geom(text)
    if not g:
        return None
    if g["type"] == "LineString":
        return _line_km(g["coordinates"])
    if g["type"] == "MultiLineString":
        return sum(_line_km(l) for l in g["coordinates"])
    if g["type"] in ("Polygon", "MultiPolygon"):        # the perimeter of the outer rings
        polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
        return sum(_line_km(p[0]) for p in polys if p)
    return 0.0


def st_area(text):
    g = _geom(text)
    if not g or g["type"] not in ("Polygon", "MultiPolygon"):
        return 0.0 if g else None
    polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
    return sum(_ring_km2(p[0]) - sum(_ring_km2(h) for h in p[1:]) for p in polys if p)


def _in_ring(x, y, ring):
    inside = False
    for (x1, y1, *_), (x2, y2, *_) in zip(ring, ring[1:]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def st_contains(text, lat, lon):
    g = _geom(text)
    if not g or lat is None or lon is None or g["type"] not in ("Polygon", "MultiPolygon"):
        return 0
    polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
    for p in polys:
        if p and _in_ring(lon, lat, p[0]) and not any(_in_ring(lon, lat, h) for h in p[1:]):
            return 1
    return 0


def st_dwithin(lat1, lon1, lat2, lon2, km):
    d = _hav(lat1, lon1, lat2, lon2)
    return 1 if d is not None and km is not None and d <= km else 0


def st_inbbox(lat, lon, s, w, n, e):
    if None in (lat, lon, s, w, n, e):
        return 0
    return 1 if s <= lat <= n and w <= lon <= e else 0


FUNCTIONS = {"ST_GeometryType": (1, st_type), "ST_X": (1, st_x), "ST_Y": (1, st_y), "ST_AsText": (1, st_astext),
             "ST_NumPoints": (1, st_numpoints), "ST_Length_km": (1, st_length), "ST_Area_km2": (1, st_area),
             "ST_Contains": (3, st_contains), "ST_Distance_km": (4, _hav), "ST_DWithin_km": (5, st_dwithin),
             "ST_InBBox": (6, st_inbbox)}


def connect(db_path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{Path(db_path).resolve().as_posix()}?mode=ro", uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    for name, (n, fn) in FUNCTIONS.items():
        conn.create_function(name, n, fn, deterministic=True)
    return conn


def run(db_path, sql: str) -> tuple[list[str], list[tuple], bool]:
    """(columns, rows, truncated). Read-only; stopped after TIME_LIMIT seconds; at most MAX_ROWS rows."""
    sql = (sql or "").strip().rstrip(";")
    if not sql:
        raise ValueError("Write a query first.")
    conn = connect(db_path)
    start = time.monotonic()
    conn.set_progress_handler(lambda: 1 if time.monotonic() - start > TIME_LIMIT else 0, 20000)
    try:
        cur = conn.execute(sql)
        cols = [d[0] for d in cur.description or []]
        rows = cur.fetchmany(MAX_ROWS + 1)
    except sqlite3.OperationalError as exc:
        if "interrupted" in str(exc):
            raise ValueError(f"The query took longer than {TIME_LIMIT:.0f} seconds and was stopped.") from exc
        if "readonly" in str(exc) or "read-only" in str(exc):
            raise ValueError("Queries here can only read; nothing in the database can be changed.") from exc
        raise ValueError(str(exc)) from exc
    finally:
        conn.close()
    return cols, [tuple(r) for r in rows[:MAX_ROWS]], len(rows) > MAX_ROWS


def schema(db_path) -> dict[str, list[str]]:
    conn = connect(db_path)
    try:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
                                             "AND name NOT LIKE 'passage_search%' ORDER BY name")]
        return {t: [r[1] for r in conn.execute(f'PRAGMA table_info("{t}")')] for t in tables}
    finally:
        conn.close()
