"""Places on the map: which entities are places, what shape they take, and where the shape comes from.

Only place-type entities (places, rivers and their sub-categories) are mapped. Each has a
shape type: a point (a ghat, a house, a market), a line (a river, a road) or an area
(a village, a town, a district, a forest). Coordinates come from Wikidata (P625) and line
or area shapes from OpenStreetMap through Nominatim, looked up by the OpenStreetMap
relation that Wikidata records (P402) or, failing that, by name within India and Bangladesh.
Only the identifier or the place name is sent; never a passage. Nothing is fetched unless
the researcher asks.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
import time

from ui import tokens

KINDS = ("Point", "LineString", "Polygon")
NOMINATIM = "https://nominatim.openstreetmap.org"
MAX_POINTS = 1500          # simplified shapes stay small in the database

_LINE_WORDS = ("river", "canal", "stream", "road", "route", "railway", "নদী", "খাল", "পথ", "রাস্তা")
_AREA_WORDS = ("settlement", "village", "town", "city", "district", "region", "country", "forest", "jungle", "landform",
               "landscape", "lake", "beel", "wetland", "গ্রাম", "শহর", "জেলা", "বন", "বিল")


def is_place(category_name: str | None) -> bool:
    return tokens.category_key(category_name) in ("Place", "River")


# Endings of place names that say what kind of place it is, for places filed under the plain "Place" category.
_NAME_LINE_ENDINGS = ("নদী", "নদ", "খাল", "গাঙ", "সড়ক", "রোড", "river", "canal", "road")
_NAME_AREA_ENDINGS = ("পাড়া", "পাড়া", "পুর", "গ্রাম", "গঞ্জ", "নগর", "ডাঙ্গা", "ডাঙা", "বাড়িয়া", "বাড়িয়া", "হাটি", "দহ", "জঙ্গল",
                      "বিল", "বাঁওড়", "জেলা", "পরগনা", "village", "town", "city", "district", "forest", "lake")


def kind_from_name(name: str | None) -> str | None:
    words = (name or "").strip().casefold().split()
    if not words:
        return None
    last = words[-1]
    if any(last.endswith(e) for e in _NAME_LINE_ENDINGS):
        return "LineString"
    if any(last.endswith(e) for e in _NAME_AREA_ENDINGS):
        return "Polygon"
    return None


def default_kind(category_name: str | None, name: str | None = None) -> str:
    """Point, LineString or Polygon from the category: rivers and roads are lines, settlements and regions areas.
    For the plain Place category the name's ending decides (…নদী a line, …পাড়া, …পুর, …গ্রাম an area)."""
    text = (category_name or "").casefold()
    if text.strip() in ("place", "স্থান") and kind_from_name(name):
        return kind_from_name(name)
    if any(w in text for w in ("lake", "beel", "wetland")):
        return "Polygon"
    if tokens.category_key(category_name) == "River" or any(w in text for w in _LINE_WORDS):
        return "LineString"
    if any(w in text for w in _AREA_WORDS):
        return "Polygon"
    return "Point"


def kind_of(geometry_type: str | None) -> str:
    """Stored geometry type -> one of KINDS."""
    g = (geometry_type or "").replace("Multi", "")
    return g if g in KINDS else "Point"


# ---------------------------------------------------------------- shapes

def _count_points(coords) -> int:
    if not coords:
        return 0
    if isinstance(coords[0], (int, float)):
        return 1
    return sum(_count_points(c) for c in coords)


def _thin(coords, step):
    if coords and isinstance(coords[0], (int, float)):
        return coords
    if coords and isinstance(coords[0][0], (int, float)):        # a ring or a line
        kept = coords[::step]
        if kept[-1] != coords[-1]:
            kept.append(coords[-1])
        return kept if len(kept) >= 2 else coords
    return [_thin(c, step) for c in coords]


def simplify(geometry: dict, max_points: int = MAX_POINTS) -> dict:
    """Keep every n-th vertex so a shape has at most about max_points points."""
    n = _count_points(geometry.get("coordinates"))
    if n <= max_points:
        return geometry
    step = -(-n // max_points)
    return {"type": geometry["type"], "coordinates": _thin(geometry["coordinates"], step)}


def centroid(geometry: dict) -> tuple[float, float] | None:
    """A simple average of the vertices: (lat, lon)."""
    pts = []

    def walk(c):
        if c and isinstance(c[0], (int, float)):
            pts.append(c)
        else:
            for x in c or []:
                walk(x)
    walk(geometry.get("coordinates"))
    if not pts:
        return None
    return sum(p[1] for p in pts) / len(pts), sum(p[0] for p in pts) / len(pts)


def _get(url, params):
    import requests
    from modules.authorities.wikidata import USER_AGENT
    r = requests.get(url, params=params, timeout=40, headers={"User-Agent": USER_AGENT})
    if r.status_code != 200:
        raise RuntimeError(f"OpenStreetMap answered {r.status_code}")
    return r.json()


def osm_shape(*, osm_relation: str | None = None, name: str | None = None, fetch=None) -> dict | None:
    """A shape from OpenStreetMap (Nominatim). Returns {"geometry", "source"} or None.

    By relation id when known (exact); otherwise the first match for the name in India or Bangladesh.
    `fetch(url, params) -> json` can be replaced in tests.
    """
    fetch = fetch or _get
    params = {"format": "geojson", "polygon_geojson": 1, "polygon_threshold": 0.0005}
    if osm_relation:
        data = fetch(f"{NOMINATIM}/lookup", {**params, "osm_ids": f"R{osm_relation}"})
        source = f"OpenStreetMap relation {osm_relation} (via Nominatim)"
    elif name:
        data = fetch(f"{NOMINATIM}/search", {**params, "q": name, "countrycodes": "in,bd", "limit": 1})
        source = f"OpenStreetMap search for '{name}' (via Nominatim)"
    else:
        return None
    for feature in (data or {}).get("features", []):
        geom = feature.get("geometry") or {}
        if geom.get("type") in ("Point", "LineString", "MultiLineString", "Polygon", "MultiPolygon"):
            return {"geometry": simplify(geom), "source": source}
    return None


# ---------------------------------------------------------------- storing

def save_point(conn, entity_id, lat, lon, source):
    conn.execute("UPDATE entities SET latitude = ?, longitude = ?, coordinate_source = ?, location_status = 'Authority', "
                 "geometry_type = COALESCE(geometry_type, 'Point') WHERE entity_id = ?", (lat, lon, source, entity_id))


def save_shape(conn, entity_id, geometry: dict, source: str):
    """Store a line or area; also a representative point if the entity has none."""
    c = centroid(geometry)
    row = conn.execute("SELECT latitude FROM entities WHERE entity_id = ?", (entity_id,)).fetchone()
    conn.execute("UPDATE entities SET geometry_json = ?, geometry_type = ? WHERE entity_id = ?",
                 (json.dumps(geometry), geometry["type"], entity_id))
    if c and row is not None and row["latitude"] is None:
        conn.execute("UPDATE entities SET latitude = ?, longitude = ?, coordinate_source = ?, location_status = 'Approximate' "
                     "WHERE entity_id = ?", (c[0], c[1], f"centre of {source}", entity_id))


KINDS_FILE = "anvaya_spatial_kinds.json"


def _kinds_path(conn):
    """The researcher's shape-type choices live in a JSON file beside the database (the geometry_type
    column defaults to 'Point', so it cannot tell a chosen point from an unset one)."""
    row = conn.execute("PRAGMA database_list").fetchone()
    file = row[2] if row else ""
    return Path(file).resolve().parent / KINDS_FILE if file else None


def chosen_kinds(conn) -> dict:
    path = _kinds_path(conn)
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path else {}
        return {k: v for k, v in data.items() if v in KINDS} if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def set_kind(conn, entity_id, kind: str) -> bool:
    if kind not in KINDS:
        raise ValueError(kind)
    path = _kinds_path(conn)
    if path is None:
        return False
    data = {**chosen_kinds(conn), entity_id: kind}
    try:
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".anvaya_spatial_", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def effective_kind(entity: dict, chosen: dict | None = None) -> str:
    """The researcher's choice, else the shape already fetched, else the default for the category."""
    if chosen and entity.get("entity_id") in chosen:
        return chosen[entity["entity_id"]]
    if entity.get("geometry_json") and entity.get("geometry_type"):
        return kind_of(entity["geometry_type"])
    return default_kind(entity.get("category_name"), entity.get("canonical_name"))


def wikidata_id(conn, entity_id) -> str | None:
    row = conn.execute("SELECT ei.external_identifier FROM entity_identifiers ei JOIN external_authorities ea ON ea.authority_id = ei.authority_id "
                       "WHERE ei.entity_id = ? AND ea.namespace = 'wikidata' AND ei.match_status = 'accepted' ORDER BY ei.identifier_id LIMIT 1",
                       (entity_id,)).fetchone()
    return row[0] if row else None


def fetch_for(conn, entity: dict, *, wd_fetch=None, osm_fetch=None, pause: float = 1.1) -> str:
    """Fetch what a place needs for its shape type. Returns a short result code:
    'point', 'shape', 'nothing' (looked up, nothing found)."""
    from modules import place_data
    kind = entity.get("kind") or effective_kind(entity, chosen_kinds(conn))
    qid = wikidata_id(conn, entity["entity_id"])
    data = (wd_fetch or place_data.fetch)(qid) if qid else None
    got = "nothing"
    if data and data.get("latitude") is not None and entity.get("latitude") is None:
        save_point(conn, entity["entity_id"], data["latitude"], data["longitude"], f"Wikidata {qid} (P625)")
        got = "point"
    if kind in ("LineString", "Polygon"):
        shape = osm_shape(osm_relation=(data or {}).get("osm_relation"), name=None if (data or {}).get("osm_relation") else entity["canonical_name"],
                          fetch=osm_fetch)
        if pause:
            time.sleep(pause)                    # Nominatim asks for at most one request a second
        if shape and shape["geometry"]["type"] != "Point":
            save_shape(conn, entity["entity_id"], shape["geometry"], shape["source"])
            got = "shape"
        elif shape and entity.get("latitude") is None and got != "point":
            lon, lat = shape["geometry"]["coordinates"][:2]
            save_point(conn, entity["entity_id"], lat, lon, shape["source"])
            got = "point"
    elif kind == "Point" and got == "nothing" and entity.get("latitude") is None and not qid:
        shape = osm_shape(name=entity["canonical_name"], fetch=osm_fetch)
        if pause:
            time.sleep(pause)
        if shape:
            c = centroid(shape["geometry"]) if shape["geometry"]["type"] != "Point" else tuple(reversed(shape["geometry"]["coordinates"][:2]))
            if c:
                save_point(conn, entity["entity_id"], c[0], c[1], shape["source"])
                got = "point"
    return got
