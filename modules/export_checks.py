"""Checks run before and after an export, so the researcher sees what an export file does and does not contain.

Every check returns a list of findings: (level, key, values) where level is "ok", "warn" or "info";
key is a locale key under "export.check." and values fill its placeholders.
"""
from __future__ import annotations

import json

from lxml import etree

TEI_NS = "http://www.tei-c.org/ns/1.0"
_XML_ID = "{http://www.w3.org/XML/1998/namespace}id"


def _ph(ids) -> str:
    return ", ".join("?" for _ in ids) or "''"


def offset_mismatches(conn, doc_ids=None) -> int:
    """Active mentions whose stored offsets no longer point at their surface form."""
    where = f"AND m.doc_id IN ({_ph(doc_ids)})" if doc_ids is not None else ""
    rows = conn.execute(f"""SELECT m.char_start, m.char_end, m.surface_form, p.plain_text FROM mentions m
                            JOIN passages p ON p.passage_id = m.passage_id
                            JOIN entities e ON e.entity_id = m.entity_id AND e.deleted_at IS NULL
                            WHERE m.deleted_at IS NULL AND m.char_start IS NOT NULL {where}""",
                        list(doc_ids or [])).fetchall()
    bad = 0
    for r in rows:
        text = r["plain_text"] or ""
        if r["char_end"] > len(text) or text[r["char_start"]:r["char_end"]] != r["surface_form"]:
            bad += 1
    return bad


def dataset(conn) -> list[tuple]:
    out = []
    counts = {k: conn.execute(q).fetchone()[0] for k, q in {
        "documents": "SELECT COUNT(*) FROM documents WHERE deleted_at IS NULL",
        "entities": "SELECT COUNT(*) FROM entities WHERE deleted_at IS NULL",
        "mentions": "SELECT COUNT(*) FROM mentions m JOIN entities e ON e.entity_id = m.entity_id AND e.deleted_at IS NULL "
                    "JOIN documents d ON d.doc_id = m.doc_id AND d.deleted_at IS NULL WHERE m.deleted_at IS NULL",
        "relationships": "SELECT COUNT(*) FROM relationships WHERE deleted_at IS NULL",
    }.items()}
    out.append(("info", "dataset.counts", counts))
    unused = conn.execute("SELECT COUNT(*) FROM entities e WHERE e.deleted_at IS NULL AND NOT EXISTS "
                          "(SELECT 1 FROM mentions m WHERE m.entity_id = e.entity_id AND m.deleted_at IS NULL)").fetchone()[0]
    if unused:
        out.append(("info", "dataset.unmentioned", {"count": unused}))
    bad = offset_mismatches(conn)
    out.append(("warn", "offsets.bad", {"count": bad}) if bad else ("ok", "offsets.ok", {}))
    out.append(("info", "dataset.trash", {}))
    return out


def tei_before(conn, doc_id: str) -> list[tuple]:
    out = []
    n = conn.execute("SELECT COUNT(*) FROM mentions m JOIN entities e ON e.entity_id = m.entity_id AND e.deleted_at IS NULL "
                     "WHERE m.doc_id = ? AND m.deleted_at IS NULL", (doc_id,)).fetchone()[0]
    if not n:
        out.append(("warn", "tei.no_mentions", {}))
    bad = offset_mismatches(conn, [doc_id])
    if bad:
        out.append(("warn", "offsets.bad", {"count": bad}))
    return out


def tei_after(xml_text: str, conn, doc_id: str) -> list[tuple]:
    """Well-formedness and what was encoded. This is not validation against the TEI P5 schema."""
    try:
        root = etree.fromstring(xml_text.encode("utf-8"))
    except etree.XMLSyntaxError as exc:
        return [("warn", "tei.not_well_formed", {"error": str(exc)[:200]})]
    out = [("ok", "tei.well_formed", {})]
    if root.tag != f"{{{TEI_NS}}}TEI":
        out.append(("warn", "tei.root", {}))
    rs = root.findall(f".//{{{TEI_NS}}}rs")
    ids = {el.get(_XML_ID) for el in root.iter() if el.get(_XML_ID)}
    dangling = sum(1 for el in rs if (el.get("ref") or "").lstrip("#") not in ids)
    expected = conn.execute("SELECT COUNT(*) FROM mentions m JOIN entities e ON e.entity_id = m.entity_id AND e.deleted_at IS NULL "
                            "WHERE m.doc_id = ? AND m.deleted_at IS NULL AND m.char_start IS NOT NULL", (doc_id,)).fetchone()[0]
    out.append(("info", "tei.encoded", {"encoded": len(rs), "total": expected}))
    if len(rs) < expected:
        out.append(("warn", "tei.skipped", {"count": expected - len(rs)}))
    if dangling:
        out.append(("warn", "tei.dangling", {"count": dangling}))
    out.append(("info", "tei.not_schema", {}))
    return out


def skipped_mentions(conn, doc_id: str) -> list[dict]:
    """Mentions the TEI export cannot place, by the same rule it uses: a mention that overlaps an earlier
    one in its passage (TEI <rs> elements cannot overlap) or no longer matches its words."""
    rows = conn.execute("""SELECT m.mention_id, m.passage_id, m.char_start, m.char_end, m.surface_form, e.canonical_name,
                                  p.plain_text, p.sequence FROM mentions m
                           JOIN entities e ON e.entity_id = m.entity_id AND e.deleted_at IS NULL
                           JOIN passages p ON p.passage_id = m.passage_id
                           WHERE m.doc_id = ? AND m.deleted_at IS NULL AND m.char_start IS NOT NULL""", (doc_id,)).fetchall()
    by_passage: dict[str, list] = {}
    for r in rows:
        by_passage.setdefault(r["passage_id"], []).append(r)
    out = []
    for items in by_passage.values():
        cursor, kept = 0, None
        for r in sorted(items, key=lambda x: (x["char_start"], -x["char_end"])):
            text = r["plain_text"] or ""
            if r["char_end"] > len(text) or text[r["char_start"]:r["char_end"]] != r["surface_form"]:
                out.append({**_brief(r), "reason": "mismatch", "other": ""})
            elif r["char_start"] < cursor:
                out.append({**_brief(r), "reason": "overlap", "other": kept["canonical_name"] if kept else ""})
            else:
                cursor, kept = r["char_end"], r
    return sorted(out, key=lambda r: (r["sequence"], r["char_start"]))


def _brief(r) -> dict:
    text = r["plain_text"] or ""
    a, b = max(0, r["char_start"] - 25), min(len(text), r["char_end"] + 25)
    return {"mention_id": r["mention_id"], "sequence": r["sequence"], "char_start": r["char_start"], "words": r["surface_form"],
            "entity": r["canonical_name"], "context": ("…" if a else "") + text[a:b] + ("…" if b < len(text) else "")}


def network(nodes: dict, edges: list, mode: str) -> list[tuple]:
    out = [("info", "network.counts", {"nodes": len(nodes), "edges": len(edges)})]
    if mode == "relationships" and not edges:
        out.append(("warn", "network.no_relationships", {}))
    isolated = len(set(nodes) - {e[k] for e in edges for k in ("source", "target")})
    if isolated:
        out.append(("info", "network.isolated", {"count": isolated}))
    return out


def geojson(conn, text: str) -> list[tuple]:
    out = []
    try:
        data = json.loads(text)
    except ValueError as exc:
        return [("warn", "geo.invalid", {"error": str(exc)[:200]})]
    feats = data.get("features") or []
    bad = 0
    for f in feats:
        g = f.get("geometry") or {}
        if g.get("type") == "Point":
            lon, lat = (g.get("coordinates") or [None, None])[:2]
            if lon is None or not (-180 <= lon <= 180 and -90 <= lat <= 90):
                bad += 1
    kinds = {}
    for f in feats:
        kinds[(f.get("geometry") or {}).get("type", "?")] = kinds.get((f.get("geometry") or {}).get("type", "?"), 0) + 1
    out.append(("ok" if feats else "warn", "geo.counts" if feats else "geo.empty",
                {"count": len(feats), "kinds": ", ".join(f"{k} {v}" for k, v in sorted(kinds.items()))}))
    if bad:
        out.append(("warn", "geo.bad_coords", {"count": bad}))
    from modules import spatial
    unlocated = sum(1 for r in conn.execute("""SELECT c.name FROM entities e JOIN entity_categories c ON c.category_id = e.category_id
                                               WHERE e.deleted_at IS NULL AND e.latitude IS NULL
                                               AND (e.geometry_json IS NULL OR e.geometry_json = '')""")
                    if spatial.is_place(r[0]))
    if unlocated:
        out.append(("warn", "geo.unlocated", {"count": unlocated}))
    out.append(("info", "geo.crs", {}))
    return out
