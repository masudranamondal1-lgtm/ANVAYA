"""Entity catalogue and relationship operations built on database.db.

Every change here is researcher-initiated and leaves a row in audit_log. Merges store
what they moved, so a merge can be undone exactly.
"""
from __future__ import annotations

import json
from collections import defaultdict

from . import db


def ensure_tables(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS variant_dismissals (entity_a TEXT NOT NULL, entity_b TEXT NOT NULL, "
        "dismissed_at TEXT NOT NULL, PRIMARY KEY (entity_a, entity_b))")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS cooccurrence_dismissals (entity_a TEXT NOT NULL, entity_b TEXT NOT NULL, "
        "dismissed_at TEXT NOT NULL, PRIMARY KEY (entity_a, entity_b))")


def _pair(a, b):
    return (a, b) if a < b else (b, a)


def _split_names(value) -> list[str]:
    return [x.strip() for x in str(value or "").split(",") if x.strip()]


# ---------------------------------------------------------------- frequency
def entity_frequency(conn, profile_id, doc_id=None) -> list[dict]:
    """One row per active entity: mentions, documents, and how often each written form occurs."""
    doc_clause, params = ("AND m.doc_id = ?", [doc_id]) if doc_id else ("", [])
    rows = conn.execute(f"""
        SELECT e.entity_id, e.canonical_name, e.alt_names, e.category_id, c.name AS category_name,
               e.description, e.notes, COALESCE(e.auto_suggest, 1) AS auto_suggest, m.surface_form, m.doc_id, COUNT(m.mention_id) AS n
        FROM entities e JOIN entity_categories c ON c.category_id = e.category_id
        LEFT JOIN mentions m ON m.entity_id = e.entity_id AND m.deleted_at IS NULL {doc_clause}
             AND m.doc_id IN (SELECT doc_id FROM documents WHERE deleted_at IS NULL)
        WHERE e.profile_id = ? AND e.deleted_at IS NULL
        GROUP BY e.entity_id, m.surface_form, m.doc_id""", params + [profile_id]).fetchall()
    out: dict[str, dict] = {}
    for r in rows:
        e = out.setdefault(r["entity_id"], {
            "entity_id": r["entity_id"], "canonical_name": r["canonical_name"], "alt_names": r["alt_names"] or "",
            "category_id": r["category_id"], "category_name": r["category_name"], "description": r["description"] or "",
            "notes": r["notes"] or "", "auto_suggest": r["auto_suggest"], "mentions": 0, "docs": set(), "variants": defaultdict(int)})
        if r["surface_form"] is not None and r["n"]:
            e["mentions"] += r["n"]
            e["docs"].add(r["doc_id"])
            e["variants"][r["surface_form"]] += r["n"]
    result = []
    for e in out.values():
        variants = sorted(e["variants"].items(), key=lambda kv: -kv[1])
        e["documents"] = len(e.pop("docs"))
        e["variants"] = variants
        e["variant_summary"] = " · ".join(f"{s} ×{n}" for s, n in variants)
        result.append(e)
    return sorted(result, key=lambda e: (-e["mentions"], e["canonical_name"]))


def mentions_per_document(conn, entity_id) -> list[dict]:
    return [dict(r) for r in conn.execute("""
        SELECT m.doc_id, d.title, COUNT(*) AS mentions FROM mentions m JOIN documents d ON d.doc_id = m.doc_id
        WHERE m.entity_id = ? AND m.deleted_at IS NULL AND d.deleted_at IS NULL
        GROUP BY m.doc_id ORDER BY mentions DESC""", (entity_id,))]


def mentions_page(conn, entity_id, limit=20, offset=0, surface=None):
    clause, params = ("AND m.surface_form = ?", [surface]) if surface else ("", [])
    return [dict(r) for r in conn.execute(f"""
        SELECT m.mention_id, m.surface_form, m.char_start, m.char_end, m.doc_id, m.passage_id, m.note, p.plain_text
        FROM mentions m JOIN passages p ON p.passage_id = m.passage_id
        WHERE m.entity_id = ? AND m.deleted_at IS NULL {clause}
        ORDER BY m.doc_id, p.rowid, m.char_start LIMIT ? OFFSET ?""", [entity_id] + params + [limit, offset])]


def shared_document_count(conn, a, b) -> int:
    return conn.execute("""SELECT COUNT(DISTINCT m1.doc_id) FROM mentions m1 JOIN mentions m2 ON m1.doc_id = m2.doc_id
                           WHERE m1.entity_id = ? AND m2.entity_id = ? AND m1.deleted_at IS NULL AND m2.deleted_at IS NULL""",
                        (a, b)).fetchone()[0]


# ---------------------------------------------------------------- entity editing
ENTITY_FIELDS = ("canonical_name", "category_id", "alt_names", "transliteration", "description", "notes")


def update_entity(conn, entity_id, **fields) -> None:
    fields = {k: v for k, v in fields.items() if k in ENTITY_FIELDS}
    if "canonical_name" in fields and not str(fields["canonical_name"] or "").strip():
        raise ValueError("Canonical name cannot be empty.")
    old = conn.execute("SELECT * FROM entities WHERE entity_id = ? AND deleted_at IS NULL", (entity_id,)).fetchone()
    if not old:
        raise ValueError(f"Active entity not found: {entity_id}")
    if "alt_names" in fields:
        names = [n for n in _split_names(fields["alt_names"]) if n != (fields.get("canonical_name") or old["canonical_name"])]
        fields["alt_names"] = ", ".join(dict.fromkeys(names)) or None
    if not fields:
        return
    sets = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(f"UPDATE entities SET {sets} WHERE entity_id = ?", list(fields.values()) + [entity_id])
    db.log_audit(conn, "entities", entity_id, "updated",
                 old_value=json.dumps({k: old[k] for k in fields}, ensure_ascii=False),
                 new_value=json.dumps(fields, ensure_ascii=False))


def add_aliases(conn, entity_id, aliases) -> None:
    e = conn.execute("SELECT canonical_name, alt_names FROM entities WHERE entity_id = ?", (entity_id,)).fetchone()
    names = _split_names(e["alt_names"]) + [a.strip() for a in aliases if a and a.strip()]
    update_entity(conn, entity_id, alt_names=", ".join(n for n in names if n != e["canonical_name"]))


def make_canonical(conn, entity_id, new_name) -> None:
    """Use one of the written forms as the canonical name; the old name becomes an alias."""
    e = conn.execute("SELECT canonical_name, alt_names FROM entities WHERE entity_id = ?", (entity_id,)).fetchone()
    names = [e["canonical_name"]] + _split_names(e["alt_names"])
    update_entity(conn, entity_id, canonical_name=new_name.strip(), alt_names=", ".join(n for n in names if n != new_name.strip()))


def trash_entities(conn, entity_ids) -> int:
    n = 0
    for eid in entity_ids:
        cur = conn.execute("UPDATE entities SET deleted_at = ? WHERE entity_id = ? AND deleted_at IS NULL", (db.utc_now(), eid))
        if cur.rowcount:
            n += 1
            db.log_audit(conn, "entities", eid, "soft_deleted")
    return n


def set_category(conn, entity_ids, category_id) -> int:
    for eid in entity_ids:
        update_entity(conn, eid, category_id=category_id)
    return len(entity_ids)


def reassign_mention(conn, mention_id, new_entity_id) -> None:
    m = conn.execute("SELECT * FROM mentions WHERE mention_id = ? AND deleted_at IS NULL", (mention_id,)).fetchone()
    if not m:
        raise ValueError("Mention not found.")
    dup = conn.execute("SELECT mention_id FROM mentions WHERE entity_id = ? AND passage_id = ? AND char_start = ? AND char_end = ? AND deleted_at IS NULL",
                       (new_entity_id, m["passage_id"], m["char_start"], m["char_end"])).fetchone()
    if dup:
        conn.execute("UPDATE mentions SET deleted_at = ? WHERE mention_id = ?", (db.utc_now(), mention_id))
        db.log_audit(conn, "mentions", mention_id, "soft_deleted", new_value=f"duplicate of {dup['mention_id']}")
        return
    conn.execute("UPDATE mentions SET entity_id = ? WHERE mention_id = ?", (new_entity_id, mention_id))
    db.log_audit(conn, "mentions", mention_id, "reassigned", old_value=m["entity_id"], new_value=new_entity_id)


def trash_mention(conn, mention_id) -> None:
    conn.execute("UPDATE mentions SET deleted_at = ? WHERE mention_id = ? AND deleted_at IS NULL", (db.utc_now(), mention_id))
    db.log_audit(conn, "mentions", mention_id, "soft_deleted")


# ---------------------------------------------------------------- merge / undo
# What else points at an entity and must follow it into a merge: (table, key)
_ATTACHED = (("entity_geometries", "geometry_id"), ("location_candidates", "candidate_id"),
             ("reconciliation_candidates", "candidate_id"), ("layer_features", "feature_id"), ("claim_entities", "rowid"))
_LOCATION = ("latitude", "longitude", "geometry_type", "location_status", "geometry_json", "coordinate_source")


def _move_attached(conn, record, target_id, sid) -> None:
    """Locations, suggestions and map features follow the entity. The surviving entity keeps its own
    main location if it has one; otherwise it takes over the other's."""
    has_primary = conn.execute("SELECT 1 FROM entity_geometries WHERE entity_id = ? AND is_primary = 1", (target_id,)).fetchone()
    t = conn.execute(f"SELECT {', '.join(_LOCATION)} FROM entities WHERE entity_id = ?", (target_id,)).fetchone()
    s = conn.execute(f"SELECT {', '.join(_LOCATION)} FROM entities WHERE entity_id = ?", (sid,)).fetchone()
    located = t["latitude"] is not None or t["geometry_json"]
    if has_primary or located:
        record["demoted"] = [r[0] for r in conn.execute("SELECT geometry_id FROM entity_geometries WHERE entity_id = ? AND is_primary = 1", (sid,))]
        conn.execute("UPDATE entity_geometries SET is_primary = 0 WHERE entity_id = ?", (sid,))
    elif s["latitude"] is not None or s["geometry_json"]:
        record["location"] = {"before": dict(t), "after": dict(s)}
        conn.execute(f"UPDATE entities SET {', '.join(c + ' = ?' for c in _LOCATION)} WHERE entity_id = ?", [s[c] for c in _LOCATION] + [target_id])
    for table, key in _ATTACHED:
        if db._existing_columns(conn, table):
            record["moved"][table] = [r[0] for r in conn.execute(f"SELECT {key} FROM {table} WHERE entity_id = ?", (sid,))]
            conn.execute(f"UPDATE OR IGNORE {table} SET entity_id = ? WHERE entity_id = ?", (target_id, sid))
    if db._existing_columns(conn, "entity_external_data"):     # one record per authority: the survivor's own is kept
        record["external"] = [r[0] for r in conn.execute(
            "SELECT authority FROM entity_external_data WHERE entity_id = ? AND authority NOT IN (SELECT authority FROM entity_external_data WHERE entity_id = ?)", (sid, target_id))]
        for a in record["external"]:
            conn.execute("UPDATE entity_external_data SET entity_id = ? WHERE entity_id = ? AND authority = ?", (target_id, sid, a))


def identifier_conflicts(conn, entity_id=None) -> list[dict]:
    """Entities holding two different accepted identifiers from one authority (often the sign of a wrong
    merge). Nothing is chosen here: the researcher decides which identifier is right."""
    return [dict(r) for r in conn.execute("""
        SELECT e.entity_id, e.canonical_name, a.provider_name, GROUP_CONCAT(i.external_identifier, ', ') AS identifiers
        FROM entity_identifiers i JOIN external_authorities a ON a.authority_id = i.authority_id
        JOIN entities e ON e.entity_id = i.entity_id AND e.deleted_at IS NULL
        WHERE i.match_status = 'accepted' AND (? IS NULL OR e.entity_id = ?)
        GROUP BY e.entity_id, a.authority_id HAVING COUNT(DISTINCT i.external_identifier) > 1 ORDER BY e.canonical_name""", (entity_id, entity_id))]


def merge_entities(conn, target_id, source_ids) -> list[int]:
    """Merge each source entity into target. Returns the audit log ids (one per source, used for undo)."""
    target = conn.execute("SELECT * FROM entities WHERE entity_id = ? AND deleted_at IS NULL", (target_id,)).fetchone()
    if not target:
        raise ValueError(f"Target entity not found: {target_id}")
    log_ids = []
    for sid in source_ids:
        if sid == target_id:
            continue
        src = conn.execute("SELECT * FROM entities WHERE entity_id = ? AND deleted_at IS NULL", (sid,)).fetchone()
        if not src:
            raise ValueError(f"Entity to merge not found: {sid}")
        cur_target = conn.execute("SELECT alt_names, description FROM entities WHERE entity_id = ?", (target_id,)).fetchone()
        record = {"target": target_id, "source": sid, "alt_before": cur_target["alt_names"],
                  "desc_before": cur_target["description"], "mentions": [], "dup_mentions": [],
                  "rel_source": [], "rel_target": [], "self_loops": [], "identifiers": [], "moved": {}, "location": None}
        for m in conn.execute("SELECT * FROM mentions WHERE entity_id = ? AND deleted_at IS NULL", (sid,)).fetchall():
            dup = conn.execute("SELECT 1 FROM mentions WHERE entity_id = ? AND passage_id = ? AND char_start = ? AND char_end = ? AND deleted_at IS NULL",
                               (target_id, m["passage_id"], m["char_start"], m["char_end"])).fetchone()
            if dup:
                conn.execute("UPDATE mentions SET deleted_at = ? WHERE mention_id = ?", (db.utc_now(), m["mention_id"]))
                record["dup_mentions"].append(m["mention_id"])
            else:
                conn.execute("UPDATE mentions SET entity_id = ? WHERE mention_id = ?", (target_id, m["mention_id"]))
                record["mentions"].append(m["mention_id"])
        for r in conn.execute("SELECT relationship_id, source_entity_id, target_entity_id FROM relationships WHERE (source_entity_id = ? OR target_entity_id = ?) AND deleted_at IS NULL", (sid, sid)).fetchall():
            if r["source_entity_id"] == sid:
                record["rel_source"].append(r["relationship_id"])
            if r["target_entity_id"] == sid:
                record["rel_target"].append(r["relationship_id"])
        conn.execute("UPDATE relationships SET source_entity_id = ? WHERE source_entity_id = ? AND deleted_at IS NULL", (target_id, sid))
        conn.execute("UPDATE relationships SET target_entity_id = ? WHERE target_entity_id = ? AND deleted_at IS NULL", (target_id, sid))
        for r in conn.execute("SELECT relationship_id FROM relationships WHERE source_entity_id = ? AND target_entity_id = ? AND deleted_at IS NULL", (target_id, target_id)).fetchall():
            conn.execute("UPDATE relationships SET deleted_at = ? WHERE relationship_id = ?", (db.utc_now(), r["relationship_id"]))
            record["self_loops"].append(r["relationship_id"])
        has_ids = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='entity_identifiers'").fetchone()
        if has_ids:
            for i in conn.execute("SELECT identifier_id, authority_id, external_identifier FROM entity_identifiers WHERE entity_id = ?", (sid,)).fetchall():
                clash = conn.execute("SELECT 1 FROM entity_identifiers WHERE entity_id = ? AND authority_id = ? AND external_identifier = ?",
                                     (target_id, i["authority_id"], i["external_identifier"])).fetchone()
                if not clash:
                    conn.execute("UPDATE entity_identifiers SET entity_id = ? WHERE identifier_id = ?", (target_id, i["identifier_id"]))
                    record["identifiers"].append(i["identifier_id"])
        _move_attached(conn, record, target_id, sid)
        names = _split_names(cur_target["alt_names"]) + [src["canonical_name"]] + _split_names(src["alt_names"])
        names = [n for n in dict.fromkeys(names) if n != target["canonical_name"]]
        desc = cur_target["description"]
        if src["description"] and src["description"] not in (desc or ""):
            desc = (desc + "\n\n" if desc else "") + src["description"]
        record["alt_after"], record["desc_after"] = ", ".join(names) or None, desc
        conn.execute("UPDATE entities SET alt_names = ?, description = ? WHERE entity_id = ?", (record["alt_after"], desc, target_id))
        conn.execute("UPDATE entities SET deleted_at = ? WHERE entity_id = ?", (db.utc_now(), sid))
        db.log_audit(conn, "entities", target_id, "merged", old_value=json.dumps(record, ensure_ascii=False),
                     new_value=f"{sid} merged into {target_id}")
        log_ids.append(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
    return log_ids


def merge_history(conn, limit=30) -> list[dict]:
    rows = conn.execute("SELECT log_id, record_id, old_value, new_value, timestamp FROM audit_log WHERE record_type = 'entities' AND operation = 'merged' ORDER BY log_id DESC LIMIT ?", (limit,)).fetchall()
    undone = {r["record_id"] for r in conn.execute("SELECT record_id FROM audit_log WHERE record_type = 'merge' AND operation = 'undone'")}
    out = []
    for r in rows:
        rec = json.loads(r["old_value"])
        names = {x["entity_id"]: x["canonical_name"] for x in conn.execute("SELECT entity_id, canonical_name FROM entities WHERE entity_id IN (?, ?)", (rec["source"], rec["target"]))}
        out.append({"log_id": r["log_id"], "timestamp": r["timestamp"], "source": rec["source"], "target": rec["target"],
                    "source_name": names.get(rec["source"], rec["source"]), "target_name": names.get(rec["target"], rec["target"]),
                    "mentions": len(rec["mentions"]), "undone": str(r["log_id"]) in undone})
    return out


def undo_merge(conn, log_id) -> None:
    row = conn.execute("SELECT old_value FROM audit_log WHERE log_id = ? AND operation = 'merged'", (log_id,)).fetchone()
    if not row:
        raise ValueError("Merge record not found.")
    if conn.execute("SELECT 1 FROM audit_log WHERE record_type = 'merge' AND record_id = ? AND operation = 'undone'", (str(log_id),)).fetchone():
        raise ValueError("This merge was already undone.")
    rec = json.loads(row["old_value"])
    sid, tid = rec["source"], rec["target"]
    conn.execute("UPDATE entities SET deleted_at = NULL WHERE entity_id = ?", (sid,))
    for mid in rec["mentions"]:
        conn.execute("UPDATE mentions SET entity_id = ? WHERE mention_id = ? AND entity_id = ?", (sid, mid, tid))
    for mid in rec["dup_mentions"]:
        conn.execute("UPDATE mentions SET deleted_at = NULL WHERE mention_id = ?", (mid,))
    for rid in rec["rel_source"]:
        conn.execute("UPDATE relationships SET source_entity_id = ? WHERE relationship_id = ?", (sid, rid))
    for rid in rec["rel_target"]:
        conn.execute("UPDATE relationships SET target_entity_id = ? WHERE relationship_id = ?", (sid, rid))
    for rid in rec["self_loops"]:
        conn.execute("UPDATE relationships SET deleted_at = NULL WHERE relationship_id = ?", (rid,))
    for iid in rec["identifiers"]:
        conn.execute("UPDATE entity_identifiers SET entity_id = ? WHERE identifier_id = ?", (sid, iid))
    for table, key in _ATTACHED:
        for i in rec.get("moved", {}).get(table, []):
            conn.execute(f"UPDATE {table} SET entity_id = ? WHERE {key} = ? AND entity_id = ?", (sid, i, tid))
    for i in rec.get("demoted", []):
        conn.execute("UPDATE entity_geometries SET is_primary = 1 WHERE geometry_id = ? AND entity_id = ?", (i, sid))
    for a in rec.get("external", []):
        conn.execute("UPDATE entity_external_data SET entity_id = ? WHERE entity_id = ? AND authority = ?", (sid, tid, a))
    now = conn.execute(f"SELECT alt_names, description, {', '.join(_LOCATION)} FROM entities WHERE entity_id = ?", (tid,)).fetchone()
    loc = rec.get("location")
    if loc and all(now[c] == loc["after"][c] for c in _LOCATION):
        conn.execute(f"UPDATE entities SET {', '.join(c + ' = ?' for c in _LOCATION)} WHERE entity_id = ?", [loc["before"][c] for c in _LOCATION] + [tid])
    # names and description: take back only what the merge added, keep what was edited since
    alt, desc = rec["alt_before"], rec["desc_before"]
    if "alt_after" in rec and now["alt_names"] != rec["alt_after"]:
        added = set(_split_names(rec["alt_after"])) - set(_split_names(rec["alt_before"]))
        alt = ", ".join(n for n in _split_names(now["alt_names"]) if n not in added) or None
    if "desc_after" in rec and now["description"] != rec["desc_after"]:
        desc = now["description"]
    conn.execute("UPDATE entities SET alt_names = ?, description = ? WHERE entity_id = ?", (alt, desc, tid))
    db.log_audit(conn, "merge", str(log_id), "undone", new_value=f"{sid} separated again from {tid}")


def dismiss_variant(conn, a, b) -> None:
    ensure_tables(conn)
    conn.execute("INSERT OR IGNORE INTO variant_dismissals VALUES (?, ?, ?)", (*_pair(a, b), db.utc_now()))


def dismissed_variants(conn) -> set:
    ensure_tables(conn)
    return {(r[0], r[1]) for r in conn.execute("SELECT entity_a, entity_b FROM variant_dismissals")}


# ---------------------------------------------------------------- candidates -> mentions in bulk
def accept_candidates_by_surface(conn, doc_id, surface_form, entity_id, rel_start=None, rel_end=None, linked_text=None) -> tuple[int, int]:
    """Link every pending candidate in the document whose text is `surface_form` to `entity_id`.

    rel_start/rel_end: the researcher's edit relative to the candidate start (same edit for all);
    an occurrence where the edited text would differ from `linked_text` is skipped (left pending).
    Returns (linked, skipped).
    """
    rows = conn.execute("""SELECT c.candidate_id, c.passage_id, c.char_start, c.char_end, p.plain_text FROM entity_candidates c
                           JOIN passages p ON p.passage_id = c.passage_id
                           WHERE c.doc_id = ? AND c.review_status = 'pending' AND c.surface_form = ?""", (doc_id, surface_form)).fetchall()
    linked = skipped = 0
    for r in rows:
        start, end = r["char_start"], r["char_end"]
        if rel_start is not None:
            start, end = r["char_start"] + rel_start, r["char_start"] + rel_end
        text = r["plain_text"]
        span = text[start:end] if 0 <= start < end <= len(text) else None
        if span is None or (linked_text is not None and span != linked_text):
            skipped += 1
            continue
        try:
            db.save_mention(conn, entity_id=entity_id, doc_id=doc_id, passage_id=r["passage_id"], surface_form=span, char_start=start, char_end=end)
        except db.DuplicateMentionError:
            pass
        conn.execute("UPDATE entity_candidates SET review_status = 'accepted' WHERE candidate_id = ?", (r["candidate_id"],))
        linked += 1
    return linked, skipped


# ---------------------------------------------------------------- relationships
def relationship_exists(conn, source_id, target_id, type_id, exclude=None) -> str | None:
    row = conn.execute("""SELECT relationship_id FROM relationships WHERE deleted_at IS NULL AND type_id = ?
                          AND ((source_entity_id = ? AND target_entity_id = ?) OR
                               (source_entity_id = ? AND target_entity_id = ? AND type_id IN (SELECT type_id FROM relationship_types WHERE directed = 0)))
                          AND relationship_id != ?""",
                       (type_id, source_id, target_id, target_id, source_id, exclude or "")).fetchone()
    return row[0] if row else None


def create_relationship(conn, source_id, target_id, type_id, description="", *, doc_id=None, assessment="unassessed",
                        evidence_passage_id=None, allow_duplicate=False) -> str:
    if source_id == target_id:
        raise ValueError("A relationship must connect two different entities.")
    dup = relationship_exists(conn, source_id, target_id, type_id)
    if dup and not allow_duplicate:
        raise ValueError(f"The same relationship already exists ({dup}).")
    rid = db.save_relationship(conn, source_id, target_id, type_id, description, doc_id=doc_id, research_assessment=assessment)
    if evidence_passage_id:
        p = conn.execute("SELECT passage_id, doc_id, plain_text FROM passages WHERE passage_id = ?", (evidence_passage_id,)).fetchone()
        if p:
            conn.execute("UPDATE relationships SET evidence_passage_id = ? WHERE relationship_id = ?", (evidence_passage_id, rid))
            db.add_evidence_bundle(conn, rid, "Literary", p["plain_text"], f"Passage {p['passage_id']} ({p['doc_id']})",
                                   source_type="passage", source_identifier=p["passage_id"])
    return rid


def shared_passages(conn, a, b, doc_id=None, limit=30) -> list[dict]:
    clause, params = ("AND m1.doc_id = ?", [doc_id]) if doc_id else ("", [])
    return [dict(r) for r in conn.execute(f"""
        SELECT DISTINCT p.passage_id, p.doc_id, p.plain_text FROM mentions m1
        JOIN mentions m2 ON m2.passage_id = m1.passage_id
        JOIN passages p ON p.passage_id = m1.passage_id
        WHERE m1.entity_id = ? AND m2.entity_id = ? AND m1.deleted_at IS NULL AND m2.deleted_at IS NULL {clause}
        LIMIT ?""", [a, b] + params + [limit])]


def cooccurrence_pairs(conn, profile_id, doc_id=None, min_count=2, limit=60, include_related=False) -> list[dict]:
    """Pairs of entities mentioned in the same passage, most frequent first."""
    ensure_tables(conn)
    clause, params = ("AND m1.doc_id = ?", [doc_id]) if doc_id else ("", [])
    rows = conn.execute(f"""
        SELECT m1.entity_id AS a, m2.entity_id AS b, COUNT(DISTINCT m1.passage_id) AS passages, MIN(m1.passage_id) AS sample
        FROM mentions m1 JOIN mentions m2 ON m2.passage_id = m1.passage_id AND m1.entity_id < m2.entity_id
        JOIN entities e1 ON e1.entity_id = m1.entity_id JOIN entities e2 ON e2.entity_id = m2.entity_id
        WHERE m1.deleted_at IS NULL AND m2.deleted_at IS NULL AND e1.deleted_at IS NULL AND e2.deleted_at IS NULL
              AND e1.profile_id = ? AND e2.profile_id = ? {clause}
        GROUP BY m1.entity_id, m2.entity_id HAVING passages >= ? ORDER BY passages DESC LIMIT ?""",
        [profile_id, profile_id] + params + [min_count, limit * 3]).fetchall()
    related = set()
    if not include_related:
        for r in conn.execute("SELECT source_entity_id, target_entity_id FROM relationships WHERE deleted_at IS NULL"):
            related.add(_pair(r[0], r[1]))
    dismissed = {(r[0], r[1]) for r in conn.execute("SELECT entity_a, entity_b FROM cooccurrence_dismissals")}
    names = {r["entity_id"]: (r["canonical_name"], r["category_name"]) for r in db.get_entities(conn, profile_id)}
    out = []
    for r in rows:
        key = _pair(r["a"], r["b"])
        if key in related or key in dismissed:
            continue
        out.append({"a": r["a"], "b": r["b"], "a_name": names[r["a"]][0], "b_name": names[r["b"]][0],
                    "a_category": names[r["a"]][1], "b_category": names[r["b"]][1], "passages": r["passages"], "sample": r["sample"]})
        if len(out) >= limit:
            break
    return out


def dismiss_cooccurrence(conn, a, b) -> None:
    ensure_tables(conn)
    conn.execute("INSERT OR IGNORE INTO cooccurrence_dismissals VALUES (?, ?, ?)", (*_pair(a, b), db.utc_now()))


def bulk_trash_relationships(conn, rel_ids) -> int:
    n = 0
    for rid in rel_ids:
        try:
            db.soft_delete_relationship(conn, rid)
            n += 1
        except ValueError:
            pass
    return n


def bulk_set_assessment(conn, rel_ids, assessment) -> int:
    for rid in rel_ids:
        conn.execute("UPDATE relationships SET research_assessment = ? WHERE relationship_id = ? AND deleted_at IS NULL", (assessment, rid))
        db.log_audit(conn, "relationships", rid, "updated", new_value=f"assessment={assessment}")
    return len(rel_ids)


def swap_direction(conn, rel_id) -> None:
    conn.execute("UPDATE relationships SET source_entity_id = target_entity_id, target_entity_id = source_entity_id WHERE relationship_id = ? AND deleted_at IS NULL", (rel_id,))
    db.log_audit(conn, "relationships", rel_id, "direction_swapped")


def relationship_type_usage(conn, profile_id) -> list[dict]:
    return [dict(r) for r in conn.execute("""
        SELECT rt.*, (SELECT COUNT(*) FROM relationships r WHERE r.type_id = rt.type_id AND r.deleted_at IS NULL) AS in_use
        FROM relationship_types rt WHERE rt.profile_id = ? ORDER BY rt.group_name, rt.name""", (profile_id,))]


def update_relationship_type(conn, type_id, *, name, description, directed, group_name) -> None:
    if not name.strip():
        raise ValueError("Type name cannot be empty.")
    conn.execute("UPDATE relationship_types SET name = ?, description = ?, directed = ?, group_name = ? WHERE type_id = ?",
                 (name.strip(), description, 1 if directed else 0, group_name or "General", type_id))
    db.log_audit(conn, "relationship_types", str(type_id), "updated", new_value=name.strip())


def delete_relationship_type(conn, type_id) -> None:
    used = conn.execute("SELECT COUNT(*) FROM relationships WHERE type_id = ?", (type_id,)).fetchone()[0]
    if used:
        raise ValueError(f"This type is used by {used} relationship(s) (including any in Trash); reassign them first.")
    conn.execute("DELETE FROM relationship_types WHERE type_id = ?", (type_id,))
    db.log_audit(conn, "relationship_types", str(type_id), "deleted")


def relationships_for_entity(conn, entity_id) -> list[dict]:
    return [dict(r) for r in conn.execute("""
        SELECT r.relationship_id, s.canonical_name AS source_name, t.canonical_name AS target_name, rt.name AS type_name,
               r.research_assessment, r.doc_id FROM relationships r
        JOIN entities s ON s.entity_id = r.source_entity_id JOIN entities t ON t.entity_id = r.target_entity_id
        JOIN relationship_types rt ON rt.type_id = r.type_id
        WHERE r.deleted_at IS NULL AND (r.source_entity_id = ? OR r.target_entity_id = ?)""", (entity_id, entity_id))]


# ================================================================ review safety & repair
def ensure_review_tables(conn) -> None:
    ensure_tables(conn)
    conn.execute("CREATE TABLE IF NOT EXISTS suppressed_forms (form TEXT PRIMARY KEY, created_at TEXT NOT NULL)")


def suppress_form(conn, form) -> None:
    ensure_review_tables(conn)
    conn.execute("INSERT OR IGNORE INTO suppressed_forms VALUES (?, ?)", (form, db.utc_now()))
    db.log_audit(conn, "suppressed_forms", form, "created")


def unsuppress_form(conn, form) -> None:
    ensure_review_tables(conn)
    conn.execute("DELETE FROM suppressed_forms WHERE form = ?", (form,))
    db.log_audit(conn, "suppressed_forms", form, "deleted")


def suppressed_forms(conn) -> list[str]:
    ensure_review_tables(conn)
    return [r[0] for r in conn.execute("SELECT form FROM suppressed_forms ORDER BY form")]


def pending_groups(conn, doc_id, min_conf=0.0) -> list[dict]:
    """Pending suggestions grouped by their exact text, most frequent first."""
    return [dict(r) for r in conn.execute("""
        SELECT c.surface_form, COUNT(*) AS n, MAX(c.confidence_score) AS confidence,
               GROUP_CONCAT(DISTINCT c.recognition_method) AS methods,
               (SELECT c2.suggested_category_id FROM entity_candidates c2 WHERE c2.doc_id = c.doc_id AND c2.surface_form = c.surface_form
                  AND c2.review_status = 'pending' GROUP BY c2.suggested_category_id ORDER BY COUNT(*) DESC LIMIT 1) AS category_id,
               MIN(c.candidate_id) AS first_id
        FROM entity_candidates c WHERE c.doc_id = ? AND c.review_status = 'pending'
        GROUP BY c.surface_form HAVING MAX(COALESCE(c.confidence_score, 0)) >= ?
        ORDER BY n DESC, confidence DESC, c.surface_form""", (doc_id, min_conf))]


def group_samples(conn, doc_id, surface, limit=4) -> list[dict]:
    return [dict(r) for r in conn.execute("""
        SELECT c.candidate_id, c.passage_id, c.char_start, c.char_end, c.contextual_evidence, c.recognition_method, p.plain_text
        FROM entity_candidates c JOIN passages p ON p.passage_id = c.passage_id
        WHERE c.doc_id = ? AND c.surface_form = ? AND c.review_status = 'pending' ORDER BY p.rowid LIMIT ?""", (doc_id, surface, limit))]


def create_entity(conn, profile_id, name, category_id, alt_names=None, description=None) -> str:
    if not name or not name.strip():
        raise ValueError("Entity name cannot be empty.")
    eid = db.next_entity_id(conn)
    conn.execute("INSERT INTO entities (entity_id, profile_id, canonical_name, category_id, alt_names, description, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (eid, profile_id, name.strip(), category_id, alt_names, description, db.utc_now()))
    db.log_audit(conn, "entities", eid, "created", new_value=name.strip())
    return eid


def reject_group(conn, doc_id, surface, never_again=False) -> int:
    n = conn.execute("UPDATE entity_candidates SET review_status = 'rejected' WHERE doc_id = ? AND surface_form = ? AND review_status = 'pending'",
                     (doc_id, surface)).rowcount
    db.log_audit(conn, "entity_candidates", f"{doc_id}:{surface}", "rejected", new_value=str(n))
    if never_again:
        suppress_form(conn, surface)
    return n


def decision_summary(conn, doc_id) -> list[dict]:
    return [dict(r) for r in conn.execute("""
        SELECT surface_form, SUM(review_status = 'accepted') AS accepted, SUM(review_status = 'rejected') AS rejected,
               SUM(review_status = 'pending') AS pending
        FROM entity_candidates WHERE doc_id = ? GROUP BY surface_form HAVING accepted > 0 OR rejected > 0
        ORDER BY rejected DESC, accepted DESC""", (doc_id,))]


def restore_rejected(conn, doc_id, surface) -> int:
    n = conn.execute("UPDATE entity_candidates SET review_status = 'pending' WHERE doc_id = ? AND surface_form = ? AND review_status = 'rejected'",
                     (doc_id, surface)).rowcount
    db.log_audit(conn, "entity_candidates", f"{doc_id}:{surface}", "restored_to_pending", new_value=str(n))
    return n


def suspicious_links(conn, entity_id) -> list[dict]:
    """Written forms linked to this entity that share nothing with its names (likely wrong links)."""
    from modules.bengali_nlp.variants import entity_names, norm, variant_reason
    e = conn.execute("SELECT canonical_name, alt_names FROM entities WHERE entity_id = ?", (entity_id,)).fetchone()
    names = entity_names(e)
    out = []
    for r in conn.execute("SELECT surface_form, COUNT(*) AS n, GROUP_CONCAT(mention_id) AS ids FROM mentions WHERE entity_id = ? AND deleted_at IS NULL GROUP BY surface_form",
                          (entity_id,)):
        form = r["surface_form"]
        if any(norm(form) == norm(n) or variant_reason(form, n) for n in names):
            continue
        out.append({"surface_form": form, "mentions": r["n"], "mention_ids": r["ids"].split(",")})
    return out


def return_mentions_to_review(conn, mention_ids) -> int:
    """Unlink mentions and put their suggestions back in the review queue (pending)."""
    n = 0
    for mid in mention_ids:
        m = conn.execute("SELECT * FROM mentions WHERE mention_id = ? AND deleted_at IS NULL", (mid,)).fetchone()
        if not m:
            continue
        conn.execute("UPDATE mentions SET deleted_at = ? WHERE mention_id = ?", (db.utc_now(), mid))
        cand = conn.execute("SELECT candidate_id FROM entity_candidates WHERE passage_id = ? AND char_start = ? AND char_end = ?",
                            (m["passage_id"], m["char_start"], m["char_end"])).fetchone()
        if cand:
            conn.execute("UPDATE entity_candidates SET review_status = 'pending' WHERE candidate_id = ?", (cand[0],))
        else:
            conn.execute("""INSERT INTO entity_candidates (doc_id, passage_id, surface_form, char_start, char_end, suggested_category_id,
                            confidence_score, recognition_method, contextual_evidence, created_at) VALUES (?, ?, ?, ?, ?, NULL, 0.9, ?, ?, ?)""",
                         (m["doc_id"], m["passage_id"], m["surface_form"], m["char_start"], m["char_end"], "returned_for_review",
                          f"Returned from {m['entity_id']} for a new decision", db.utc_now()))
        db.log_audit(conn, "mentions", mid, "returned_to_review", old_value=m["entity_id"])
        n += 1
    return n


def entity_edit_history(conn, entity_id) -> list[dict]:
    rows = conn.execute("SELECT log_id, old_value, new_value, timestamp FROM audit_log WHERE record_type = 'entities' AND record_id = ? AND operation = 'updated' ORDER BY log_id DESC",
                        (entity_id,)).fetchall()
    out = []
    for r in rows:
        try:
            old = json.loads(r["old_value"] or "{}")
            new = json.loads(r["new_value"] or "{}")
        except ValueError:
            continue
        out.append({"log_id": r["log_id"], "timestamp": r["timestamp"], "old": old, "new": new})
    return out


def restore_entity_version(conn, entity_id, log_id) -> None:
    """Put back the values an edit replaced (canonical name, aliases, category ...)."""
    row = conn.execute("SELECT old_value FROM audit_log WHERE log_id = ? AND record_id = ? AND operation = 'updated'", (log_id, entity_id)).fetchone()
    if not row:
        raise ValueError("Edit record not found.")
    old = {k: v for k, v in json.loads(row["old_value"]).items() if k in ENTITY_FIELDS}
    update_entity(conn, entity_id, **old)


def trash_unmentioned(conn, profile_id) -> int:
    ids = [r["entity_id"] for r in entity_frequency(conn, profile_id) if not r["mentions"]]
    return trash_entities(conn, ids)


def set_auto_suggest(conn, entity_ids, on: bool) -> int:
    for eid in entity_ids:
        conn.execute("UPDATE entities SET auto_suggest = ? WHERE entity_id = ?", (1 if on else 0, eid))
        db.log_audit(conn, "entities", eid, "auto_suggest_on" if on else "auto_suggest_off")
    return len(entity_ids)


# ================================================================ external (Wikidata) place data
PLACE_KEYWORDS = ("place", "river", "hydro", "settlement", "village", "town", "region", "location", "স্থান", "নদী", "গ্রাম")


def ensure_external_tables(conn) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS entity_external_data (
        entity_id TEXT NOT NULL REFERENCES entities(entity_id) ON DELETE CASCADE,
        authority TEXT NOT NULL, external_id TEXT NOT NULL, data_json TEXT NOT NULL, retrieved_at TEXT NOT NULL,
        PRIMARY KEY (entity_id, authority))""")


def place_category_ids(conn, profile_id) -> list[int]:
    """Categories that hold places: matched by name, plus all their sub-categories."""
    cats = [dict(r) for r in conn.execute("SELECT category_id, name, parent_id FROM entity_categories WHERE profile_id = ?", (profile_id,))]
    ids = {c["category_id"] for c in cats if any(k in c["name"].lower() for k in PLACE_KEYWORDS)}
    changed = True
    while changed:
        changed = False
        for c in cats:
            if c["parent_id"] in ids and c["category_id"] not in ids:
                ids.add(c["category_id"])
                changed = True
    return sorted(ids)


def place_entities(conn, profile_id) -> list[dict]:
    ensure_external_tables(conn)
    ids = place_category_ids(conn, profile_id)
    if not ids:
        return []
    db.init_external_authorities(conn)
    return [dict(r) for r in conn.execute(f"""
        SELECT e.entity_id, e.canonical_name, e.alt_names, e.latitude, e.longitude, e.coordinate_source, c.name AS category_name,
               (SELECT COUNT(*) FROM mentions m WHERE m.entity_id = e.entity_id AND m.deleted_at IS NULL) AS mentions,
               (SELECT ei.external_identifier FROM entity_identifiers ei JOIN external_authorities ea ON ea.authority_id = ei.authority_id
                 WHERE ei.entity_id = e.entity_id AND ea.namespace = 'wikidata' LIMIT 1) AS wikidata_id,
               (SELECT retrieved_at FROM entity_external_data x WHERE x.entity_id = e.entity_id AND x.authority = 'wikidata') AS data_retrieved
        FROM entities e JOIN entity_categories c ON c.category_id = e.category_id
        WHERE e.profile_id = ? AND e.deleted_at IS NULL AND e.category_id IN ({','.join('?' * len(ids))})
        ORDER BY mentions DESC, e.canonical_name""", [profile_id] + ids)]


def get_external_data(conn, entity_id, authority="wikidata"):
    ensure_external_tables(conn)
    r = conn.execute("SELECT data_json, retrieved_at FROM entity_external_data WHERE entity_id = ? AND authority = ?", (entity_id, authority)).fetchone()
    if not r:
        return None
    d = json.loads(r["data_json"])
    d["retrieved_at"] = r["retrieved_at"]
    return d


def save_place_data(conn, entity_id, data: dict, *, set_coordinates=True, add_names=True, fill_description=True) -> dict:
    """Store a Wikidata place record for an entity: snapshot, identifier, coordinates, names, description."""
    ensure_external_tables(conn)
    db.init_external_authorities(conn)
    done = {"identifier": False, "coordinates": False, "names": 0, "description": False}
    conn.execute("INSERT OR REPLACE INTO entity_external_data VALUES (?, 'wikidata', ?, ?, ?)",
                 (entity_id, data["qid"], json.dumps(data, ensure_ascii=False), db.utc_now()))
    auth = conn.execute("SELECT authority_id FROM external_authorities WHERE namespace = 'wikidata'").fetchone()
    if auth:
        others = conn.execute("SELECT identifier_id, external_identifier FROM entity_identifiers WHERE entity_id = ? AND authority_id = ?", (entity_id, auth[0])).fetchall()
        for o in others:
            if o["external_identifier"] != data["qid"]:
                db.remove_entity_identifier(conn, o["identifier_id"])
        if not any(o["external_identifier"] == data["qid"] for o in others):
            db.add_entity_identifier(conn, entity_id, auth[0], data["qid"], data["uri"], data.get("label_bn") or data.get("label_en"),
                                     researcher_note="Confirmed in Place data (Wikidata)")
        done["identifier"] = True
    e = conn.execute("SELECT canonical_name, alt_names, description, latitude FROM entities WHERE entity_id = ?", (entity_id,)).fetchone()
    if set_coordinates and data.get("latitude") is not None:
        from modules import locations
        role = locations.guess_role(", ".join(t["label"] for t in data.get("types", [])), "Point")
        locations.add_geometry(conn, entity_id, locations.point(data["latitude"], data["longitude"]), role=role,
                               source=f"Wikidata {data['qid']} (P625)", source_id=data["qid"], certainty="Authority", primary=True)
        done["coordinates"] = True
    if add_names:
        current = [e["canonical_name"]] + _split_names(e["alt_names"])
        new = [n for n in [data.get("label_bn"), data.get("label_en"), *data.get("aliases_bn", []), *data.get("aliases_en", [])]
               if n and n not in current]
        if new:
            conn.execute("UPDATE entities SET alt_names = ? WHERE entity_id = ?", (", ".join(_split_names(e["alt_names"]) + list(dict.fromkeys(new))), entity_id))
            done["names"] = len(dict.fromkeys(new))
    if fill_description and not (e["description"] or "").strip():
        from modules.place_data import describe
        conn.execute("UPDATE entities SET description = ? WHERE entity_id = ?", (describe(data), entity_id))
        done["description"] = True
    db.log_audit(conn, "entities", entity_id, "place_data_saved", new_value=json.dumps({"qid": data["qid"], **done}, ensure_ascii=False))
    return done


def clear_place_data(conn, entity_id) -> None:
    ensure_external_tables(conn)
    conn.execute("DELETE FROM entity_external_data WHERE entity_id = ? AND authority = 'wikidata'", (entity_id,))
    db.log_audit(conn, "entities", entity_id, "place_data_removed")


_LINKED_PENDING = """FROM entity_candidates k WHERE k.doc_id = ? AND k.review_status = 'pending' AND EXISTS (
    SELECT 1 FROM mentions m WHERE m.passage_id = k.passage_id AND m.deleted_at IS NULL
    AND m.char_start < k.char_end AND m.char_end > k.char_start)"""


def linked_pending_count(conn, doc_id) -> int:
    """Pending suggestions whose text is already linked as a mention (left over from earlier runs)."""
    return conn.execute("SELECT COUNT(*) " + _LINKED_PENDING, (doc_id,)).fetchone()[0]


def linked_pending(conn, doc_id) -> list[dict]:
    """The pending suggestions counted by linked_pending_count, with their context."""
    return [dict(r) for r in conn.execute(
        "SELECT k.candidate_id, k.surface_form, k.passage_id, k.char_start, k.char_end, "
        "(SELECT substr(p.plain_text, max(1, k.char_start - 39), k.char_end - k.char_start + 80) FROM passages p WHERE p.passage_id = k.passage_id) AS context "
        + _LINKED_PENDING + " ORDER BY k.passage_id, k.char_start", (doc_id,))]


def clear_linked_pending(conn, doc_id) -> int:
    """Remove those pending duplicates; linked mentions, accepted and rejected suggestions are untouched."""
    n = conn.execute("DELETE " + _LINKED_PENDING.replace("FROM entity_candidates k", "FROM entity_candidates AS k"), (doc_id,)).rowcount
    db.log_audit(conn, "entity_candidates", doc_id, "cleared_already_linked", new_value=str(n))
    return n
