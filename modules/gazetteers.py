"""Online sources for places and context layers. Every call is started by the researcher; only names, IDs, coordinates
or a map rectangle are sent — never text from the documents.

- World Historical Gazetteer (WHG): match place names (with country, a circle round a known location and a period), fetch a
  place record (name variants with languages and time spans, geometry, links). Needs the researcher's WHG token.
- Wikidata as the hub: the other IDs a Wikidata item lists (GeoNames, OpenStreetMap, Who's On First, Getty TGN).
- OpenStreetMap through Overpass: features of chosen kinds inside a rectangle round the places, one query per request.
- geoBoundaries (administrative boundaries) and Natural Earth (rivers, lakes, coastlines, countries), clipped to the area.
"""
from __future__ import annotations

import json
import time
from datetime import date

USER_AGENT = "ANVAYA/1.0 (local-first Digital Humanities workstation; researcher-initiated requests)"
WHG = "https://whgazetteer.org"
OVERPASS = "https://overpass-api.de/api/interpreter"
GEOBOUNDARIES = "https://www.geoboundaries.org/api/current/gbOpen/{iso}/{level}/"
NATURAL_EARTH = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/{name}.geojson"
MAX_AREA_DEG2 = 1.5            # an Overpass rectangle larger than this (about 165 km × 165 km) is refused


class SourceError(RuntimeError):
    pass


def _requests():
    import requests
    return requests


def http_get(url, params=None, timeout=60):
    r = _requests().get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=timeout)
    return r.status_code, r.headers, r.content


def http_post(url, data=None, json_body=None, timeout=90):
    r = _requests().post(url, data=data, json=json_body, headers={"User-Agent": USER_AGENT}, timeout=timeout)
    return r.status_code, r.headers, r.content


# ------------------------------------------------------------------ authorities

AUTHORITIES = (
    ("World Historical Gazetteer", "whg", "https://whgazetteer.org/entity/", "World Historical Gazetteer, University of Pittsburgh."),
    ("OpenStreetMap", "osm", "https://www.openstreetmap.org/", "© OpenStreetMap contributors (ODbL 1.0)."),
    ("Who's On First", "wof", "https://spelunker.whosonfirst.org/id/", "Who's On First (licence: https://whosonfirst.org/docs/licenses/)."),
    ("Getty Thesaurus of Geographic Names", "tgn", "http://vocab.getty.edu/tgn/", "Getty TGN (ODC-By 1.0)."),
)


def ensure_authorities(conn) -> dict[str, int]:
    """Make sure the authorities used here exist (rows, not schema); returns namespace -> authority_id."""
    from database import db
    db.init_external_authorities(conn)
    for name, ns, base, attribution in AUTHORITIES:
        if not conn.execute("SELECT 1 FROM external_authorities WHERE namespace = ?", (ns,)).fetchone():
            conn.execute("INSERT INTO external_authorities (provider_name, namespace, base_uri, enabled, attribution, created_at) "
                         "VALUES (?, ?, ?, 1, ?, ?)", (name, ns, base, attribution, db.utc_now()))
    return {r[0]: r[1] for r in conn.execute("SELECT namespace, authority_id FROM external_authorities")}


def add_identifier(conn, entity_id: str, namespace: str, identifier: str, label: str = "", note: str = "") -> bool:
    """Record an identifier the researcher accepted. Returns False if it was already there."""
    from database import db
    ids = ensure_authorities(conn)
    if namespace not in ids:
        raise ValueError(namespace)
    if conn.execute("SELECT 1 FROM entity_identifiers WHERE entity_id = ? AND authority_id = ? AND external_identifier = ?",
                    (entity_id, ids[namespace], identifier)).fetchone():
        return False
    db.add_entity_identifier(conn, entity_id, ids[namespace], identifier, uri_for(namespace, identifier), label, researcher_note=note)
    db.log_audit(conn, "entities", entity_id, "identifier_added", new_value=f"{namespace}:{identifier}")
    return True


def uri_for(namespace: str, identifier: str) -> str:
    if namespace == "whg":
        return f"{WHG}/entity/{identifier}/" if identifier.startswith("place:") else f"{WHG}/entity/place:{identifier}/"
    if namespace == "geonames":
        return f"https://sws.geonames.org/{identifier}/"
    if namespace == "osm":
        return f"https://www.openstreetmap.org/{identifier}" if "/" in identifier else f"https://www.openstreetmap.org/relation/{identifier}"
    if namespace == "wof":
        return f"https://spelunker.whosonfirst.org/id/{identifier}/"
    if namespace == "tgn":
        return f"http://vocab.getty.edu/tgn/{identifier}"
    if namespace == "wikidata":
        return f"http://www.wikidata.org/entity/{identifier}"
    return identifier


def existing_ids(conn, entity_id: str) -> set[tuple[str, str]]:
    return {(r[0], r[1]) for r in conn.execute("""SELECT ea.namespace, ei.external_identifier FROM entity_identifiers ei
                                                  JOIN external_authorities ea ON ea.authority_id = ei.authority_id WHERE ei.entity_id = ?""",
                                               (entity_id,))}


# ------------------------------------------------------------------ Wikidata as the hub

def hub_ids(wikidata: dict) -> list[dict]:
    """The other identifiers a stored Wikidata place record lists."""
    out = []
    for key, ns, label in (("geonames_id", "geonames", "GeoNames"), ("osm_relation", "osm", "OpenStreetMap relation"),
                           ("wof_id", "wof", "Who's On First"), ("tgn_id", "tgn", "Getty TGN")):
        value = wikidata.get(key)
        if value:
            ident = f"relation/{value}" if ns == "osm" else str(value)
            out.append({"namespace": ns, "identifier": ident, "source": label, "uri": uri_for(ns, ident)})
    return out


# ------------------------------------------------------------------ World Historical Gazetteer

def whg_query(name: str, *, countries=None, lat=None, lng=None, radius_km=None, start=None, end=None, mode="fuzzy", limit=8) -> dict:
    q = {"query": name, "mode": mode, "limit": limit}
    if countries:
        q["countries"] = list(countries)
    if lat is not None and lng is not None and radius_km:
        q.update({"lat": lat, "lng": lng, "radius": min(float(radius_km), 500)})
    if start is not None:
        q["start"] = int(start)
    if end is not None:
        q["end"] = int(end)
    return q


def whg_reconcile(queries: dict[str, dict], token: str, *, post=None, sleep=time.sleep) -> dict[str, list[dict]]:
    """Batches of at most 50 queries. Returns key -> candidates (best first). Raises SourceError with a plain reason."""
    if not token:
        raise SourceError("whg_token")
    post = post or http_post
    out: dict[str, list[dict]] = {}
    keys = list(queries)
    for i in range(0, len(keys), 50):
        batch = {k: queries[k] for k in keys[i:i + 50]}
        for attempt in (1, 2):
            status, headers, body = post(f"{WHG}/reconcile?token={token}", json_body={"queries": batch})
            if status == 429 and attempt == 1:
                sleep(min(float((headers or {}).get("Retry-After", 5) or 5), 30))
                continue
            break
        if status == 401:
            raise SourceError("whg_unauthorised")
        if status in (502, 503, 504):
            raise SourceError("whg_unavailable")
        if status != 200:
            raise SourceError(f"whg_http_{status}")
        data = json.loads(body.decode("utf-8"))
        for k in batch:
            res = (data.get(k) or {}).get("result") or []
            out[k] = [{"id": c.get("id"), "name": c.get("name"), "score": c.get("score"), "match": bool(c.get("match")),
                       "description": c.get("description") or "", "ccodes": c.get("ccodes") or [], "point": c.get("repr_point"),
                       "alt_names": c.get("alt_names") or [],
                       "place_types": [t.get("identifier") if isinstance(t, dict) else str(t) for t in c.get("place_types") or []],
                       "namespace": c.get("namespace") or "", "confidence": c.get("confidence")} for c in res]
    return out


def whg_place(place_id: str, token: str, *, get=None) -> dict:
    """A WHG place record (Linked Places format)."""
    get = get or http_get
    pid = place_id if place_id.startswith("place:") else f"place:{place_id}"
    status, _, body = get(f"{WHG}/entity/{pid}/api", params={"token": token})
    if status == 401:
        raise SourceError("whg_unauthorised")
    if status == 404:
        raise SourceError("whg_not_found")
    if status == 451:
        raise SourceError("whg_restricted")
    if status in (502, 503, 504):
        raise SourceError("whg_unavailable")
    if status != 200:
        raise SourceError(f"whg_http_{status}")
    return json.loads(body.decode("utf-8"))


def summarise_whg(record: dict) -> dict:
    """What ANVAYA keeps from a WHG record: names with language and time span, a point, links, the record's own period."""
    def span(when):
        spans = (when or {}).get("timespans") or []
        if not spans:
            return ""
        s = spans[0]
        def year(v):
            if isinstance(v, dict):
                v = v.get("earliest") or v.get("in") or v.get("latest")
            return str(v or "")[:4].lstrip("0") or ""
        a, b = year(s.get("start")), year(s.get("end"))
        return f"{a}–{b}" if (a or b) and a != b else a
    names = []
    for n in record.get("names") or []:
        t = (n.get("toponym") or "").strip()
        if t:
            names.append({"toponym": t, "lang": n.get("lang") or "", "when": span(n.get("when"))})
    geom = record.get("geometry") or {}
    if geom.get("type") == "GeometryCollection":
        geom = next((g for g in geom.get("geometries") or [] if g.get("type") == "Point"), (geom.get("geometries") or [{}])[0])
    point = geom.get("coordinates") if geom.get("type") == "Point" else None
    props = record.get("properties") or {}
    return {"id": record.get("@id") or props.get("id") or "", "title": props.get("title") or (names[0]["toponym"] if names else ""),
            "ccodes": props.get("ccodes") or [], "names": names, "point": point, "geometry": geom or None,
            "links": [l.get("identifier") for l in record.get("links") or [] if l.get("identifier")],
            "types": [t.get("sourceLabel") or t.get("identifier") or t.get("label") for t in record.get("types") or [] if isinstance(t, dict)],
            "when": span(record.get("when")), "attribution": _attribution(record.get("attribution")),
            "licence": (record.get("attribution") or {}).get("license__spdx_id", "") if isinstance(record.get("attribution"), dict) else ""}


def _attribution(a) -> str:
    if isinstance(a, dict):
        parts = [a.get("citation_text") or a.get("name") or "", a.get("license__label") or a.get("license__spdx_id") or ""]
        return " · ".join(p for p in parts if p)
    return str(a or "")


def native_id(whg_id: str) -> tuple[str, str] | None:
    """place:wd:Q622612 -> (wikidata, Q622612); place:gn:1277324 -> (geonames, 1277324); place:osm:w102149972 -> (osm, way/102149972)."""
    parts = (whg_id or "").split(":")
    if len(parts) < 3 or parts[0] != "place":
        return None
    ns, ident = parts[1], ":".join(parts[2:])
    if ns == "wd" and ident.startswith("Q"):
        return "wikidata", ident
    if ns == "gn" and ident.isdigit():
        return "geonames", ident
    if ns == "tgn" and ident.isdigit():
        return "tgn", ident
    if ns == "osm" and ident[:1] in "nwr" and ident[1:].isdigit():
        return "osm", {"n": "node", "w": "way", "r": "relation"}[ident[0]] + "/" + ident[1:]
    return None


def save_whg(conn, entity_id: str, place_id: str, summary: dict, *, names: list[str] = (), take_point: bool = False) -> dict:
    """Store an accepted WHG match: identifier, record snapshot, chosen name variants, and its point if the place has none."""
    from database import db, entity_ops
    entity_ops.ensure_external_tables(conn)
    pid = place_id if place_id.startswith("place:") else f"place:{place_id}"
    done = {"identifier": add_identifier(conn, entity_id, "whg", pid, summary.get("title", ""), "Confirmed in World Historical Gazetteer"),
            "names": 0, "point": False, "native": None}
    native = native_id(pid)
    if native and not any(ns == native[0] for ns, _ in existing_ids(conn, entity_id)):   # never a second, conflicting ID                                     # the record's own source: a Wikidata, GeoNames, TGN or OSM identifier
        if add_identifier(conn, entity_id, native[0], native[1], summary.get("title", ""), f"Via World Historical Gazetteer {pid}"):
            done["native"] = f"{native[0]}:{native[1]}"
    conn.execute("INSERT OR REPLACE INTO entity_external_data VALUES (?, 'whg', ?, ?, ?)",
                 (entity_id, pid, json.dumps(summary, ensure_ascii=False), db.utc_now()))
    e = conn.execute("SELECT canonical_name, alt_names, latitude, geometry_json FROM entities WHERE entity_id = ?", (entity_id,)).fetchone()
    if names:
        current = [e["canonical_name"]] + [x.strip() for x in (e["alt_names"] or "").replace(";", ",").split(",") if x.strip()]
        new = [n for n in dict.fromkeys(names) if n and n not in current]
        if new:
            conn.execute("UPDATE entities SET alt_names = ? WHERE entity_id = ?", (", ".join(current[1:] + new), entity_id))
            done["names"] = len(new)
    if take_point and summary.get("point"):
        from modules import locations
        lon, lat = summary["point"][:2]
        # the main location only for a place that has none; otherwise a candidate to compare in Spatial Analysis
        gid = locations.add_geometry(conn, entity_id, locations.point(lat, lon), role="historical", source=f"World Historical Gazetteer {pid}",
                                     source_id=pid, certainty="Historical", only_if_unlocated=True)
        done["point"] = gid is not None
    db.log_audit(conn, "entities", entity_id, "whg_saved", new_value=json.dumps({"id": pid, **done}, ensure_ascii=False))
    return done


# ------------------------------------------------------------------ the area of interest

def area_of(points: list[tuple[float, float]], pad: float = 0.08, min_span: float = 0.1) -> tuple[float, float, float, float] | None:
    """(south, west, north, east) round (lon, lat) points, padded."""
    if not points:
        return None
    lons, lats = [p[0] for p in points], [p[1] for p in points]
    w, e, s, n = min(lons), max(lons), min(lats), max(lats)
    dx, dy = max(e - w, min_span), max(n - s, min_span)
    cx, cy = (w + e) / 2, (s + n) / 2
    dx, dy = dx * (1 + 2 * pad), dy * (1 + 2 * pad)
    return (round(cy - dy / 2, 4), round(cx - dx / 2, 4), round(cy + dy / 2, 4), round(cx + dx / 2, 4))


def area_size(area) -> float:
    s, w, n, e = area
    return abs(n - s) * abs(e - w)


def _bbox(geom) -> tuple[float, float, float, float] | None:
    pts = []

    def walk(c):
        if c and isinstance(c[0], (int, float)):
            pts.append(c)
        else:
            for x in c or []:
                walk(x)
    if geom.get("type") == "GeometryCollection":
        for g in geom.get("geometries") or []:
            walk(g.get("coordinates"))
    else:
        walk(geom.get("coordinates"))
    if not pts:
        return None
    return min(p[1] for p in pts), min(p[0] for p in pts), max(p[1] for p in pts), max(p[0] for p in pts)


def _parts(geom):
    """A multi-part geometry as its parts, so that a country with islands across the world is not kept everywhere."""
    kind = geom.get("type")
    if kind in ("MultiPolygon", "MultiLineString", "MultiPoint"):
        single = kind.replace("Multi", "")
        return [{"type": single, "coordinates": c} for c in geom.get("coordinates") or []]
    if kind == "GeometryCollection":
        return [p for g in geom.get("geometries") or [] for p in _parts(g)]
    return [geom]


def clip(features: list[dict], area) -> list[dict]:
    """Keep the features with at least one part whose bounding box meets the area (kept whole)."""
    s, w, n, e = area
    out = []
    for f in features:
        for part in _parts(f.get("geometry") or {}):
            b = _bbox(part)
            if b and not (b[0] > n or b[2] < s or b[1] > e or b[3] < w):
                out.append(f)
                break
    return out


# ------------------------------------------------------------------ OpenStreetMap (Overpass)

OSM_PRESETS = {
    "waterways": ['way["waterway"~"^(river|stream|canal|drain)$"]'],
    "water": ['way["natural"="water"]', 'relation["natural"="water"]'],
    "settlements": ['node["place"~"^(city|town|village|hamlet|suburb|isolated_dwelling)$"]'],
    "ghats": ['node["amenity"="ferry_terminal"]', 'node["man_made"="pier"]', 'node["leisure"="slipway"]', 'node["name"~"ঘাট|[Gg]hat"]'],
    "markets": ['node["amenity"="marketplace"]', 'way["amenity"="marketplace"]'],
    "worship": ['node["amenity"="place_of_worship"]', 'way["amenity"="place_of_worship"]'],
    "historic": ['node["historic"]', 'way["historic"]'],
    "forests": ['way["landuse"="forest"]', 'way["natural"="wood"]', 'relation["natural"="wood"]'],
    "roads": ['way["highway"~"^(trunk|primary|secondary|tertiary)$"]'],
    "railways": ['way["railway"="rail"]'],
}
_AREA_TAGS = ("natural", "landuse", "amenity", "historic", "building", "leisure", "place")


def overpass_query(presets: list[str], area) -> str:
    s, w, n, e = area
    box = f"({s},{w},{n},{e})"
    parts = [f"{sel}{box};" for p in presets for sel in OSM_PRESETS[p]]
    return f"[out:json][timeout:90];({''.join(parts)});out tags geom 4000;"


def _way_geometry(geometry, tags):
    coords = [[p["lon"], p["lat"]] for p in geometry or [] if "lon" in p]
    if len(coords) < 2:
        return None
    closed = coords[0] == coords[-1] and len(coords) >= 4
    if closed and (tags.get("area") == "yes" or any(k in tags for k in _AREA_TAGS)) and "waterway" not in tags and "highway" not in tags:
        return {"type": "Polygon", "coordinates": [coords]}
    return {"type": "LineString", "coordinates": coords}


def parse_overpass(data: dict) -> list[dict]:
    feats = []
    for el in data.get("elements") or []:
        tags = el.get("tags") or {}
        geom = None
        if el.get("type") == "node" and "lon" in el:
            geom = {"type": "Point", "coordinates": [el["lon"], el["lat"]]}
        elif el.get("type") == "way":
            geom = _way_geometry(el.get("geometry"), tags)
        elif el.get("type") == "relation":
            rings, lines = [], []
            for m in el.get("members") or []:
                g = _way_geometry(m.get("geometry"), {"area": "yes"} if m.get("role") == "outer" else {})
                if not g:
                    continue
                (rings if g["type"] == "Polygon" else lines).append(g["coordinates"] if g["type"] == "LineString" else g["coordinates"])
            if rings:
                geom = {"type": "MultiPolygon", "coordinates": rings}
            elif lines:
                geom = {"type": "MultiLineString", "coordinates": lines}
        if not geom:
            continue
        props = {k: v for k, v in tags.items()}
        props["name"] = tags.get("name:bn") or tags.get("name") or tags.get("name:en") or ""
        props["osm_id"] = f"{el.get('type')}/{el.get('id')}"
        feats.append({"type": "Feature", "geometry": geom, "properties": props})
    return feats


def fetch_osm(presets: list[str], area, *, post=None) -> tuple[list[dict], str]:
    if not presets:
        raise SourceError("osm_nothing")
    if area_size(area) > MAX_AREA_DEG2:
        raise SourceError("osm_area_too_large")
    query = overpass_query(presets, area)
    status, _, body = (post or http_post)(OVERPASS, data={"data": query})
    if status == 429:
        raise SourceError("osm_busy")
    if status != 200:
        raise SourceError(f"osm_http_{status}")
    return parse_overpass(json.loads(body.decode("utf-8"))), query


# ------------------------------------------------------------------ geoBoundaries and Natural Earth

def fetch_geoboundaries(iso: str, level: str, area=None, *, get=None) -> tuple[list[dict], dict]:
    """A country's boundaries at one level (simplified geometry), clipped to the area. Returns features and metadata."""
    get = get or http_get
    status, _, body = get(GEOBOUNDARIES.format(iso=iso.upper(), level=level.upper()))
    if status != 200:
        raise SourceError(f"gb_http_{status}")
    meta = json.loads(body.decode("utf-8"))
    if isinstance(meta, list):
        meta = meta[0] if meta else {}
    url = meta.get("simplifiedGeometryGeoJSON") or meta.get("gjDownloadURL")
    if not url:
        raise SourceError("gb_no_file")
    status, _, body = get(url, timeout=180)
    if status != 200:
        raise SourceError(f"gb_http_{status}")
    feats = [f for f in json.loads(body.decode("utf-8")).get("features") or [] if f.get("geometry")]
    for f in feats:
        p = f.setdefault("properties", {})
        p.setdefault("name", p.get("shapeName") or "")
    if area:
        feats = clip(feats, area)
    info = {"licence": meta.get("boundaryLicense") or "", "licence_detail": meta.get("licenseDetail") or "",
            "source": meta.get("boundarySource") or "", "year": str(meta.get("boundaryYearRepresented") or ""),
            "url": url, "name": meta.get("boundaryName") or iso.upper()}
    return feats, info


NATURAL_EARTH_LAYERS = {
    "rivers": "ne_10m_rivers_lake_centerlines",
    "lakes": "ne_10m_lakes",
    "coastline": "ne_10m_coastline",
    "countries_india_view": "ne_10m_admin_0_countries_ind",
    "states": "ne_10m_admin_1_states_provinces",
    "places": "ne_10m_populated_places_simple",
}


def fetch_natural_earth(key: str, area=None, *, get=None) -> tuple[list[dict], str]:
    name = NATURAL_EARTH_LAYERS[key]
    url = NATURAL_EARTH.format(name=name)
    status, _, body = (get or http_get)(url, timeout=240)
    if status != 200:
        raise SourceError(f"ne_http_{status}")
    feats = [f for f in json.loads(body.decode("utf-8")).get("features") or [] if f.get("geometry")]
    for f in feats:
        p = f.setdefault("properties", {})
        p["name"] = p.get("name") or p.get("NAME") or p.get("name_en") or p.get("NAME_EN") or ""
        keep = {k: v for k, v in p.items() if k.lower() in ("name", "name_en", "name_bn", "featurecla", "scalerank", "admin", "iso_a2",
                                                            "adm0_a3", "type_en", "pop_max", "min_zoom")}
        f["properties"] = keep
    if area:
        feats = clip(feats, area)
    return feats, url


def today() -> str:
    return date.today().isoformat()
