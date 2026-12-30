"""Corrections: control over what has already been found and over the text itself.

- occurrences / link_occurrences: annotate once, mark the same name elsewhere in the document.
- set_mention_span: fix the span of an annotation where it is read.
- rename / merge / delete categories without losing the entities in them.
- Wikidata rejections: a refused item is removed from the local lookup cache (not recorded).
- Scholarly text edits and comments: each with a kind and a stated reason, kept as data,
  reversible (undo / redo), single or in bulk across a document or the corpus. Annotation,
  candidate and comment offsets in the passage follow the change.

Tables (created on first use, nothing existing is altered): text_edits, text_comments.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid

from database import db
from utils import search_form

EDIT_KINDS = ("ocr", "typo", "normalise", "emend", "restore", "other")
_LETTER = re.compile(r"[\wঀ-৿]")


def ensure_tables(conn) -> None:
    db._execute_script(conn, """
    CREATE TABLE IF NOT EXISTS text_edits (edit_id INTEGER PRIMARY KEY AUTOINCREMENT, batch_id TEXT, doc_id TEXT NOT NULL,
        passage_id TEXT NOT NULL, char_start INTEGER NOT NULL, old_text TEXT NOT NULL, new_text TEXT NOT NULL,
        kind TEXT NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL, undone_at TEXT);
    CREATE TABLE IF NOT EXISTS text_comments (comment_id INTEGER PRIMARY KEY AUTOINCREMENT, doc_id TEXT NOT NULL,
        passage_id TEXT NOT NULL, char_start INTEGER NOT NULL, char_end INTEGER NOT NULL, quoted TEXT NOT NULL,
        body TEXT NOT NULL, reason TEXT, created_at TEXT NOT NULL, deleted_at TEXT);
    CREATE INDEX IF NOT EXISTS idx_text_edits_passage ON text_edits(passage_id);
    CREATE INDEX IF NOT EXISTS idx_text_comments_passage ON text_comments(passage_id);
    """)
    if "removed_marks" not in (db._existing_columns(conn, "text_edits") or set()):
        conn.execute("ALTER TABLE text_edits ADD COLUMN removed_marks TEXT")


# ---------------------------------------------------------------- annotate once
# What may follow a Bengali name inside the same word: case endings, the definite article, plural, and the particles ও / ই.
_ENDINGS = frozenset("""র ের কে ে তে য় য়ে রা েরা দের দেরকে েরকে টা টি টার টির টাকে টিকে টাও টিও গুলো গুলি গুলোর গুলির গুলোকে খানা খানি ও ই ওই কেও কেই তেও তেই রও েও য়ও রই েই র্""".split())


def name_at(text: str, s: int, e: int) -> bool:
    """A name occurs here: it starts a word and either ends it or is followed only by a case ending.
    So আম is found in আমকে and আমের, but not inside আমি or আমার (other words)."""
    if s > 0 and _LETTER.match(text[s - 1]):
        return False
    j = e
    while j < len(text) and _LETTER.match(text[j]):
        j += 1
    tail = text[e:j]
    return tail == "" or tail in _ENDINGS


def _bounded(text: str, s: int, e: int) -> bool:
    """A match starts a word; it may end inside one (Bengali case endings follow the name)."""
    return s == 0 or not _LETTER.match(text[s - 1])


def occurrences(conn, doc_id: str, surface: str, entity_id: str | None = None) -> list[dict]:
    """Other places in the document where `surface` begins a word and is not yet annotated
    (for this entity, or for any entity if entity_id is None)."""
    surface = (surface or "").strip()
    if not surface:
        return []
    taken = {}
    for m in conn.execute("SELECT passage_id, char_start, char_end, entity_id FROM mentions WHERE doc_id=? AND deleted_at IS NULL", (doc_id,)):
        taken.setdefault(m["passage_id"], []).append((m["char_start"], m["char_end"], m["entity_id"]))
    out = []
    for p in conn.execute("SELECT passage_id, plain_text FROM passages WHERE doc_id=? ORDER BY sequence", (doc_id,)):
        text = p["plain_text"] or ""
        for i, e in search_form.find_all(text, surface):
            busy = any(s0 is not None and s0 < e and i < e0 for s0, e0, _x in taken.get(p["passage_id"], []))
            if name_at(text, i, e) and not busy:
                out.append({"passage_id": p["passage_id"], "start": i, "end": e, "found": text[i:e],
                            "context": text[max(0, i - 40):i] + "【" + text[i:e] + "】" + text[e:e + 40]})
    return out


def link_occurrences(conn, doc_id: str, entity_id: str, surface: str, chosen: list[dict]) -> int:
    n = 0
    for o in chosen:
        try:
            db.save_mention(conn, entity_id=entity_id, doc_id=doc_id, passage_id=o["passage_id"], surface_form=o.get("found") or surface,
                            char_start=o["start"], char_end=o["end"], note="Marked with 'same name elsewhere'")
            n += 1
        except (db.DuplicateMentionError, db.OffsetValidationError):
            continue
        conn.execute("""UPDATE entity_candidates SET review_status='accepted' WHERE passage_id=? AND char_start=? AND char_end=?
                        AND review_status='pending'""", (o["passage_id"], o["start"], o["end"]))
    return n


# ---------------------------------------------------------------- fix an annotation in place
def set_mention_span(conn, mention_id: str, start: int, end: int) -> str:
    m = conn.execute("SELECT m.*, p.plain_text FROM mentions m JOIN passages p ON p.passage_id=m.passage_id WHERE m.mention_id=?",
                     (mention_id,)).fetchone()
    if not m:
        raise ValueError("Annotation not found.")
    text = m["plain_text"]
    if not (0 <= start < end <= len(text)):
        raise db.OffsetValidationError("Offsets out of bounds.")
    surface = text[start:end]
    if surface != surface.strip():
        raise ValueError("The span begins or ends with a space.")
    conn.execute("UPDATE mentions SET char_start=?, char_end=?, surface_form=? WHERE mention_id=?", (start, end, surface, mention_id))
    db.log_audit(conn, "mentions", mention_id, "span_changed", f"{m['char_start']}-{m['char_end']} {m['surface_form']}",
                 f"{start}-{end} {surface}")
    return surface


# ---------------------------------------------------------------- categories
def category_usage(conn, profile_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute("""
        SELECT c.category_id, c.name, c.description, c.parent_id,
               (SELECT COUNT(*) FROM entities e WHERE e.category_id=c.category_id AND e.deleted_at IS NULL) AS entities
        FROM entity_categories c WHERE c.profile_id=? ORDER BY c.name""", (profile_id,))]


def rename_category(conn, category_id: int, name: str, description: str | None = None) -> None:
    name = (name or "").strip()
    if not name:
        raise ValueError("A name is needed.")
    old = conn.execute("SELECT name, profile_id FROM entity_categories WHERE category_id=?", (category_id,)).fetchone()
    clash = conn.execute("SELECT 1 FROM entity_categories WHERE profile_id=? AND name=? AND category_id<>?",
                         (old["profile_id"], name, category_id)).fetchone()
    if clash:
        raise ValueError("Another category already has this name; merge them instead.")
    conn.execute("UPDATE entity_categories SET name=?, description=COALESCE(?, description) WHERE category_id=?",
                 (name, description, category_id))
    db.log_audit(conn, "entity_categories", str(category_id), "renamed", old["name"], name)


def merge_categories(conn, source_ids, target_id: int) -> int:
    """Move everything in the source categories into the target, then remove the sources.
    Entities keep their mentions, relationships and identifiers. Returns entities moved."""
    moved = 0
    for sid in [s for s in source_ids if s != target_id]:
        moved += conn.execute("UPDATE entities SET category_id=? WHERE category_id=?", (target_id, sid)).rowcount
        conn.execute("UPDATE entity_candidates SET suggested_category_id=? WHERE suggested_category_id=?", (target_id, sid))
        conn.execute("UPDATE attribute_definitions SET category_id=? WHERE category_id=?", (target_id, sid))
        conn.execute("UPDATE entity_categories SET parent_id=? WHERE parent_id=?", (target_id, sid))
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='lexicon_entries'").fetchone():
            conn.execute("UPDATE lexicon_entries SET category_id=? WHERE category_id=?", (target_id, sid))
        name = conn.execute("SELECT name FROM entity_categories WHERE category_id=?", (sid,)).fetchone()
        conn.execute("DELETE FROM entity_categories WHERE category_id=?", (sid,))
        db.log_audit(conn, "entity_categories", str(sid), "merged", name["name"] if name else None, str(target_id))
    return moved


def merge_relationship_types(conn, source_ids, target_id: int) -> int:
    """Move every relationship of the source types to the target type, then remove the sources."""
    moved = 0
    for sid in [s for s in source_ids if s != target_id]:
        moved += conn.execute("UPDATE relationships SET type_id=? WHERE type_id=?", (target_id, sid)).rowcount
        name = conn.execute("SELECT name FROM relationship_types WHERE type_id=?", (sid,)).fetchone()
        conn.execute("DELETE FROM relationship_types WHERE type_id=?", (sid,))
        db.log_audit(conn, "relationship_types", str(sid), "merged", name["name"] if name else None, str(target_id))
    return moved


# ---------------------------------------------------------------- Wikidata rejections
def reject_wikidata(pairs, everywhere: bool = False, db_path=None) -> int:
    """pairs: (word, qid). Removes the refused items from the local Wikidata cache, so they are not
    suggested again. Nothing is recorded in the database. everywhere=True removes them for every word."""
    from modules import wikidata_lookup
    cache = wikidata_lookup.load_cache(db_path)
    qids = {q for _w, q in pairs}
    n = 0
    for word, entry in cache.items():
        refused = qids if everywhere else {q for w, q in pairs if w == word}
        if refused and entry.get("items"):
            keep = [it for it in entry["items"] if it.get("qid") not in refused]
            n += len(entry["items"]) - len(keep)
            entry["items"] = keep
    wikidata_lookup.save_cache(cache, db_path)
    return n


# ---------------------------------------------------------------- text edits
def _span_tables(conn) -> list[str]:
    """Every table whose char_start/char_end index passages.plain_text, so must follow a correction."""
    return [t for t in ("mentions", "entity_candidates", "text_comments", "analysis_units") if db._existing_columns(conn, t)]


def _anchored(conn) -> list[tuple[str, str]]:
    """Tables whose rows are the researcher's marks: (table, key). When all of a mark's text is deleted
    the mark goes to the trash and is recorded with the edit, so undo brings it back."""
    return [(t, k) for t, k in (("mentions", "mention_id"), ("analysis_units", "unit_id")) if db._existing_columns(conn, t)]


def _loosen_analysis(conn, passage_id: str, start: int, end: int) -> None:
    """Rule proposals nobody has decided on describe the text as it was: they are dropped, and the rules can
    be run again. A unit with nothing of the researcher's on it does not stand in the way of a correction."""
    if not db._existing_columns(conn, "analysis_units"):
        return
    conn.execute("""DELETE FROM analysis_features WHERE decided_at IS NULL AND produced_by<>'you' AND note IS NULL
                    AND unit_id IN (SELECT unit_id FROM analysis_units WHERE passage_id=?)""", (passage_id,))
    conn.execute("""UPDATE analysis_units SET deleted_at=? WHERE passage_id=? AND deleted_at IS NULL AND char_start<? AND char_end>?
                    AND NOT (char_start<=? AND char_end>=?)
                    AND unit_id NOT IN (SELECT unit_id FROM analysis_features WHERE deleted_at IS NULL)
                    AND unit_id NOT IN (SELECT unit_id FROM claim_evidence WHERE unit_id IS NOT NULL AND deleted_at IS NULL)
                    AND unit_id NOT IN (SELECT source_unit_id FROM analysis_links WHERE deleted_at IS NULL UNION SELECT target_unit_id FROM analysis_links WHERE deleted_at IS NULL)""",
                 (db.utc_now(), passage_id, end, start, start, end))


def _remove_marks(conn, passage_id: str, start: int, end: int) -> list[dict]:
    removed = []
    for table, key in _anchored(conn):
        for m in conn.execute(f"SELECT {key} AS id FROM {table} WHERE passage_id=? AND deleted_at IS NULL AND char_start=? AND char_end=?",
                              (passage_id, start, end)).fetchall():
            conn.execute(f"UPDATE {table} SET deleted_at=? WHERE {key}=?", (db.utc_now(), m["id"]))
            db.log_audit(conn, table, str(m["id"]), "soft_deleted", new_value="its text was deleted by a correction")
            removed.append({"table": table, "id": m["id"]})
    return removed


def _restore_marks(conn, edit, text_len: int) -> None:
    keys = dict(_anchored(conn))
    for r in json.loads(edit["removed_marks"] or "[]"):
        if r["table"] in keys:
            conn.execute(f"UPDATE {r['table']} SET deleted_at=NULL, char_start=?, char_end=?, surface_form=? WHERE {keys[r['table']]}=?",
                         (edit["char_start"], edit["char_start"] + text_len, edit["old_text"], r["id"]))
            db.log_audit(conn, r["table"], str(r["id"]), "restored", new_value="its text was restored")


def _shift(conn, passage_id: str, at: int, old_end: int, delta: int, skip_edit: int | None = None) -> None:
    """Move offsets after a change of [at, old_end) that changed the length by delta.
    Spans that contain the change grow or shrink; spans that cut across it are refused earlier."""
    insertion = at == old_end
    for table in _span_tables(conn):
        conn.execute(f"""UPDATE {table} SET char_end=char_end+? WHERE passage_id=? AND char_start<=? AND char_end>=?
                         AND char_start<? AND NOT (? AND char_end=?)""", (delta, passage_id, at, old_end, old_end, insertion, at))
        conn.execute(f"UPDATE {table} SET char_start=char_start+?, char_end=char_end+? WHERE passage_id=? AND char_start>=?",
                     (delta, delta, passage_id, old_end))
    conn.execute("UPDATE text_edits SET char_start=char_start+? WHERE passage_id=? AND char_start>=? AND edit_id<>?",
                 (delta, passage_id, old_end, skip_edit or -1))


def _cutting(conn, passage_id: str, s: int, e: int) -> list[str]:
    """Annotations whose span partly overlaps [s, e) (neither inside nor containing it)."""
    out = []
    for table, _key in _anchored(conn):
        out += conn.execute(f"""SELECT surface_form FROM {table} WHERE passage_id=? AND deleted_at IS NULL
                           AND char_start < ? AND char_end > ? AND NOT (char_start <= ? AND char_end >= ?)
                           AND NOT (char_start >= ? AND char_end <= ?)""", (passage_id, e, s, s, e, s, e)).fetchall()
    return [r["surface_form"][:40] for r in out]


def _replace(conn, passage_id: str, start: int, old: str, new: str, edit_id: int | None = None) -> list[dict]:
    """Change the text and everything anchored to it. Returns the marks that lost all of their text."""
    p = conn.execute("SELECT * FROM passages WHERE passage_id=?", (passage_id,)).fetchone()
    text = p["plain_text"]
    if text[start:start + len(old)] != old:
        raise ValueError("The text has changed at this place; this edit cannot be applied or reversed here.")
    _loosen_analysis(conn, passage_id, start, start + len(old))
    cut = _cutting(conn, passage_id, start, start + len(old))
    if cut:
        raise ValueError("The change cuts across annotation(s): " + ", ".join(cut) + ". Fix those spans first.")
    # spans wholly inside a replaced stretch keep their place only if it still fits
    inside = any(conn.execute(f"""SELECT 1 FROM {table} WHERE passage_id=? AND deleted_at IS NULL AND char_start<char_end
                             AND char_start>=? AND char_end<=? AND NOT (char_start=? AND char_end=?)""",
                          (passage_id, start, start + len(old), start, start + len(old))).fetchone() for table, _k in _anchored(conn))
    if inside and old != new:
        raise ValueError("An annotation lies inside the stretch being replaced. Edit a smaller stretch, or remove the annotation first.")
    conn.execute("""DELETE FROM entity_candidates WHERE passage_id=? AND review_status='pending' AND char_start<? AND char_end>?
                    AND NOT (char_start<=? AND char_end>=?) AND NOT (char_start>=? AND char_end<=?)""",
                 (passage_id, start + len(old), start, start, start + len(old), start, start + len(old)))
    removed = _remove_marks(conn, passage_id, start, start + len(old)) if old and not new else []
    if old and not new:                                        # a suggestion for text that is gone
        conn.execute("DELETE FROM entity_candidates WHERE passage_id=? AND review_status='pending' AND char_start>=? AND char_end<=?",
                     (passage_id, start, start + len(old)))
    delta = len(new) - len(old)
    new_text = text[:start] + new + text[start + len(old):]
    raw = p["text"]
    if raw == text:
        raw = new_text
    elif raw.count(old) == 1:
        raw = raw.replace(old, new)
    # char_start / char_end of a passage index documents.source_text, which a correction never changes
    conn.execute("UPDATE passages SET plain_text=?, text=?, content_hash=? WHERE passage_id=?",
                 (new_text, raw, hashlib.sha256(raw.encode("utf-8")).hexdigest(), passage_id))
    _shift(conn, passage_id, start, start + len(old), delta, edit_id)
    for table, key in _anchored(conn):
        for m in conn.execute(f"SELECT {key} AS id, char_start, char_end FROM {table} WHERE passage_id=? AND char_start<=? AND char_end>=? AND char_start<char_end",
                              (passage_id, start, start + len(new))).fetchall():
            conn.execute(f"UPDATE {table} SET surface_form=? WHERE {key}=?", (new_text[m["char_start"]:m["char_end"]], m["id"]))
    # a comment whose words were deleted keeps them as its quotation
    conn.execute("UPDATE text_comments SET quoted=substr(?, char_start+1, char_end-char_start) WHERE passage_id=? AND char_start<=? AND char_end>=? AND char_start<char_end",
                 (new_text, passage_id, start, start + len(new)))
    conn.execute("DELETE FROM passage_search WHERE passage_id=?", (passage_id,))
    conn.execute("INSERT INTO passage_search (passage_id, doc_id, plain_text) VALUES (?, ?, ?)", (passage_id, p["doc_id"], search_form.search_form(new_text)))
    return removed


def minimal_change(old: str, new: str) -> tuple[int, str, str]:
    """The smallest (start, removed, inserted) turning old into new: a paragraph edit becomes one precise change."""
    a = 0
    while a < min(len(old), len(new)) and old[a] == new[a]:
        a += 1
    b = 0
    while b < min(len(old), len(new)) - a and old[-1 - b] == new[-1 - b]:
        b += 1
    return a, old[a:len(old) - b], new[a:len(new) - b]


def edit_text(conn, passage_id: str, start: int, old: str, new: str, *, kind: str, reason: str, batch_id: str | None = None) -> int:
    ensure_tables(conn)
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("Give the reason for this change.")
    if kind not in EDIT_KINDS:
        raise ValueError("Unknown kind of change.")
    if old == new:
        raise ValueError("Nothing changes.")
    doc_id = conn.execute("SELECT doc_id FROM passages WHERE passage_id=?", (passage_id,)).fetchone()["doc_id"]
    removed = _replace(conn, passage_id, start, old, new)
    cur = conn.execute("""INSERT INTO text_edits (batch_id, doc_id, passage_id, char_start, old_text, new_text, kind, reason, created_at, removed_marks)
                          VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (batch_id, doc_id, passage_id, start, old, new, kind, reason, db.utc_now(),
                                                                     json.dumps(removed) if removed else None))
    db.log_audit(conn, "text_edits", str(cur.lastrowid), "created", old, new)
    return cur.lastrowid


def edit_passage(conn, passage_id: str, new_text: str, *, kind: str, reason: str) -> int:
    old_text = conn.execute("SELECT plain_text FROM passages WHERE passage_id=?", (passage_id,)).fetchone()["plain_text"]
    start, removed, inserted = minimal_change(old_text, new_text)
    return edit_text(conn, passage_id, start, removed, inserted, kind=kind, reason=reason)


def find_word(conn, find: str, doc_id: str | None = None, corpus_id: int | None = None, whole_word: bool = True) -> list[dict]:
    """Occurrences of `find` in one document, or in every document of a corpus."""
    if not find:
        return []
    if doc_id:
        rows = conn.execute("SELECT passage_id, doc_id, plain_text FROM passages WHERE doc_id=? ORDER BY sequence", (doc_id,))
    else:
        rows = conn.execute("""SELECT p.passage_id, p.doc_id, p.plain_text FROM passages p JOIN documents d ON d.doc_id=p.doc_id
                               WHERE d.deleted_at IS NULL AND (? IS NULL OR d.corpus_id=?) ORDER BY p.doc_id, p.sequence""", (corpus_id, corpus_id))
    out = []
    for p in rows:
        text = p["plain_text"] or ""
        for i, e in search_form.find_all(text, find):
            if not whole_word or (_bounded(text, i, e)):
                out.append({"passage_id": p["passage_id"], "doc_id": p["doc_id"], "start": i, "end": e, "found": text[i:e],
                            "context": text[max(0, i - 35):i] + "【" + text[i:e] + "】" + text[e:e + 35]})
    return out


def replace_all(conn, hits: list[dict], find: str, replace: str, *, kind: str, reason: str) -> tuple[str, int, list[str]]:
    """Apply one reasoned edit per hit, grouped in a batch so it can be undone together.
    Hits are applied from the end of each passage backwards so earlier offsets stay valid."""
    if not (reason or "").strip():
        raise ValueError("Give the reason for this change.")
    batch = uuid.uuid4().hex[:12]
    done, problems = 0, []
    for h in sorted(hits, key=lambda h: (h["passage_id"], -h["start"])):
        try:
            edit_text(conn, h["passage_id"], h["start"], h.get("found") or find, replace, kind=kind, reason=reason, batch_id=batch)
            done += 1
        except ValueError as exc:
            problems.append(f"{h['passage_id']}@{h['start']}: {exc}")
    return batch, done, problems


def edits(conn, doc_id: str | None = None, limit: int = 500) -> list[dict]:
    ensure_tables(conn)
    return [dict(r) for r in conn.execute("""SELECT e.*, d.title FROM text_edits e LEFT JOIN documents d ON d.doc_id=e.doc_id
        WHERE (? IS NULL OR e.doc_id=?) ORDER BY e.edit_id DESC LIMIT ?""", (doc_id, doc_id, limit))]


def undo_edit(conn, edit_id: int) -> None:
    ensure_tables(conn)
    e = conn.execute("SELECT * FROM text_edits WHERE edit_id=?", (edit_id,)).fetchone()
    if e is None or e["undone_at"]:
        raise ValueError("Nothing to undo.")
    _replace(conn, e["passage_id"], e["char_start"], e["new_text"], e["old_text"], edit_id)
    _restore_marks(conn, e, len(e["old_text"]))
    conn.execute("UPDATE text_edits SET undone_at=? WHERE edit_id=?", (db.utc_now(), edit_id))
    db.log_audit(conn, "text_edits", str(edit_id), "undone", e["new_text"], e["old_text"])


def redo_edit(conn, edit_id: int) -> None:
    ensure_tables(conn)
    e = conn.execute("SELECT * FROM text_edits WHERE edit_id=?", (edit_id,)).fetchone()
    if e is None or not e["undone_at"]:
        raise ValueError("Nothing to redo.")
    removed = _replace(conn, e["passage_id"], e["char_start"], e["old_text"], e["new_text"], edit_id)
    conn.execute("UPDATE text_edits SET undone_at=NULL, removed_marks=? WHERE edit_id=?", (json.dumps(removed) if removed else None, edit_id))
    db.log_audit(conn, "text_edits", str(edit_id), "redone", e["old_text"], e["new_text"])


def undo_batch(conn, batch_id: str) -> int:
    rows = conn.execute("SELECT edit_id FROM text_edits WHERE batch_id=? AND undone_at IS NULL ORDER BY passage_id, char_start",
                        (batch_id,)).fetchall()
    for r in rows:
        undo_edit(conn, r["edit_id"])
    return len(rows)


def redo_batch(conn, batch_id: str) -> int:
    rows = conn.execute("SELECT edit_id FROM text_edits WHERE batch_id=? AND undone_at IS NOT NULL ORDER BY passage_id, char_start DESC",
                        (batch_id,)).fetchall()
    for r in rows:
        redo_edit(conn, r["edit_id"])
    return len(rows)


# ---------------------------------------------------------------- comments
def add_comment(conn, passage_id: str, start: int, end: int, body: str, reason: str = "") -> int:
    ensure_tables(conn)
    body = (body or "").strip()
    if not body:
        raise ValueError("Write the comment.")
    p = conn.execute("SELECT doc_id, plain_text FROM passages WHERE passage_id=?", (passage_id,)).fetchone()
    if not (0 <= start < end <= len(p["plain_text"])):
        raise db.OffsetValidationError("Offsets out of bounds.")
    cur = conn.execute("""INSERT INTO text_comments (doc_id, passage_id, char_start, char_end, quoted, body, reason, created_at)
                          VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", (p["doc_id"], passage_id, start, end, p["plain_text"][start:end], body,
                                                               (reason or "").strip() or None, db.utc_now()))
    db.log_audit(conn, "text_comments", str(cur.lastrowid), "created", None, body)
    return cur.lastrowid


def comments(conn, doc_id: str | None = None, include_deleted: bool = False) -> list[dict]:
    ensure_tables(conn)
    return [dict(r) for r in conn.execute(f"""SELECT c.*, d.title FROM text_comments c LEFT JOIN documents d ON d.doc_id=c.doc_id
        WHERE (? IS NULL OR c.doc_id=?) {'' if include_deleted else 'AND c.deleted_at IS NULL'} ORDER BY c.comment_id DESC""",
                                          (doc_id, doc_id))]


def delete_comment(conn, comment_id: int, restore: bool = False) -> None:
    conn.execute("UPDATE text_comments SET deleted_at=? WHERE comment_id=?", (None if restore else db.utc_now(), comment_id))
    db.log_audit(conn, "text_comments", str(comment_id), "restored" if restore else "soft_deleted")


def partial_marks(conn, entity_id: str | None = None, limit: int = 3000) -> list[dict]:
    """Active marks that stop inside a longer word (আম marked in আমি, আমার). For review; nothing is changed here."""
    sql = """SELECT m.mention_id, m.doc_id, m.passage_id, m.char_start, m.char_end, m.surface_form, e.entity_id, e.canonical_name, p.plain_text
             FROM mentions m JOIN entities e ON e.entity_id=m.entity_id AND e.deleted_at IS NULL
             JOIN passages p ON p.passage_id=m.passage_id WHERE m.deleted_at IS NULL
             AND m.char_start IS NOT NULL AND m.char_end IS NOT NULL"""
    args: list = []
    if entity_id:
        sql += " AND m.entity_id=?"
        args.append(entity_id)
    out = []
    for r in conn.execute(sql, args):
        text = r["plain_text"] or ""
        if not name_at(text, r["char_start"], r["char_end"]):
            s0, e0 = r["char_start"], r["char_end"]
            a, b = s0, e0
            while a > 0 and _LETTER.match(text[a - 1]):
                a -= 1
            while b < len(text) and _LETTER.match(text[b]):
                b += 1
            out.append({"mention_id": r["mention_id"], "entity_id": r["entity_id"], "entity": r["canonical_name"], "marked": text[s0:e0],
                        "word": text[a:b], "doc_id": r["doc_id"]})
            if len(out) >= limit:
                break
    return out


def remove_marks(conn, mention_ids: list) -> int:
    for m in mention_ids:
        db.delete_mention(conn, m)
    return len(mention_ids)
