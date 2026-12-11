"""The text side of the deep map: how a text moves through, dwells in and gathers its places.

All of it is computed from the researcher's annotations (mentions of located place entities); nothing is fetched.
"""
from __future__ import annotations

import json
import re

from database import db
from ui import bengali_text

LPF_CONTEXT = "https://raw.githubusercontent.com/LinkedPasts/linked-places/master/linkedplaces-context-v1.1.jsonld"
_CERTAINTY = {"Certain": "certain", "Authority": "certain", "Approximate": "less-certain", "Historical": "less-certain",
              "Uncertain": "uncertain"}


def _ph(ids) -> str:
    return ", ".join("?" for _ in ids) or "''"


def _range_sql(seq_range):
    if not seq_range:
        return "", []
    return " AND p.sequence BETWEEN ? AND ?", [int(seq_range[0]), int(seq_range[1])]


def passage_span(conn, doc_id: str) -> tuple[int, int]:
    row = conn.execute("SELECT COALESCE(MIN(sequence), 1), COALESCE(MAX(sequence), 1) FROM passages WHERE doc_id = ?", (doc_id,)).fetchone()
    return int(row[0]), int(row[1])


def place_mentions(conn, doc_ids: list[str], place_ids: list[str], seq_range=None) -> dict[str, int]:
    """Mentions per place in the given documents (and passage range, for one document)."""
    rng, args = _range_sql(seq_range)
    rows = conn.execute(f"""SELECT m.entity_id, COUNT(*) FROM mentions m JOIN passages p ON p.passage_id = m.passage_id
                            WHERE m.deleted_at IS NULL AND m.doc_id IN ({_ph(doc_ids)}) AND m.entity_id IN ({_ph(place_ids)}){rng}
                            GROUP BY m.entity_id""", list(doc_ids) + list(place_ids) + args).fetchall()
    return {r[0]: r[1] for r in rows}


def narrative_path(conn, doc_id: str, located: dict, seq_range=None) -> list[dict]:
    """Located places in reading order, with repeats of the same place in a row collapsed.
    located: entity_id -> (lon, lat). Each step: entity_id, sequence, lon, lat, order (0..1 through the path)."""
    rng, args = _range_sql(seq_range)
    ids = list(located)
    rows = conn.execute(f"""SELECT m.entity_id, p.sequence FROM mentions m JOIN passages p ON p.passage_id = m.passage_id
                            WHERE m.deleted_at IS NULL AND m.doc_id = ? AND m.entity_id IN ({_ph(ids)}){rng}
                            ORDER BY p.sequence, m.char_start""", [doc_id] + ids + args).fetchall()
    steps = []
    for r in rows:
        if steps and steps[-1]["entity_id"] == r["entity_id"]:
            continue
        lon, lat = located[r["entity_id"]]
        steps.append({"entity_id": r["entity_id"], "sequence": r["sequence"], "lon": lon, "lat": lat})
    n = max(len(steps) - 1, 1)
    for i, s in enumerate(steps):
        s["order"] = i / n
    return steps


def path_segments(steps: list[dict]) -> list[dict]:
    """Consecutive pairs of a narrative path; travelled more than once -> one segment with a count."""
    segs: dict[tuple, dict] = {}
    for a, b in zip(steps, steps[1:]):
        key = (a["entity_id"], b["entity_id"])
        if key in segs:
            segs[key]["times"] += 1
            continue
        segs[key] = {"source": [a["lon"], a["lat"]], "target": [b["lon"], b["lat"]], "from_id": a["entity_id"], "to_id": b["entity_id"],
                     "order": b["order"], "first_passage": b["sequence"], "times": 1}
    return list(segs.values())


def copresence(conn, doc_ids: list[str], place_ids: list[str], seq_range=None) -> list[dict]:
    """Pairs of places mentioned in the same passage; weight = number of shared passages."""
    rng, args = _range_sql(seq_range)
    sub = f"""SELECT DISTINCT m.entity_id, m.passage_id FROM mentions m JOIN passages p ON p.passage_id = m.passage_id
              WHERE m.deleted_at IS NULL AND m.doc_id IN ({_ph(doc_ids)}) AND m.entity_id IN ({_ph(place_ids)}){rng}"""
    params = list(doc_ids) + list(place_ids) + args
    rows = conn.execute(f"""SELECT a.entity_id AS a, b.entity_id AS b, COUNT(*) AS weight FROM ({sub}) a
                            JOIN ({sub}) b ON a.passage_id = b.passage_id AND a.entity_id < b.entity_id
                            GROUP BY a.entity_id, b.entity_id""", params + params).fetchall()
    return [dict(r) for r in rows]


def passages_for(conn, entity_id: str, doc_ids: list[str], *, limit: int = 8, offset: int = 0, seq_range=None) -> tuple[list[dict], int]:
    """Passages that mention an entity (one row per passage), with the mention highlighted."""
    rng, args = _range_sql(seq_range)
    base = f"""FROM mentions m JOIN passages p ON p.passage_id = m.passage_id JOIN documents d ON d.doc_id = m.doc_id AND d.deleted_at IS NULL
               WHERE m.entity_id = ? AND m.deleted_at IS NULL AND m.doc_id IN ({_ph(doc_ids)}){rng}"""
    params = [entity_id] + list(doc_ids) + args
    total = conn.execute(f"SELECT COUNT(DISTINCT m.passage_id) {base}", params).fetchone()[0]
    rows = conn.execute(f"""SELECT m.doc_id, d.title, m.passage_id, p.sequence, p.plain_text, MIN(m.char_start) AS s, m.char_end AS e {base}
                            GROUP BY m.passage_id ORDER BY m.doc_id, p.sequence LIMIT ? OFFSET ?""", params + [limit, offset]).fetchall()
    out = []
    for r in rows:
        out.append({"doc_id": r["doc_id"], "title": r["title"], "passage_id": r["passage_id"], "sequence": r["sequence"],
                    "snippet": bengali_text.snippet_html(r["plain_text"] or "", r["s"], r["e"], width=110)})
    return out, total


def reader_page(conn, doc_id: str, passage_id: str, page_size: int) -> int:
    """The Reader page (1-based) that shows a passage."""
    row = conn.execute("SELECT sequence FROM passages WHERE passage_id = ? AND doc_id = ?", (passage_id, doc_id)).fetchone()
    if row is None:
        return 1
    before = conn.execute("SELECT COUNT(*) FROM passages WHERE doc_id = ? AND sequence < ?", (doc_id, row[0])).fetchone()[0]
    return before // page_size + 1


# ------------------------------------------------------------------ Linked Places format (for WHG and Pelagios)

def _lang(name: str) -> str:
    if re.search(r"[ঀ-৿]", name):
        return "bn"
    if re.search(r"[A-Za-z]", name):
        return "en"
    return ""


def _names(row) -> list[dict]:
    seen, out = set(), []
    raw = [row["canonical_name"]] + re.split(r"[;,|\n]+", row["alt_names"] or "")
    if row["transliteration"]:
        raw.append(row["transliteration"])
    for n in raw:
        n = (n or "").strip()
        if n and n not in seen:
            seen.add(n)
            entry = {"toponym": n}
            lang = _lang(n)
            if n == (row["transliteration"] or "").strip() and lang == "en":
                lang = "bn-Latn"
            if lang:
                entry["lang"] = lang
            out.append(entry)
    return out


def _link(namespace: str, identifier: str, uri: str | None) -> str:
    prefixes = {"wikidata": "wd", "geonames": "gn", "tgn": "tgn", "viaf": "viaf", "whg": "whg"}
    if namespace in prefixes and identifier:
        return f"{prefixes[namespace]}:{identifier}"
    return uri or identifier


def linked_places(conn, entity_ids: list[str], *, base_uri: str = "urn:anvaya:place:", doc_titles: dict | None = None) -> dict:
    """Places as a Linked Places format (v1.2) FeatureCollection, valid GeoJSON-LD, for upload to World Historical Gazetteer."""
    feats = []
    for eid in entity_ids:
        r = conn.execute("""SELECT e.*, c.name AS category_name FROM entities e LEFT JOIN entity_categories c ON c.category_id = e.category_id
                            WHERE e.entity_id = ? AND e.deleted_at IS NULL""", (eid,)).fetchone()
        if r is None:
            continue
        geometry = None
        if r["geometry_json"]:
            try:
                geometry = json.loads(r["geometry_json"])
            except ValueError:
                geometry = None
        if geometry is None and r["latitude"] is not None:
            geometry = {"type": "Point", "coordinates": [r["longitude"], r["latitude"]]}
        if geometry is not None:
            geometry = dict(geometry)
            geometry["certainty"] = _CERTAINTY.get(r["location_status"] or "", "uncertain")
            if r["coordinate_source"]:
                geometry["citations"] = [{"label": r["coordinate_source"]}]
        links = []
        try:
            for i in conn.execute("""SELECT ea.namespace, ei.external_identifier, ei.external_uri FROM entity_identifiers ei
                                     JOIN external_authorities ea ON ea.authority_id = ei.authority_id
                                     WHERE ei.entity_id = ? AND ei.match_status = 'accepted'""", (eid,)):
                links.append({"type": "closeMatch", "identifier": _link(i["namespace"], i["external_identifier"], i["external_uri"])})
        except Exception:
            pass
        docs = [d[0] for d in conn.execute("SELECT DISTINCT doc_id FROM mentions WHERE entity_id = ? AND deleted_at IS NULL", (eid,))]
        citations = [{"label": (doc_titles or {}).get(d, d), "@id": f"{base_uri}document:{d}"} for d in docs]
        names = _names(r)
        for n in names:
            if n["toponym"] == r["canonical_name"] and citations:
                n["citations"] = citations
        feature = {"@id": f"{base_uri}{eid}", "type": "Feature",
                   "properties": {"title": r["canonical_name"], "ccodes": []},
                   "names": names,
                   "types": [{"identifier": f"{base_uri}category:{r['category_name']}", "label": r["category_name"] or ""}],
                   "geometry": geometry, "links": links}
        if r["description"]:
            feature["descriptions"] = [{"value": r["description"], "lang": _lang(r["description"]) or "en"}]
        feats.append(feature)
    return {"type": "FeatureCollection", "@context": LPF_CONTEXT, "features": feats}
