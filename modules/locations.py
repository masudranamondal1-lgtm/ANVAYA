"""Where a place is: candidate locations waiting for approval, and the approved shapes of each place.

Nothing found online or in a file becomes a place's location on its own. Look-ups (Wikidata,
OpenStreetMap, World Historical Gazetteer, a layer feature) add *candidates*; the researcher compares
them — the same name often belongs to a town, a subdivision and a block, or to a village in another
country — and approves one as the place's main shape, approves others as additional shapes with a role
(a town as a settlement point, its district as an administrative area, a forest as a landscape area),
rejects the rest, or separates a candidate into a new place with the mentions that belong to it.

A place can keep several approved shapes. One is primary; it is mirrored into the entity's own columns
(latitude, longitude, geometry_type, geometry_json, coordinate_source, location_status) so maps,
networks and exports keep working unchanged. Only names, identifiers and country codes are ever sent
online, never passages.
"""
from __future__ import annotations

import json
import math
import re
import time
import unicodedata

from database import db

ROLES = ("settlement", "administrative", "water", "landscape", "route", "site", "historical", "other")
CERTAINTY = ("Certain", "Authority", "Approximate", "Historical", "Uncertain")
SOURCES = ("wikidata", "osm", "whg", "layer", "manual", "import")
KINDS = ("Point", "LineString", "Polygon")
GEOMETRY_TYPES = ("Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon")
NOMINATIM = "https://nominatim.openstreetmap.org"
DEFAULT_COUNTRIES = ("in", "bd")

# the first group whose word appears wins: a "city, district capital" is a settlement, a "district" an administrative area
_ROLE_WORDS = (
    ("settlement", ("city", "town", "village", "hamlet", "suburb", "settlement", "neighbourhood", "neighborhood", "census town",
                    "locality", "mouza", "গ্রাম", "শহর", "পাড়া")),
    ("administrative", ("administrative", "boundary", "district", "subdivision", "sub-division", "block", "tehsil", "taluk", "upazila",
                        "state", "province", "division", "municipality", "county", "parganas", "পরগনা", "জেলা", "মহকুমা", "ব্লক", "থানা")),
    ("water", ("river", "stream", "canal", "lake", "water", "wetland", "beel", "oxbow", "pond", "নদী", "খাল", "বিল", "বাঁওড়")),
    ("landscape", ("forest", "wood", "jungle", "reserve", "national park", "mangrove", "grassland", "বন", "জঙ্গল")),
    ("route", ("road", "highway", "railway", "street", "path", "route", "সড়ক", "রাস্তা", "রেল")),
)

_NUKTA = ((chr(0x09DF), chr(0x09AF) + chr(0x09BC)), (chr(0x09DC), chr(0x09A1) + chr(0x09BC)), (chr(0x09DD), chr(0x09A2) + chr(0x09BC)))


def norm_name(name: str) -> str:
    """Case, spaces, nukta forms and punctuation ignored."""
    s = unicodedata.normalize("NFC", name or "").casefold()
    for single, pair in _NUKTA:
        s = s.replace(single, pair)
    return re.sub(r"[\s\-_.,'’()]+", "", s)


# ------------------------------------------------------------------ geometry helpers

def kind_of(geometry_type: str | None) -> str:
    g = (geometry_type or "").replace("Multi", "")
    return g if g in KINDS else "Point"


def _positions(coords):
    if coords and isinstance(coords[0], (int, float)):
        yield coords
    else:
        for c in coords or []:
            yield from _positions(c)


def check(geom) -> dict:
    """A valid GeoJSON geometry of a supported type, longitudes and latitudes in range; returns it or raises ValueError."""
    if not isinstance(geom, dict) or geom.get("type") not in GEOMETRY_TYPES:
        raise ValueError("Use a Point, MultiPoint, LineString, MultiLineString, Polygon or MultiPolygon.")
    pts = list(_positions(geom.get("coordinates")))
    if not pts:
        raise ValueError("The shape has no coordinates.")
    for p in pts:
        if len(p) < 2 or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in p[:2]):
            raise ValueError("Every position needs a longitude and a latitude.")
        if not (-180 <= p[0] <= 180 and -90 <= p[1] <= 90):
            raise ValueError("A position is outside the range of longitude (−180…180) and latitude (−90…90). "
                             "Is the file in a projected coordinate system, or are longitude and latitude swapped?")
    t = geom["type"]
    if t in ("LineString", "MultiLineString"):
        lines = [geom["coordinates"]] if t == "LineString" else geom["coordinates"]
        if any(len(l) < 2 for l in lines):
            raise ValueError("A line needs at least two positions.")
    if t in ("Polygon", "MultiPolygon"):
        polys = [geom["coordinates"]] if t == "Polygon" else geom["coordinates"]
        for poly in polys:
            for ring in poly:
                if len(ring) < 4 or list(ring[0][:2]) != list(ring[-1][:2]):
                    raise ValueError("Each ring of an area needs at least four positions and must end where it starts.")
    return geom


def representative_point(geom: dict) -> tuple[float, float] | None:
    """(lat, lon): the point itself, the middle vertex of a line, or the average of an area's outer ring."""
    t = geom.get("type")
    c = geom.get("coordinates")
    if t == "Point":
        return c[1], c[0]
    if t == "MultiPoint" and c:
        return sum(p[1] for p in c) / len(c), sum(p[0] for p in c) / len(c)
    if t in ("LineString", "MultiLineString"):
        line = c if t == "LineString" else max(c, key=len)
        mid = line[len(line) // 2]
        return mid[1], mid[0]
    if t in ("Polygon", "MultiPolygon"):
        ring = (c if t == "Polygon" else max(c, key=lambda p: len(p[0])))[0]
        ring = ring[:-1] or ring
        return sum(p[1] for p in ring) / len(ring), sum(p[0] for p in ring) / len(ring)
    return None


def distance_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Great-circle distance between two (lat, lon) points."""
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371.0 * 2 * math.asin(min(1.0, math.sqrt(h)))


def point(lat: float, lon: float) -> dict:
    return check({"type": "Point", "coordinates": [float(lon), float(lat)]})


def circle(lat: float, lon: float, radius_km: float, steps: int = 36) -> dict:
    """An approximate area: a circle of radius_km round a point."""
    if radius_km <= 0:
        raise ValueError("The radius must be more than 0 km.")
    dlat = radius_km / 110.574
    dlon = radius_km / (111.320 * max(math.cos(math.radians(lat)), 0.01))
    ring = [[round(lon + dlon * math.cos(2 * math.pi * i / steps), 6), round(lat + dlat * math.sin(2 * math.pi * i / steps), 6)]
            for i in range(steps)]
    ring.append(ring[0])
    return check({"type": "Polygon", "coordinates": [ring]})


def bbox_area(geom: dict) -> dict:
    pts = list(_positions(geom.get("coordinates")))
    w, e = min(p[0] for p in pts), max(p[0] for p in pts)
    s, n = min(p[1] for p in pts), max(p[1] for p in pts)
    if w == e or s == n:
        raise ValueError("A single point or a straight north–south or east–west line has no area.")
    return check({"type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]]})


def parts(geom: dict) -> list[dict]:
    """The single parts of a Multi* geometry (or the geometry itself)."""
    t = geom["type"]
    if not t.startswith("Multi"):
        return [geom]
    return [{"type": t[5:], "coordinates": c} for c in geom["coordinates"]]


def join_parts(items: list[dict]) -> dict:
    """Several shapes of one kind -> one Multi* shape (a single item comes back unchanged)."""
    if len(items) == 1:
        return items[0]
    kinds = {kind_of(g["type"]) for g in items}
    if len(kinds) != 1:
        raise ValueError("Only shapes of the same kind (all points, all lines or all areas) can be joined.")
    k = kinds.pop()
    coords = []
    for g in items:
        coords += g["coordinates"] if g["type"].startswith("Multi") else [g["coordinates"]]
    return check({"type": "Multi" + k, "coordinates": coords})


def parse_text(text: str) -> dict:
    """A shape typed or pasted by the researcher: GeoJSON (geometry, Feature) or WKT, or 'lat, lon'."""
    text = (text or "").strip()
    if not text:
        raise ValueError("Paste a GeoJSON geometry, WKT, or 'latitude, longitude'.")
    m = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*[,;\s]\s*(-?\d+(?:\.\d+)?)\s*", text)
    if m:
        return point(float(m.group(1)), float(m.group(2)))
    if text[0] in "{[":
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise ValueError(f"This is not valid GeoJSON: {exc}") from exc
        if isinstance(data, dict) and data.get("type") == "Feature":
            data = data.get("geometry")
        if isinstance(data, dict) and data.get("type") == "FeatureCollection":
            geoms = [f.get("geometry") for f in data.get("features", []) if f.get("geometry")]
            data = join_parts([check(g) for g in geoms]) if geoms else None
        return check(data)
    from modules import geo_import
    geom = geo_import.parse_wkt(text)
    geom.pop("_m", None)
    geom.pop("_surface", None)
    return check(geom)


def guess_role(place_type: str = "", kind: str = "Point", category: str = "") -> str:
    text = f"{place_type} {category}".casefold()
    for role, words in _ROLE_WORDS:
        if any(w in text for w in words):
            return role
    return {"LineString": "route", "Polygon": "other"}.get(kind, "site")


# ------------------------------------------------------------------ approved shapes

def _now() -> str:
    return db.utc_now()


def _row(r) -> dict:
    d = dict(r)
    d["geometry"] = json.loads(d.get("geometry_json") or "null")
    return d


def _backfill(conn, entity_id: str) -> None:
    """A place located before shapes were kept separately: its point and its shape become approved shapes."""
    if conn.execute("SELECT 1 FROM entity_geometries WHERE entity_id = ? LIMIT 1", (entity_id,)).fetchone():
        return
    e = conn.execute("""SELECT e.latitude, e.longitude, e.geometry_json, e.geometry_type, e.coordinate_source, e.location_status,
                               c.name AS category FROM entities e LEFT JOIN entity_categories c ON c.category_id = e.category_id
                        WHERE e.entity_id = ?""", (entity_id,)).fetchone()
    if e is None:
        return
    certainty = e["location_status"] if e["location_status"] in CERTAINTY else "Uncertain"
    shape = None
    if e["geometry_json"]:
        try:
            shape = check(json.loads(e["geometry_json"]))
        except (ValueError, TypeError):
            shape = None
    if shape and shape["type"] != "Point":
        _insert(conn, entity_id, shape, role=guess_role("", kind_of(shape["type"]), e["category"] or ""), source=e["coordinate_source"] or "",
                certainty=certainty, primary=True)
    if e["latitude"] is not None and e["longitude"] is not None:
        try:
            p = point(e["latitude"], e["longitude"])
        except ValueError:
            return
        _insert(conn, entity_id, p, role=guess_role("", "Point", e["category"] or "") if not shape else "site",
                source=e["coordinate_source"] or "", certainty=certainty, primary=not (shape and shape["type"] != "Point"))


def _insert(conn, entity_id, geom, *, role, source, source_id=None, certainty="Uncertain", valid_from=None, valid_to=None,
            primary=False, note=None) -> int:
    rp = representative_point(geom)
    cur = conn.execute("""INSERT INTO entity_geometries (entity_id, role, geometry_type, geometry_json, latitude, longitude, source, source_id,
                          certainty, valid_from, valid_to, is_primary, note, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                       (entity_id, role if role in ROLES else "other", geom["type"], json.dumps(geom), rp[0] if rp else None, rp[1] if rp else None,
                        source or "", source_id, certainty if certainty in CERTAINTY else "Uncertain", valid_from or None, valid_to or None,
                        1 if primary else 0, note, _now()))
    return cur.lastrowid


def geometries(conn, entity_id: str) -> list[dict]:
    """The approved shapes of a place, primary first (a place located before this version is taken over first)."""
    _backfill(conn, entity_id)
    return [_row(r) for r in conn.execute("SELECT * FROM entity_geometries WHERE entity_id = ? ORDER BY is_primary DESC, geometry_id",
                                          (entity_id,))]


def secondary_shapes(conn, entity_ids: list[str]) -> dict[str, list[dict]]:
    """Approved shapes that are not primary, for drawing every shape of a place on the map."""
    if not entity_ids:
        return {}
    ph = ", ".join("?" for _ in entity_ids)
    out: dict[str, list[dict]] = {}
    for r in conn.execute(f"SELECT * FROM entity_geometries WHERE is_primary = 0 AND entity_id IN ({ph}) ORDER BY geometry_id", entity_ids):
        out.setdefault(r["entity_id"], []).append(_row(r))
    return out


def sync_primary(conn, entity_id: str) -> None:
    """Mirror the primary shape into the entity's own columns (what the map and the exports read).
    The point is the primary's own, else an approved point of the place, else a point inside the shape."""
    rows = conn.execute("SELECT * FROM entity_geometries WHERE entity_id = ? ORDER BY is_primary DESC, geometry_id", (entity_id,)).fetchall()
    if not rows:
        conn.execute("UPDATE entities SET latitude = NULL, longitude = NULL, geometry_json = NULL, geometry_type = 'Point', "
                     "coordinate_source = NULL, location_status = 'Uncertain' WHERE entity_id = ?", (entity_id,))
        return
    if not any(r["is_primary"] for r in rows):
        conn.execute("UPDATE entity_geometries SET is_primary = 1 WHERE geometry_id = ?", (rows[0]["geometry_id"],))
    p = rows[0]
    geom = json.loads(p["geometry_json"])
    lat, lon = p["latitude"], p["longitude"]
    if geom["type"] != "Point":
        pts = [r for r in rows[1:] if r["geometry_type"] == "Point"]
        if pts:
            lat, lon = pts[0]["latitude"], pts[0]["longitude"]
    conn.execute("UPDATE entities SET latitude = ?, longitude = ?, geometry_type = ?, geometry_json = ?, coordinate_source = ?, "
                 "location_status = ? WHERE entity_id = ?",
                 (lat, lon, geom["type"], None if geom["type"] == "Point" else p["geometry_json"], p["source"] or None,
                  p["certainty"] or "Uncertain", entity_id))


def add_geometry(conn, entity_id: str, geom: dict, *, role: str = "other", source: str = "manual", source_id: str | None = None,
                 certainty: str = "Uncertain", valid_from: str | None = None, valid_to: str | None = None, primary: bool = False,
                 note: str | None = None, only_if_unlocated: bool = False) -> int | None:
    """Approve a shape for a place directly (the researcher's own, or one they confirmed elsewhere).
    With only_if_unlocated, nothing happens when the place already has a shape (it becomes a candidate instead)."""
    geom = check(geom)
    existing = geometries(conn, entity_id)
    if only_if_unlocated and existing:
        key = source if source in SOURCES else next((k for k in SOURCES if _source_name(k).casefold() in (source or "").casefold()), "import")
        add_candidate(conn, entity_id, source=key, source_id=source_id, label=note or "", geometry=geom, description=source or "")
        return None
    same = next((g for g in existing if g["geometry_json"] == json.dumps(geom)), None)
    if same:                                   # the same shape again: no duplicate, but it can become the main one
        if primary and not same["is_primary"]:
            set_primary(conn, same["geometry_id"])
        return same["geometry_id"]
    if primary:
        conn.execute("UPDATE entity_geometries SET is_primary = 0 WHERE entity_id = ?", (entity_id,))
    gid = _insert(conn, entity_id, geom, role=role, source=source, source_id=source_id, certainty=certainty, valid_from=valid_from,
                  valid_to=valid_to, primary=primary or not existing, note=note)
    sync_primary(conn, entity_id)
    db.log_audit(conn, "entity_geometries", str(gid), "add", new_value=json.dumps(
        {"entity_id": entity_id, "type": geom["type"], "role": role, "source": source, "primary": bool(primary or not existing)}, ensure_ascii=False))
    return gid


def update_geometry(conn, geometry_id: int, **fields) -> None:
    row = conn.execute("SELECT * FROM entity_geometries WHERE geometry_id = ?", (geometry_id,)).fetchone()
    if row is None:
        raise ValueError("No such shape.")
    allowed = {"role", "certainty", "valid_from", "valid_to", "note", "source", "geometry"}
    sets, vals, old = [], [], {}
    for k, v in fields.items():
        if k not in allowed:
            raise ValueError(k)
        if k == "role" and v not in ROLES:
            raise ValueError(v)
        if k == "certainty" and v not in CERTAINTY:
            raise ValueError(v)
        if k == "geometry":
            g = check(v)
            rp = representative_point(g)
            sets += ["geometry_json = ?", "geometry_type = ?", "latitude = ?", "longitude = ?"]
            vals += [json.dumps(g), g["type"], rp[0], rp[1]]
            old["geometry_type"] = row["geometry_type"]
            continue
        sets.append(f"{k} = ?")
        vals.append(v if v != "" else None)
        old[k] = row[k]
    if not sets:
        return
    conn.execute(f"UPDATE entity_geometries SET {', '.join(sets)}, updated_at = ? WHERE geometry_id = ?", vals + [_now(), geometry_id])
    sync_primary(conn, row["entity_id"])
    db.log_audit(conn, "entity_geometries", str(geometry_id), "update", old_value=json.dumps(old, ensure_ascii=False),
                 new_value=json.dumps({k: (v if k != "geometry" else v["type"]) for k, v in fields.items()}, ensure_ascii=False))


def set_primary(conn, geometry_id: int) -> None:
    row = conn.execute("SELECT entity_id FROM entity_geometries WHERE geometry_id = ?", (geometry_id,)).fetchone()
    if row is None:
        raise ValueError("No such shape.")
    conn.execute("UPDATE entity_geometries SET is_primary = CASE WHEN geometry_id = ? THEN 1 ELSE 0 END WHERE entity_id = ?",
                 (geometry_id, row["entity_id"]))
    sync_primary(conn, row["entity_id"])
    db.log_audit(conn, "entity_geometries", str(geometry_id), "set_primary", new_value=row["entity_id"])


def delete_geometry(conn, geometry_id: int) -> None:
    row = conn.execute("SELECT * FROM entity_geometries WHERE geometry_id = ?", (geometry_id,)).fetchone()
    if row is None:
        return
    conn.execute("DELETE FROM entity_geometries WHERE geometry_id = ?", (geometry_id,))
    conn.execute("UPDATE location_candidates SET status = 'pending', geometry_id = NULL, decided_at = NULL WHERE geometry_id = ?", (geometry_id,))
    sync_primary(conn, row["entity_id"])
    db.log_audit(conn, "entity_geometries", str(geometry_id), "delete",
                 old_value=json.dumps({k: row[k] for k in row.keys()}, ensure_ascii=False))


# ------------------------------------------------------------------ candidates

def add_candidate(conn, entity_id: str, *, source: str, geometry: dict, source_id: str | None = None, label: str = "",
                  place_type: str = "", admin: str = "", country: str = "", description: str = "", score: float | None = None,
                  query: str = "") -> int | None:
    """A possible location waiting for the researcher. The same source record for the same place is not added twice
    while it is pending or approved; one the researcher rejected is not offered again."""
    geometry = check(geometry)
    gjson = json.dumps(geometry)
    if source_id:
        dup = conn.execute("SELECT candidate_id FROM location_candidates WHERE entity_id = ? AND source = ? AND source_id = ? "
                           "AND geometry_type = ?", (entity_id, source, source_id, geometry["type"])).fetchone()
    else:
        dup = conn.execute("SELECT candidate_id FROM location_candidates WHERE entity_id = ? AND source = ? AND geometry_json = ?",
                           (entity_id, source, gjson)).fetchone()
    if dup:
        return None
    rp = representative_point(geometry)
    cur = conn.execute("""INSERT INTO location_candidates (entity_id, source, source_id, label, place_type, admin, country, description,
                          geometry_type, geometry_json, latitude, longitude, score, query, created_at)
                          VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                       (entity_id, source, source_id, label, place_type, admin, country, description, geometry["type"], gjson,
                        rp[0] if rp else None, rp[1] if rp else None, score, query, _now()))
    return cur.lastrowid


def candidates(conn, entity_id: str | None = None, status: str = "pending") -> list[dict]:
    q = "SELECT * FROM location_candidates WHERE status = ?"
    args: list = [status]
    if entity_id:
        q += " AND entity_id = ?"
        args.append(entity_id)
    return [_row(r) for r in conn.execute(q + " ORDER BY entity_id, score DESC, candidate_id", args)]


def pending_counts(conn) -> dict[str, int]:
    return {r[0]: r[1] for r in conn.execute("SELECT entity_id, COUNT(*) FROM location_candidates WHERE status = 'pending' GROUP BY entity_id")}


def approve(conn, candidate_id: int, *, role: str | None = None, primary: bool = False, certainty: str | None = None,
            valid_from: str | None = None, valid_to: str | None = None) -> int:
    c = conn.execute("SELECT * FROM location_candidates WHERE candidate_id = ?", (candidate_id,)).fetchone()
    if c is None or c["status"] != "pending":
        raise ValueError("This candidate is no longer waiting for a decision.")
    geom = json.loads(c["geometry_json"])
    cert = certainty or {"whg": "Historical", "manual": "Certain"}.get(c["source"], "Authority" if c["source"] in ("wikidata", "osm") else "Uncertain")
    label = " ".join(x for x in (_source_name(c["source"]), c["source_id"] or "") if x)
    gid = add_geometry(conn, c["entity_id"], geom, role=role or guess_role(c["place_type"] or "", kind_of(c["geometry_type"])),
                       source=label, source_id=c["source_id"], certainty=cert, valid_from=valid_from, valid_to=valid_to, primary=primary,
                       note=c["label"] or None)
    conn.execute("UPDATE location_candidates SET status = 'approved', geometry_id = ?, decided_at = ? WHERE candidate_id = ?",
                 (gid, _now(), candidate_id))
    return gid


def reject(conn, candidate_ids) -> int:
    ids = [candidate_ids] if isinstance(candidate_ids, int) else list(candidate_ids)
    n = 0
    for cid in ids:
        n += conn.execute("UPDATE location_candidates SET status = 'rejected', decided_at = ? WHERE candidate_id = ? AND status = 'pending'",
                          (_now(), cid)).rowcount
    if n:
        db.log_audit(conn, "location_candidates", ",".join(map(str, ids)), "reject")
    return n


def reopen(conn, candidate_id: int) -> None:
    conn.execute("UPDATE location_candidates SET status = 'pending', decided_at = NULL WHERE candidate_id = ? AND status = 'rejected'",
                 (candidate_id,))


def separate(conn, candidate_id: int, *, name: str, mention_ids: list[str], role: str | None = None) -> str:
    """A candidate that is a different place with the same name: create a new place (same category) with this
    location, and move the chosen mentions to it."""
    from database import entity_ops
    c = conn.execute("SELECT * FROM location_candidates WHERE candidate_id = ?", (candidate_id,)).fetchone()
    if c is None or c["status"] != "pending":
        raise ValueError("This candidate is no longer waiting for a decision.")
    e = conn.execute("SELECT profile_id, category_id, canonical_name FROM entities WHERE entity_id = ?", (c["entity_id"],)).fetchone()
    name = (name or "").strip()
    if not name:
        raise ValueError("The new place needs a name.")
    new_id = entity_ops.create_entity(conn, e["profile_id"], name, e["category_id"], alt_names=e["canonical_name"] if name != e["canonical_name"] else None,
                                      description=c["label"] or None)
    for mid in mention_ids:
        entity_ops.reassign_mention(conn, mid, new_id)
    conn.execute("UPDATE location_candidates SET entity_id = ? WHERE candidate_id = ?", (new_id, candidate_id))
    gid = approve(conn, candidate_id, role=role, primary=True)
    db.log_audit(conn, "entities", new_id, "separated", new_value=json.dumps(
        {"from": c["entity_id"], "mentions": len(mention_ids), "geometry_id": gid}, ensure_ascii=False))
    return new_id


def _source_name(source: str) -> str:
    return {"wikidata": "Wikidata", "osm": "OpenStreetMap", "whg": "World Historical Gazetteer", "layer": "Layer", "manual": "Researcher",
            "import": "Import"}.get(source, source)


# ------------------------------------------------------------------ context for telling namesakes apart

def context_centre(conn, entity_id: str) -> tuple[float, float] | None:
    """The middle (median lat, median lon) of the other located places mentioned in the same documents:
    a namesake far from the text's own geography is probably not the one meant."""
    rows = conn.execute("""SELECT DISTINCT e.entity_id, e.latitude, e.longitude FROM mentions m JOIN entities e ON e.entity_id = m.entity_id
                           WHERE m.deleted_at IS NULL AND e.deleted_at IS NULL AND e.latitude IS NOT NULL AND e.entity_id != ?
                             AND m.doc_id IN (SELECT doc_id FROM mentions WHERE entity_id = ? AND deleted_at IS NULL)""",
                        (entity_id, entity_id)).fetchall()
    if not rows:
        return None
    lats = sorted(r["latitude"] for r in rows)
    lons = sorted(r["longitude"] for r in rows)
    return lats[len(lats) // 2], lons[len(lons) // 2]


def score(c: dict, *, name: str, names: list[str], centre: tuple[float, float] | None, kind: str, countries) -> tuple[float, float | None]:
    """A rough ranking: same name, the text's own region, the chosen shape type, the chosen countries.
    Returns (score, distance in km from the text's other places or None)."""
    s = 0.0
    wanted = {norm_name(n) for n in [name, *names] if n}
    if norm_name(c.get("label", "")) in wanted or any(norm_name(x) in wanted for x in c.get("names", [])):
        s += 2
    dist = None
    rp = representative_point(c["geometry"])
    if centre and rp:
        dist = distance_km(centre, rp)
        s += 3 if dist <= 25 else 2 if dist <= 100 else 1 if dist <= 300 else 0
    if kind_of(c["geometry"]["type"]) == kind:
        s += 1
    if countries and (c.get("country_code") or "").lower() in countries:
        s += 1
    return s, dist


# ------------------------------------------------------------------ look-ups (on request)

def _nominatim(path: str, params: dict) -> dict:
    import requests
    from modules.authorities.wikidata import USER_AGENT
    r = requests.get(f"{NOMINATIM}/{path}", params=params, timeout=40, headers={"User-Agent": USER_AGENT})
    if r.status_code != 200:
        raise RuntimeError(f"OpenStreetMap answered {r.status_code}")
    return r.json()


def osm_candidates(name: str | None = None, *, countries=DEFAULT_COUNTRIES, relation: str | None = None, limit: int = 8, fetch=None) -> list[dict]:
    """Up to `limit` OpenStreetMap matches (Nominatim), each with its own shape, type and address."""
    from modules import spatial
    fetch = fetch or _nominatim
    params = {"format": "geojson", "polygon_geojson": 1, "polygon_threshold": 0.0005, "addressdetails": 1}
    if relation:
        data = fetch("lookup", {**params, "osm_ids": f"R{relation}"})
    elif name:
        p = {**params, "q": name, "limit": limit}
        if countries:
            p["countrycodes"] = ",".join(countries)
        data = fetch("search", p)
    else:
        return []
    out = []
    for f in (data or {}).get("features", []):
        g = f.get("geometry") or {}
        if g.get("type") not in GEOMETRY_TYPES:
            continue
        try:
            g = check(spatial.simplify(g))
        except ValueError:
            continue
        p = f.get("properties") or {}
        addr = p.get("address") or {}
        kind = " / ".join(x for x in (p.get("category"), p.get("type"), p.get("addresstype")) if x)
        admin = ", ".join(x for x in (addr.get("county") or addr.get("state_district"), addr.get("state"), addr.get("country")) if x)
        out.append({"source": "osm", "source_id": f"{p.get('osm_type', '')}/{p.get('osm_id', '')}".strip("/"),
                    "label": p.get("name") or (p.get("display_name") or "").split(",")[0], "place_type": kind, "admin": admin,
                    "country": addr.get("country", ""), "country_code": (addr.get("country_code") or "").lower(),
                    "description": p.get("display_name", ""), "geometry": g, "names": []})
    return out


def wikidata_candidates(name: str | None = None, *, qid: str | None = None, search=None, fetch=None) -> list[dict]:
    """Wikidata items with coordinates: the linked item, or items found by name (Bengali, then English)."""
    from modules import place_data
    items = []
    if qid:
        try:
            items = [(fetch or place_data.fetch)(qid)]
        except Exception:
            items = []
    elif name:
        items = (search or place_data.search)(name)
    out = []
    for d in items:
        if d.get("latitude") is None:
            continue
        chain = d.get("admin_chain") or d.get("located_in") or []
        out.append({"source": "wikidata", "source_id": d["qid"], "label": d.get("label_bn") or d.get("label_en") or d["qid"],
                    "place_type": ", ".join(t["label"] for t in d.get("types", [])[:3]),
                    "admin": " › ".join(c["label"] for c in chain), "country": ", ".join(c["label"] for c in d.get("country", [])),
                    "country_code": {"Q668": "in", "Q902": "bd", "Q837": "np", "Q843": "pk", "Q917": "bt", "Q836": "mm"}.get(
                        (d.get("country") or [{}])[0].get("qid", ""), ""),
                    "description": d.get("description_en") or d.get("description_bn") or "",
                    "geometry": point(d["latitude"], d["longitude"]),
                    "names": [d.get("label_bn"), d.get("label_en"), *d.get("aliases_bn", []), *d.get("aliases_en", [])],
                    "osm_relation": d.get("osm_relation")})
    return out


def find(conn, entity: dict, *, sources=("wikidata", "osm"), countries=DEFAULT_COUNTRIES, kind: str = "Point",
         wd_search=None, wd_fetch=None, osm_fetch=None, pause: float = 1.1) -> int:
    """Look a place up and store what was found as candidates (nothing is approved). Returns the number added."""
    from modules import spatial
    eid, name = entity["entity_id"], entity["canonical_name"]
    names = [x.strip() for x in re.split(r"[;,]", entity.get("alt_names") or "") if x.strip()]
    found: list[dict] = []
    relation = None
    if "wikidata" in sources:
        qid = spatial.wikidata_id(conn, eid)
        linked = wikidata_candidates(qid=qid, fetch=wd_fetch) if qid else []
        for c in linked:
            c["linked"] = True
            relation = c.get("osm_relation") or relation
        found += linked
        if not qid:
            found += wikidata_candidates(name, search=wd_search)
    if "osm" in sources:
        if relation:
            found += osm_candidates(relation=relation, fetch=osm_fetch)
            if pause:
                time.sleep(pause)
        found += osm_candidates(name, countries=countries, fetch=osm_fetch)
        if pause:
            time.sleep(pause)
    centre = context_centre(conn, eid)
    added = 0
    for c in found:
        s, dist = score(c, name=name, names=names, centre=centre, kind=kind, countries=countries)
        if c.get("linked"):
            s += 3
        desc = c["description"]
        if dist is not None:
            desc = f"{dist:.0f} km from the text's other places" + (f" · {desc}" if desc else "")
        if add_candidate(conn, eid, source=c["source"], source_id=c["source_id"], label=c["label"], place_type=c["place_type"],
                         admin=c["admin"], country=c["country"], description=desc, geometry=c["geometry"], score=s, query=name):
            added += 1
    return added


def single_matches(conn) -> list[dict]:
    """Pending candidates that are the only one for their place and match its name: safe to approve in bulk, if the researcher agrees."""
    out = []
    by_entity: dict[str, list[dict]] = {}
    for c in candidates(conn):
        by_entity.setdefault(c["entity_id"], []).append(c)
    for eid, cs in by_entity.items():
        if len(cs) != 1:
            continue
        e = conn.execute("SELECT canonical_name, alt_names FROM entities WHERE entity_id = ?", (eid,)).fetchone()
        wanted = {norm_name(e["canonical_name"])} | {norm_name(x) for x in re.split(r"[;,]", e["alt_names"] or "") if x.strip()}
        if norm_name(cs[0]["label"]) in wanted and not geometries(conn, eid):
            out.append(cs[0])
    return out
