"""Map layers: vector data the researcher imports or fetches, and deep-map notes.

A layer records where its data came from (source, query, release), when it was taken, its licence and the
attribution it requires, and, for historical data, the period it describes. Features keep their own geometry
and properties; a feature can be linked to an entity only by the researcher. Every change is audited; layers go
to Trash before they can be deleted for good.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from database import db
from modules import spatial

KINDS = ("vector", "notes", "image")
DEFAULT_STYLE = {"colour": "#5B5F8C", "opacity": 0.55, "visible": True, "width": 2, "labels": False}
MAX_FEATURES = 20000
NOTE_LAYER_NAME = "Field notes"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _style(row) -> dict:
    try:
        style = json.loads(row["style_json"] or "{}")
    except (TypeError, ValueError):
        style = {}
    return {**DEFAULT_STYLE, **(style if isinstance(style, dict) else {})}


def _row(r) -> dict:
    d = dict(r)
    d["style"] = _style(r)
    return d


def create_layer(conn, name: str, *, kind: str = "vector", source: str = "file", source_detail: str = "", licence: str = "",
                 attribution: str = "", description: str = "", period_start: str = "", period_end: str = "",
                 style: dict | None = None) -> int:
    if kind not in KINDS:
        raise ValueError(kind)
    name = (name or "").strip()
    if not name:
        raise ValueError("A layer needs a name.")
    order = conn.execute("SELECT COALESCE(MAX(sort_order), 0) + 1 FROM map_layers").fetchone()[0]
    cur = conn.execute("""INSERT INTO map_layers (name, kind, source, source_detail, licence, attribution, description, period_start,
                          period_end, style_json, sort_order, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                       (name, kind, source, source_detail or None, licence or None, attribution or None, description or None,
                        period_start or None, period_end or None, json.dumps({**DEFAULT_STYLE, **(style or {})}), order, _now()))
    layer_id = cur.lastrowid
    db.log_audit(conn, "map_layers", str(layer_id), "created", new_value=json.dumps({"name": name, "source": source}, ensure_ascii=False))
    return layer_id


def list_layers(conn, *, include_deleted: bool = False, only_deleted: bool = False) -> list[dict]:
    where = "deleted_at IS NOT NULL" if only_deleted else ("1=1" if include_deleted else "deleted_at IS NULL")
    rows = conn.execute(f"""SELECT l.*, (SELECT COUNT(*) FROM layer_features f WHERE f.layer_id = l.layer_id) AS features,
                                   (SELECT COUNT(*) FROM layer_features f WHERE f.layer_id = l.layer_id AND f.entity_id IS NOT NULL) AS linked
                            FROM map_layers l WHERE {where} ORDER BY sort_order, layer_id""").fetchall()
    return [_row(r) for r in rows]


def get_layer(conn, layer_id: int) -> dict | None:
    r = conn.execute("SELECT * FROM map_layers WHERE layer_id = ?", (layer_id,)).fetchone()
    return _row(r) if r else None


def update_layer(conn, layer_id: int, **fields) -> None:
    allowed = {"name", "source_detail", "licence", "attribution", "description", "period_start", "period_end"}
    sets, values = [], []
    for k, v in fields.items():
        if k == "style":
            current = get_layer(conn, layer_id)["style"]
            sets.append("style_json = ?")
            values.append(json.dumps({**current, **v}))
        elif k in allowed:
            if k == "name" and not (v or "").strip():
                raise ValueError("A layer needs a name.")
            sets.append(f"{k} = ?")
            values.append(v.strip() if isinstance(v, str) else v)
    if not sets:
        return
    old = dict(conn.execute("SELECT name, style_json, licence, attribution FROM map_layers WHERE layer_id = ?", (layer_id,)).fetchone())
    conn.execute(f"UPDATE map_layers SET {', '.join(sets)}, updated_at = ? WHERE layer_id = ?", values + [_now(), layer_id])
    db.log_audit(conn, "map_layers", str(layer_id), "updated", old_value=json.dumps(old, ensure_ascii=False),
                 new_value=json.dumps({k: (v if k != "style" else v) for k, v in fields.items()}, ensure_ascii=False))


def move_layer(conn, layer_id: int, step: int) -> None:
    """Move a layer up (-1) or down (+1) in drawing order."""
    ids = [r["layer_id"] for r in list_layers(conn)]
    if layer_id not in ids:
        return
    i = ids.index(layer_id)
    j = max(0, min(len(ids) - 1, i + step))
    ids.insert(j, ids.pop(i))
    for n, lid in enumerate(ids, 1):
        conn.execute("UPDATE map_layers SET sort_order = ? WHERE layer_id = ?", (n, lid))


def trash_layer(conn, layer_id: int) -> None:
    conn.execute("UPDATE map_layers SET deleted_at = ? WHERE layer_id = ? AND deleted_at IS NULL", (_now(), layer_id))
    db.log_audit(conn, "map_layers", str(layer_id), "soft_deleted")


def restore_layer(conn, layer_id: int) -> None:
    conn.execute("UPDATE map_layers SET deleted_at = NULL WHERE layer_id = ?", (layer_id,))
    db.log_audit(conn, "map_layers", str(layer_id), "restored")


def delete_layer_permanently(conn, layer_id: int) -> int:
    """Only for a layer already in Trash. Returns the number of features removed."""
    row = conn.execute("SELECT name, kind, deleted_at FROM map_layers WHERE layer_id = ?", (layer_id,)).fetchone()
    if row is None or row["deleted_at"] is None:
        raise ValueError("Only a layer in Trash can be deleted permanently.")
    if row["kind"] == "image":                   # a raster's original file and its display images go with it
        from modules import rasters
        rasters.delete_files(conn, layer_id)
    n = conn.execute("SELECT COUNT(*) FROM layer_features WHERE layer_id = ?", (layer_id,)).fetchone()[0]
    conn.execute("DELETE FROM layer_features WHERE layer_id = ?", (layer_id,))
    conn.execute("DELETE FROM map_layers WHERE layer_id = ?", (layer_id,))
    db.log_audit(conn, "map_layers", str(layer_id), "permanently_deleted", old_value=json.dumps({"name": row["name"], "features": n},
                                                                                                ensure_ascii=False))
    return n


# ------------------------------------------------------------------ features

def _feature_name(props: dict) -> str:
    for key in ("name", "Name", "NAME", "title", "Title", "label", "shapeName", "name_en", "toponym"):
        if props.get(key):
            return str(props[key])
    return ""


def _period(props: dict, *keys) -> str | None:
    for k in keys:
        if props.get(k) not in (None, ""):
            return str(props[k])
    return None


def add_features(conn, layer_id: int, features: list[dict]) -> int:
    """GeoJSON features into a layer. Geometry is checked (WGS 84 ranges) and long shapes are thinned."""
    if get_layer(conn, layer_id) is None:
        raise ValueError("No such layer.")
    existing = conn.execute("SELECT COUNT(*) FROM layer_features WHERE layer_id = ?", (layer_id,)).fetchone()[0]
    if existing + len(features) > MAX_FEATURES:
        raise ValueError(f"A layer can hold at most {MAX_FEATURES} features.")
    added, now = 0, _now()
    for f in features:
        geom = f.get("geometry")
        check_geometry(geom)
        geom = spatial.simplify(geom)
        props = f.get("properties") or {}
        conn.execute("""INSERT INTO layer_features (layer_id, name, geometry_json, properties_json, valid_from, valid_to, certainty, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                     (layer_id, _feature_name(props) or None, json.dumps(geom), json.dumps(props, ensure_ascii=False, default=str),
                      _period(props, "valid_from", "start", "from", "begin", "year"), _period(props, "valid_to", "end", "to", "until"),
                      _period(props, "certainty"), now))
        added += 1
    db.log_audit(conn, "map_layers", str(layer_id), "features_added", new_value=str(added))
    return added


def _positions(coords):
    if coords and isinstance(coords[0], (int, float)):
        yield coords
    else:
        for c in coords or []:
            yield from _positions(c)


def check_geometry(geom) -> None:
    """Raise ValueError unless geom is GeoJSON with longitude/latitude in range (WGS 84)."""
    if not isinstance(geom, dict) or geom.get("type") not in ("Point", "MultiPoint", "LineString", "MultiLineString", "Polygon",
                                                              "MultiPolygon", "GeometryCollection"):
        raise ValueError("Each feature needs a GeoJSON geometry.")
    if geom["type"] == "GeometryCollection":
        for g in geom.get("geometries") or []:
            check_geometry(g)
        return
    pts = list(_positions(geom.get("coordinates")))
    if not pts:
        raise ValueError("A geometry has no coordinates.")
    for p in pts:
        if len(p) < 2 or not all(isinstance(v, (int, float)) for v in p[:2]):
            raise ValueError("Coordinates must be numbers.")
        lon, lat = p[0], p[1]
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise ValueError("Coordinates are outside longitude/latitude ranges. The file is probably in a projected system "
                             "(metres); save it as WGS 84 (EPSG:4326) first, for example in QGIS.")


def features(conn, layer_id: int) -> list[dict]:
    rows = conn.execute("""SELECT f.*, e.canonical_name AS entity_name FROM layer_features f
                           LEFT JOIN entities e ON e.entity_id = f.entity_id AND e.deleted_at IS NULL
                           WHERE f.layer_id = ? ORDER BY f.feature_id""", (layer_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["geometry"] = json.loads(d.pop("geometry_json"))
        try:
            d["properties"] = json.loads(d.pop("properties_json") or "{}")
        except ValueError:
            d["properties"] = {}
        out.append(d)
    return out


def feature_collection(conn, layer_id: int) -> dict:
    feats = []
    for f in features(conn, layer_id):
        props = {**f["properties"], "feature_id": f["feature_id"], "layer_id": layer_id, "name": f["name"] or "",
                 "entity_id": f["entity_id"] or "", "entity_name": f["entity_name"] or ""}
        feats.append({"type": "Feature", "geometry": f["geometry"], "properties": props})
    return {"type": "FeatureCollection", "features": feats}


def link_feature(conn, feature_id: int, entity_id: str | None) -> None:
    """Researcher-confirmed link between a layer feature and an entity (None removes the link)."""
    old = conn.execute("SELECT entity_id FROM layer_features WHERE feature_id = ?", (feature_id,)).fetchone()
    if old is None:
        raise ValueError("No such feature.")
    conn.execute("UPDATE layer_features SET entity_id = ? WHERE feature_id = ?", (entity_id, feature_id))
    db.log_audit(conn, "layer_features", str(feature_id), "linked" if entity_id else "unlinked", old_value=old[0], new_value=entity_id)


def entity_features(conn, entity_id: str) -> list[dict]:
    rows = conn.execute("""SELECT f.feature_id, f.name, f.properties_json, f.valid_from, f.valid_to, l.layer_id, l.name AS layer_name,
                                  l.kind, l.source, l.attribution, l.period_start, l.period_end
                           FROM layer_features f JOIN map_layers l ON l.layer_id = f.layer_id AND l.deleted_at IS NULL
                           WHERE f.entity_id = ? ORDER BY l.sort_order, f.feature_id""", (entity_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["properties"] = json.loads(d.pop("properties_json") or "{}")
        except ValueError:
            d["properties"] = {}
        out.append(d)
    return out


def delete_feature(conn, feature_id: int) -> None:
    row = conn.execute("SELECT layer_id, name, geometry_json, properties_json FROM layer_features WHERE feature_id = ?",
                       (feature_id,)).fetchone()
    if row is None:
        return
    conn.execute("DELETE FROM layer_features WHERE feature_id = ?", (feature_id,))
    db.log_audit(conn, "layer_features", str(feature_id), "deleted", old_value=json.dumps(dict(row), ensure_ascii=False))


# ------------------------------------------------------------------ deep-map notes

def notes_layer(conn) -> int:
    """The researcher's notes layer, created on first use."""
    row = conn.execute("SELECT layer_id FROM map_layers WHERE kind = 'notes' AND deleted_at IS NULL ORDER BY layer_id LIMIT 1").fetchone()
    if row:
        return row[0]
    return create_layer(conn, NOTE_LAYER_NAME, kind="notes", source="researcher", attribution="",
                        style={"colour": "#B0702A", "opacity": 0.95})


def add_note(conn, *, title: str, body: str = "", entity_id: str | None = None, lat: float | None = None, lon: float | None = None,
             citation: str = "", image: str = "", period: str = "", kind: str = "note") -> int:
    """A note pinned to an entity's location or to coordinates. kind: note, oral history, archival, image, field visit."""
    if not (title or "").strip():
        raise ValueError("A note needs a title.")
    if lat is None or lon is None:
        if not entity_id:
            raise ValueError("Pin the note to a place or give coordinates.")
        row = conn.execute("SELECT latitude, longitude FROM entities WHERE entity_id = ?", (entity_id,)).fetchone()
        if row is None or row["latitude"] is None:
            raise ValueError("That place has no location yet; give coordinates instead.")
        lat, lon = row["latitude"], row["longitude"]
    layer_id = notes_layer(conn)
    props = {"name": title.strip(), "body": body.strip(), "citation": citation.strip(), "image": image, "note_kind": kind, "period": period}
    add_features(conn, layer_id, [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [float(lon), float(lat)]},
                                   "properties": props}])
    fid = conn.execute("SELECT MAX(feature_id) FROM layer_features WHERE layer_id = ?", (layer_id,)).fetchone()[0]
    if entity_id:
        link_feature(conn, fid, entity_id)
    return fid


def attributions(layers: list[dict]) -> list[str]:
    """Attribution lines for the layers shown, without repeats."""
    seen = []
    for l in layers:
        a = (l.get("attribution") or "").strip()
        if a and a not in seen:
            seen.append(a)
    return seen


# ------------------------------------------------------------------ values, surfaces and locations from layers

RAMP = ("#F2E8C9", "#D9B76A", "#A8743A", "#6B4423", "#3B2A1A")      # light to dark, readable on both themes


def _hex(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def numeric_fields(feats: list[dict]) -> list[str]:
    """Properties with numbers in at least one feature, plus 'z' when features carry heights."""
    out = []
    keys = dict.fromkeys(k for f in feats for k in (f.get("properties") or {}))
    for k in keys:
        vals = [(f.get("properties") or {}).get(k) for f in feats]
        if any(_num(v) is not None for v in vals) and k not in ("feature_id", "layer_id"):
            out.append(k)
    if any(len(p) >= 3 for f in feats for p in _positions(f["geometry"].get("coordinates"))):
        out.insert(0, "z")
    return out


def _num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def feature_value(f: dict, field: str):
    if field == "z":
        zs = [p[2] for p in _positions(f["geometry"].get("coordinates")) if len(p) >= 3]
        return sum(zs) / len(zs) if zs else None
    return _num((f.get("properties") or {}).get(field))


def colour_by(fc: dict, field: str, alpha: int = 200) -> tuple[float, float] | None:
    """Give each feature "_fill"/"_line" colours from a light-to-dark ramp of `field`; returns (min, max) or None."""
    vals = [feature_value(f, field) for f in fc["features"]]
    nums = [v for v in vals if v is not None]
    if not nums:
        return None
    lo, hi = min(nums), max(nums)
    for f, v in zip(fc["features"], vals):
        if v is None:
            rgb = (160, 160, 160)
        else:
            t = 0.0 if hi == lo else (v - lo) / (hi - lo)
            k = min(int(t * (len(RAMP) - 1)), len(RAMP) - 2)
            a, b = _hex(RAMP[k]), _hex(RAMP[k + 1])
            u = t * (len(RAMP) - 1) - k
            rgb = tuple(round(a[i] + (b[i] - a[i]) * u) for i in range(3))
        f["properties"]["_fill"] = [*rgb, alpha]
        f["properties"]["_line"] = [*rgb, 255]
    return lo, hi


MAX_TIN_POINTS = 20000


def tin_from_points(conn, layer_id: int, field: str = "z", name: str | None = None) -> int:
    """A Triangulated Irregular Network (Delaunay, on longitude/latitude) from a layer's points, each triangle
    carrying its corners' values as Z and their mean as `value`. Returns the new layer's id."""
    from matplotlib.tri import Triangulation
    src = get_layer(conn, layer_id)
    pts = []
    for f in features(conn, layer_id):
        g = f["geometry"]
        for p in ([g["coordinates"]] if g["type"] == "Point" else g["coordinates"] if g["type"] == "MultiPoint" else []):
            v = (p[2] if len(p) >= 3 else None) if field == "z" else _num(f["properties"].get(field))
            if v is not None:
                pts.append((p[0], p[1], v))
    pts = list({(x, y): (x, y, v) for x, y, v in pts}.values())          # one value per position
    if len(pts) < 3:
        raise ValueError("A surface needs at least three points with a value.")
    if len(pts) > MAX_TIN_POINTS:
        raise ValueError(f"At most {MAX_TIN_POINTS} points can be triangulated here.")
    try:
        tri = Triangulation([p[0] for p in pts], [p[1] for p in pts])
    except (ValueError, RuntimeError) as exc:
        raise ValueError("These points cannot be triangulated (are they all on one line?).") from exc
    faces = []
    for a, b, c in tri.triangles:
        ring = [list(pts[i]) for i in (a, b, c, a)]
        faces.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]},
                      "properties": {"value": round((pts[a][2] + pts[b][2] + pts[c][2]) / 3, 4), "surface": "TIN"}})
    new = create_layer(conn, name or f"{src['name']} — TIN ({field})", source="derived",
                       source_detail=f"Delaunay triangulation of layer {layer_id} ({src['name']}), value: {field}",
                       licence=src.get("licence") or "", attribution=src.get("attribution") or "",
                       period_start=src.get("period_start") or "", period_end=src.get("period_end") or "",
                       style={"colour": "#8A6B12", "opacity": 0.8, "colour_by": "value"})
    add_features(conn, new, faces)
    return new


def offer_as_locations(conn, layer_id: int) -> int:
    """Features linked to a place become candidate locations for it (Spatial Analysis → Review locations)."""
    from modules import locations
    layer = get_layer(conn, layer_id)
    n = 0
    for f in features(conn, layer_id):
        if not f["entity_id"]:
            continue
        g = {k: v for k, v in f["geometry"].items() if k in ("type", "coordinates")}
        try:
            locations.check(g)
        except ValueError:
            continue
        period = " – ".join(x for x in (f["valid_from"] or layer.get("period_start"), f["valid_to"] or layer.get("period_end")) if x)
        if locations.add_candidate(conn, f["entity_id"], source="layer", source_id=f"{layer_id}/{f['feature_id']}",
                                   label=f["name"] or layer["name"], place_type=layer["name"], description=" · ".join(
                                       x for x in (period, layer.get("source_detail"), layer.get("licence")) if x), geometry=g):
            n += 1
    return n
