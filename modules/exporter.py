"""Exports: JSON, TEI P5, Gephi, GeoJSON."""
from __future__ import annotations
import io
import json
from datetime import datetime, timezone
import pandas as pd
import networkx as nx
from lxml import etree


def _has_table(conn, table: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone() is not None


def _identifiers_grouped(conn) -> dict[str, list[dict]]:
    """entity_id -> list of accepted/recorded identifier dicts."""
    if not (_has_table(conn, "entity_identifiers") and _has_table(conn, "external_authorities")):
        return {}
    rows = conn.execute(
        """
        SELECT ei.entity_id, ea.provider_name, ea.namespace,
               ei.external_identifier, ei.external_uri, ei.external_label,
               ei.match_status, ei.researcher_note, ei.accepted_at
        FROM entity_identifiers ei
        JOIN external_authorities ea ON ea.authority_id = ei.authority_id
        ORDER BY ei.entity_id, ea.provider_name
        """
    ).fetchall()
    grouped: dict[str, list[dict]] = {}
    for r in rows:
        grouped.setdefault(r["entity_id"], []).append(dict(r))
    return grouped


def generate_json_export(conn) -> str:
    tables = {
        "documents": "SELECT * FROM documents WHERE deleted_at IS NULL",
        "passages": "SELECT * FROM passages WHERE doc_id IN (SELECT doc_id FROM documents WHERE deleted_at IS NULL)",
        "taxonomy_profiles": "SELECT * FROM taxonomy_profiles WHERE deleted_at IS NULL",
        "entity_categories": "SELECT * FROM entity_categories",
        "relationship_types": "SELECT * FROM relationship_types",
        "entities": "SELECT * FROM entities WHERE deleted_at IS NULL",
        "mentions": "SELECT * FROM mentions WHERE deleted_at IS NULL AND entity_id IN (SELECT entity_id FROM entities WHERE deleted_at IS NULL) AND doc_id IN (SELECT doc_id FROM documents WHERE deleted_at IS NULL)",
        "relationships": "SELECT * FROM relationships WHERE deleted_at IS NULL AND source_entity_id IN (SELECT entity_id FROM entities WHERE deleted_at IS NULL) AND target_entity_id IN (SELECT entity_id FROM entities WHERE deleted_at IS NULL)",
        "evidence_bundles": "SELECT * FROM evidence_bundles WHERE deleted_at IS NULL AND relationship_id IN (SELECT relationship_id FROM relationships WHERE deleted_at IS NULL AND source_entity_id IN (SELECT entity_id FROM entities WHERE deleted_at IS NULL) AND target_entity_id IN (SELECT entity_id FROM entities WHERE deleted_at IS NULL))",
    }
    data: dict = {
        # Mention offsets index passages.plain_text; passage offsets index
        # documents.source_text. Both count Unicode code points.
        "export_meta": {
            "format": "textencode-json",
            "schema_version": conn.execute("PRAGMA user_version").fetchone()[0],
            "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "offset_unit": "unicode_code_point",
            "mention_offset_space": "passages.plain_text",
            "passage_offset_space": "documents.source_text",
        }
    }
    live = "SELECT unit_id FROM analysis_units WHERE deleted_at IS NULL AND doc_id IN (SELECT doc_id FROM documents WHERE deleted_at IS NULL)"
    if _has_table(conn, "analysis_units"):
        tables |= {
            "analysis_methods": "SELECT * FROM analysis_methods",
            "analysis_units": f"SELECT * FROM analysis_units WHERE unit_id IN ({live})",
            "analysis_features": f"SELECT * FROM analysis_features WHERE deleted_at IS NULL AND unit_id IN ({live})",
            "analysis_links": f"SELECT * FROM analysis_links WHERE deleted_at IS NULL AND source_unit_id IN ({live}) AND target_unit_id IN ({live})",
            "analysis_patterns": "SELECT * FROM analysis_patterns WHERE deleted_at IS NULL",
            "analysis_samples": "SELECT * FROM analysis_samples WHERE deleted_at IS NULL",
            "claims": "SELECT * FROM claims WHERE deleted_at IS NULL",
            "claim_evidence": "SELECT * FROM claim_evidence WHERE deleted_at IS NULL AND claim_id IN (SELECT claim_id FROM claims WHERE deleted_at IS NULL)",
            "claim_links": "SELECT * FROM claim_links WHERE source_claim_id IN (SELECT claim_id FROM claims WHERE deleted_at IS NULL) AND target_claim_id IN (SELECT claim_id FROM claims WHERE deleted_at IS NULL)",
        }
    for name, query in tables.items():
        data[name] = [dict(row) for row in conn.execute(query).fetchall()]

    grouped = _identifiers_grouped(conn)
    if _has_table(conn, "external_authorities"):
        data["external_authorities"] = [
            dict(r) for r in conn.execute(
                "SELECT * FROM external_authorities ORDER BY authority_id"
            ).fetchall()
        ]
    data["entity_identifiers"] = [
        ident for ids in grouped.values() for ident in ids
    ]
    # Attach per-entity identifiers (test contract).
    for ent in data["entities"]:
        ent["external_identifiers"] = grouped.get(ent["entity_id"], [])
        place_rec = _place_record(conn, ent["entity_id"])
        if place_rec:
            ent["place_data"] = place_rec

    return json.dumps(data, ensure_ascii=False, indent=2)


def generate_gephi_data(conn, doc_id: str | None = None):
    """GEXF graph plus node and edge CSVs. Only active entities and relationships.

    With *doc_id*, edges are the relationships scoped to that document and nodes
    are the entities mentioned in it or joined by one of those edges.
    """
    active = "e.deleted_at IS NULL"
    if doc_id:
        edges = conn.execute(
            "SELECT r.relationship_id AS id, r.source_entity_id AS source, r.target_entity_id AS target, "
            "rt.name AS type, rt.directed FROM relationships r "
            "JOIN relationship_types rt ON r.type_id = rt.type_id "
            "JOIN entities s ON s.entity_id = r.source_entity_id AND s.deleted_at IS NULL "
            "JOIN entities t ON t.entity_id = r.target_entity_id AND t.deleted_at IS NULL "
            "WHERE r.deleted_at IS NULL AND r.doc_id = ? ORDER BY r.relationship_id", (doc_id,)).fetchall()
        nodes = conn.execute(
            "SELECT e.entity_id AS id, e.canonical_name AS label, c.name AS category, "
            "COUNT(m.mention_id) AS mention_count FROM entities e "
            "JOIN entity_categories c ON e.category_id = c.category_id "
            "LEFT JOIN mentions m ON e.entity_id = m.entity_id AND m.doc_id = ? AND m.deleted_at IS NULL "
            f"WHERE {active} AND (e.entity_id IN (SELECT entity_id FROM mentions WHERE doc_id = ? AND deleted_at IS NULL) "
            "OR e.entity_id IN (SELECT source_entity_id FROM relationships WHERE doc_id = ? AND deleted_at IS NULL) "
            "OR e.entity_id IN (SELECT target_entity_id FROM relationships WHERE doc_id = ? AND deleted_at IS NULL)) "
            "GROUP BY e.entity_id ORDER BY e.entity_id", (doc_id, doc_id, doc_id, doc_id)).fetchall()
    else:
        nodes = conn.execute(
            "SELECT e.entity_id AS id, e.canonical_name AS label, c.name AS category, "
            "COUNT(m.mention_id) AS mention_count FROM entities e "
            "JOIN entity_categories c ON e.category_id = c.category_id "
            "LEFT JOIN mentions m ON e.entity_id = m.entity_id AND m.deleted_at IS NULL "
            f"WHERE {active} GROUP BY e.entity_id ORDER BY e.entity_id").fetchall()
        edges = conn.execute(
            "SELECT r.relationship_id AS id, r.source_entity_id AS source, r.target_entity_id AS target, "
            "rt.name AS type, rt.directed FROM relationships r "
            "JOIN relationship_types rt ON r.type_id = rt.type_id "
            "JOIN entities s ON s.entity_id = r.source_entity_id AND s.deleted_at IS NULL "
            "JOIN entities t ON t.entity_id = r.target_entity_id AND t.deleted_at IS NULL "
            "WHERE r.deleted_at IS NULL ORDER BY r.relationship_id").fetchall()
    G = nx.MultiDiGraph()
    for row in nodes:
        G.add_node(row["id"], label=row["label"], category=row["category"],
                   mention_count=row["mention_count"])
    for row in edges:
        # "type" is what GEXF calls an edge's direction; the graph's default is directed
        G.add_edge(row["source"], row["target"], key=row["id"], label=row["type"],
                   directed=bool(row["directed"]), type="directed" if row["directed"] else "undirected")
    buf = io.BytesIO()
    nx.write_gexf(G, buf)
    return (buf.getvalue(),
            pd.DataFrame([dict(r) for r in nodes]).to_csv(index=False).encode("utf-8-sig"),
            pd.DataFrame([{"Id": r["id"], "Source": r["source"], "Target": r["target"], "Label": r["type"],
                           "Type": "Directed" if r["directed"] else "Undirected"} for r in edges],
                         columns=["Id", "Source", "Target", "Label", "Type"]).to_csv(index=False).encode("utf-8-sig"))


def generate_qgis_geojson(conn) -> str:
    has_ext = _has_table(conn, "entity_identifiers")
    has_geom = conn.execute(
        "SELECT 1 FROM pragma_table_info('entities') WHERE name='geometry_json'"
    ).fetchone() is not None

    cols = ("e.entity_id, e.canonical_name, e.latitude, e.longitude, e.geometry_type, e.coordinate_source, "
            "(SELECT c.name FROM entity_categories c WHERE c.category_id = e.category_id) AS category_name")
    if has_geom:
        cols += ", e.geometry_json"
    join = " LEFT JOIN entity_identifiers ei ON e.entity_id = ei.entity_id" if has_ext else ""
    grp = " GROUP BY e.entity_id" if has_ext else ""
    ext_sel = ", GROUP_CONCAT(DISTINCT ei.external_uri) AS external_uris" if has_ext else ""
    sql = (
        f"SELECT {cols}{ext_sel} FROM entities e{join} "
        "WHERE e.deleted_at IS NULL AND (e.latitude IS NOT NULL "
        "OR (e.geometry_json IS NOT NULL AND e.geometry_json <> ''))" + grp
    )
    features = []
    for r in conn.execute(sql).fetchall():
        d = dict(r)
        geometry, provenance = None, (d.get("coordinate_source") or "researcher")
        if has_geom and d.get("geometry_json"):
            try:
                geometry = json.loads(d["geometry_json"])
                provenance = f"{provenance} ({d.get('geometry_type') or geometry.get('type')})"
            except Exception:
                geometry = None
        if geometry is None and d["latitude"] is not None and d["longitude"] is not None:
            geometry = {"type": "Point", "coordinates": [d["longitude"], d["latitude"]]}
        if geometry is None:
            continue
        features.append({
            "type": "Feature",
            "geometry": geometry,
            "properties": {
                "entity_id": d["entity_id"],
                "name": d["canonical_name"],
                "category": d.get("category_name") or "",
                "geometry_type": d.get("geometry_type") or geometry.get("type"),
                "coordinate_provenance": provenance,
                "external_uris": d.get("external_uris") or "",
            },
        })
    return json.dumps({"type": "FeatureCollection", "features": features},
                      ensure_ascii=False, indent=2)


_TEI_NS = "http://www.tei-c.org/ns/1.0"
_XML_NS = "http://www.w3.org/XML/1998/namespace"
_PLACE_WORDS = ("place", "river", "hydrolog", "ecolog", "geograph")


def _tei(parent, tag, text=None, **attrs):
    node = etree.SubElement(parent, f"{{{_TEI_NS}}}{tag}")
    if text is not None:
        node.text = text
    for key, value in attrs.items():
        node.set(key, str(value))
    return node


def _word(value) -> str:
    """A value TEI accepts for @type and @name: a single word, so spaces become underscores."""
    return "_".join(str(value or "").split()) or "other"


def _fill_passage(el, text, mentions):
    """Write *text* into *el*, wrapping each mention in <rs ref="#ENT-..."> by its offsets.

    Mentions are plain_text offsets. Overlapping spans cannot be nested in a
    single <rs>, so a mention that overlaps an earlier one is skipped and
    counted; the count is returned so the export can state it openly.
    """
    skipped, cursor, last = 0, 0, None
    for m in sorted(mentions, key=lambda x: (x["char_start"], -x["char_end"])):
        start, end = m["char_start"], m["char_end"]
        if start < cursor or end > len(text) or text[start:end] != m["surface_form"]:
            skipped += 1
            continue
        chunk = text[cursor:start]
        if last is None:
            el.text = (el.text or "") + chunk
        else:
            last.tail = (last.tail or "") + chunk
        last = etree.SubElement(el, f"{{{_TEI_NS}}}rs")
        last.set("ref", f"#{m['entity_id']}")
        last.set(f"{{{_XML_NS}}}id", m["mention_id"])
        last.text = text[start:end]
        cursor = end
    rest = text[cursor:]
    if last is None:
        el.text = (el.text or "") + rest
    else:
        last.tail = (last.tail or "") + rest
    return skipped


def _place_record(conn, entity_id):
    if not _has_table(conn, "entity_external_data"):
        return None
    row = conn.execute("SELECT data_json FROM entity_external_data WHERE entity_id = ? AND authority = 'wikidata'", (entity_id,)).fetchone()
    return json.loads(row[0]) if row else None


def generate_tei_xml(conn, doc_id: str) -> str:
    """TEI P5 export of one document.

    * Passage text is the stored plain text; each passage keeps its stable id as
      ``xml:id`` and its type/sequence as ``type``/``n``.
    * Active mentions are encoded in place as ``<rs ref="#ENT-...">``.
    * Entities (mentioned in this document, active only) and the document's own
      relationships go in ``<standOff>`` (``listPerson``/``listPlace``/``listObject``
      and ``listRelation``), with external authority identifiers as ``<idno>``.
    """
    doc = conn.execute("SELECT * FROM documents WHERE doc_id = ?", (doc_id,)).fetchone()
    if not doc:
        return ""
    passages = conn.execute("SELECT * FROM passages WHERE doc_id = ? ORDER BY sequence", (doc_id,)).fetchall()
    mentions = conn.execute(
        "SELECT * FROM mentions WHERE doc_id = ? AND deleted_at IS NULL AND char_start IS NOT NULL "
        "AND entity_id IN (SELECT entity_id FROM entities WHERE deleted_at IS NULL)", (doc_id,)).fetchall()
    by_passage: dict[str, list] = {}
    for m in mentions:
        by_passage.setdefault(m["passage_id"], []).append(m)

    tei = etree.Element(f"{{{_TEI_NS}}}TEI", nsmap={None: _TEI_NS})
    header = _tei(tei, "teiHeader")
    file_desc = _tei(header, "fileDesc")
    title_stmt = _tei(file_desc, "titleStmt")
    _tei(title_stmt, "title", doc["title"])
    if doc["author"]:
        _tei(title_stmt, "author", doc["author"])
    _tei(_tei(file_desc, "publicationStmt"), "p", "Unpublished research encoding produced with ANVAYA (অন্বয়).")
    src_desc = _tei(file_desc, "sourceDesc")
    bibl = _tei(src_desc, "bibl")
    _tei(bibl, "title", doc["title"])
    if doc["publication_info"]:
        _tei(bibl, "note", doc["publication_info"], type="publication")
    _tei(bibl, "idno", doc["file_hash"], type="sha256")
    _tei(bibl, "note", doc["original_filename"], type="original-filename")
    encoding = _tei(header, "encodingDesc")
    _tei(encoding, "p", "Passage text is the readable plain text of the Markdown source. "
         "Annotations (<rs>) mark researcher-verified mentions of entities.")
    if doc["language"]:
        _tei(_tei(header, "profileDesc"), "langUsage").append(
            etree.Element(f"{{{_TEI_NS}}}language", ident=doc["language"]))

    # ---- standOff: entities mentioned here, relationships scoped here
    entity_ids = sorted({m["entity_id"] for m in mentions})
    rels = conn.execute(
        "SELECT r.*, rt.name AS type_name, rt.directed FROM relationships r "
        "JOIN relationship_types rt ON rt.type_id = r.type_id "
        "JOIN entities s ON s.entity_id = r.source_entity_id AND s.deleted_at IS NULL "
        "JOIN entities t ON t.entity_id = r.target_entity_id AND t.deleted_at IS NULL "
        "WHERE r.deleted_at IS NULL AND r.doc_id = ? ORDER BY r.relationship_id", (doc_id,)).fetchall()
    for r in rels:
        for eid in (r["source_entity_id"], r["target_entity_id"]):
            if eid not in entity_ids:
                entity_ids.append(eid)
    entity_ids.sort()
    if entity_ids:
        grouped = _identifiers_grouped(conn)
        ph = ",".join("?" * len(entity_ids))
        ent_rows = conn.execute(
            f"SELECT e.entity_id, e.canonical_name, e.alt_names, e.latitude, e.longitude, c.name AS category_name, c.category_id, c.parent_id FROM entities e "
            f"JOIN entity_categories c ON c.category_id = e.category_id WHERE e.entity_id IN ({ph}) "
            "ORDER BY e.entity_id", entity_ids).fetchall()
        stand_off = _tei(tei, "standOff")
        lists: dict[str, etree._Element] = {}

        def container(kind):
            if kind not in lists:
                lists[kind] = _tei(stand_off, kind)
            return lists[kind]

        all_cats = {r[0]: (r[1] or "", r[2]) for r in conn.execute("SELECT category_id, name, parent_id FROM entity_categories")}

        def lineage(cid):
            names, seen = [], set()
            while cid is not None and cid in all_cats and cid not in seen:
                seen.add(cid)
                names.append(all_cats[cid][0].lower())
                cid = all_cats[cid][1]
            return names

        for er in ent_rows:
            cat = (er["category_name"] or "")
            low = cat.lower()
            line = lineage(er["category_id"])
            if "person" in line:
                node = _tei(container("listPerson"), "person"); name_tag = "persName"
            elif any(k in n for n in line for k in _PLACE_WORDS):
                node = _tei(container("listPlace"), "place"); name_tag = "placeName"
            else:
                node = _tei(container("listObject"), "object", type=_word(cat)); name_tag = "objectName"
            node.set(f"{{{_XML_NS}}}id", er["entity_id"])
            if name_tag == "objectName":                         # names and numbers of an object stand in its identifier
                node = _tei(node, "objectIdentifier")
            _tei(node, name_tag, er["canonical_name"])
            for alt in [a.strip() for a in (er["alt_names"] or "").replace("；", ",").replace(";", ",").split(",") if a.strip()]:
                _tei(node, name_tag, alt, type="alternative")
            if name_tag == "placeName":
                place_rec = _place_record(conn, er["entity_id"])
                lat, lon = er["latitude"] if "latitude" in er.keys() else None, er["longitude"] if "longitude" in er.keys() else None
                if place_rec:
                    for c in place_rec.get("country", [])[:1]:
                        _tei(node, "country", c["label"], ref=f"http://www.wikidata.org/entity/{c['qid']}")
                    country_ids = {c["qid"] for c in place_rec.get("country", [])}
                    for level in reversed(place_rec.get("admin_chain", [])):
                        if level["qid"] not in country_ids:
                            _tei(node, "region", level["label"], ref=f"http://www.wikidata.org/entity/{level['qid']}")
                if lat is not None and lon is not None:
                    loc = _tei(node, "location")
                    _tei(loc, "geo", f"{lat} {lon}")
            for ident in grouped.get(er["entity_id"], []):
                idno = _tei(node, "idno", ident["external_uri"] or ident["external_identifier"],
                            type=_word(ident["namespace"]))
        if rels:
            rel_list = _tei(stand_off, "listRelation")
            for r in rels:
                rel = _tei(rel_list, "relation", name=_word(r["type_name"]),
                           active=f"#{r['source_entity_id']}",
                           passive=f"#{r['target_entity_id']}") if r["directed"] else \
                      _tei(rel_list, "relation", name=_word(r["type_name"]),
                           mutual=f"#{r['source_entity_id']} #{r['target_entity_id']}")
                rel.set(f"{{{_XML_NS}}}id", r["relationship_id"])
                if r["description"]:
                    _tei(rel, "desc", r["description"])

    text_el = _tei(tei, "text")
    body = _tei(text_el, "body")
    skipped = 0
    # TEI allows a <head> only at the start of a division, so each heading opens a <div> that is
    # nested by heading level and holds the passages up to the next heading.
    open_divs: list[tuple[int, etree._Element]] = []
    for p in passages:
        if p["passage_type"] == "heading":
            level = p["heading_level"] or 1
            while open_divs and open_divs[-1][0] >= level:
                open_divs.pop()
            div = _tei(open_divs[-1][1] if open_divs else body, "div", type="section", n=level)
            open_divs.append((level, div))
            el = _tei(div, "head", n=p["sequence"])
        else:
            parent = open_divs[-1][1] if open_divs else body
            el = _tei(parent, "p", n=p["sequence"])
            if p["passage_type"] != "paragraph":
                el.set("rend", p["passage_type"])
        el.set(f"{{{_XML_NS}}}id", p["passage_id"])
        skipped += _fill_passage(el, p["plain_text"], by_passage.get(p["passage_id"], []))
    if skipped:
        _tei(encoding, "p", f"{skipped} overlapping or inconsistent mention(s) could not be encoded inline "
             "and remain only in the ANVAYA database.")

    return etree.tostring(tei, pretty_print=True, xml_declaration=True, encoding="UTF-8").decode("utf-8")
