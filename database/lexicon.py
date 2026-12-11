"""Lexicon: researcher-curated word lists per category (birds, fish, plants, places ...).

Recognition uses enabled entries to suggest kinds of things that grammar alone cannot reveal.
Every entry records where it came from (Wikidata with item id and download date, the texts,
an imported file, or manual entry), so a word list is reproducible and citable.
"""
from __future__ import annotations

import csv
import io
import json

from . import db

SOURCES = ("wikidata", "text", "import", "manual")


def ensure_tables(conn) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS lexicon_entries (
        entry_id INTEGER PRIMARY KEY AUTOINCREMENT,
        profile_id INTEGER NOT NULL,
        category_id INTEGER NOT NULL,
        term TEXT NOT NULL,
        variants TEXT,
        scientific_name TEXT,
        wikidata_id TEXT,
        group_label TEXT,
        source TEXT NOT NULL,
        source_detail TEXT,
        enabled INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        UNIQUE(profile_id, category_id, term))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS lexicon_downloads (
        download_id INTEGER PRIMARY KEY AUTOINCREMENT,
        profile_id INTEGER NOT NULL,
        preset TEXT NOT NULL,
        root_ids TEXT,
        query TEXT,
        retrieved_at TEXT NOT NULL,
        rows_received INTEGER,
        rows_saved INTEGER)""")


def add_entries(conn, profile_id, category_id, rows, source, source_detail="") -> tuple[int, int]:
    """rows: dicts with term (+ optional variants, scientific_name, wikidata_id, group_label). Returns (added, skipped)."""
    ensure_tables(conn)
    if source not in SOURCES:
        raise ValueError(f"Unknown source {source!r}")
    added = skipped = 0
    for r in rows:
        term = (r.get("term") or "").strip()
        if not term:
            skipped += 1
            continue
        variants = ", ".join(dict.fromkeys(v.strip() for v in str(r.get("variants") or "").split(",") if v.strip() and v.strip() != term)) or None
        cur = conn.execute("""INSERT OR IGNORE INTO lexicon_entries (profile_id, category_id, term, variants, scientific_name, wikidata_id,
                              group_label, source, source_detail, enabled, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)""",
                           (profile_id, category_id, term, variants, r.get("scientific_name") or None, r.get("wikidata_id") or None,
                            r.get("group_label") or None, source, source_detail or None, db.utc_now()))
        if cur.rowcount:
            added += 1
        else:
            skipped += 1
    db.log_audit(conn, "lexicon_entries", f"{profile_id}:{category_id}", "added", new_value=json.dumps({"source": source, "added": added, "skipped": skipped}))
    return added, skipped


def list_entries(conn, profile_id, category_id=None, search="", source=None, enabled=None, limit=None) -> list[dict]:
    ensure_tables(conn)
    q = """SELECT l.*, c.name AS category_name FROM lexicon_entries l JOIN entity_categories c ON c.category_id = l.category_id
           WHERE l.profile_id = ?"""
    params: list = [profile_id]
    if category_id:
        q += " AND l.category_id = ?"
        params.append(category_id)
    if source:
        q += " AND l.source = ?"
        params.append(source)
    if enabled is not None:
        q += " AND l.enabled = ?"
        params.append(1 if enabled else 0)
    if search.strip():
        q += " AND (l.term LIKE ? OR l.variants LIKE ? OR l.scientific_name LIKE ?)"
        params += [f"%{search.strip()}%"] * 3
    q += " ORDER BY c.name, l.term"
    if limit:
        q += f" LIMIT {int(limit)}"
    return [dict(r) for r in conn.execute(q, params)]


def counts(conn, profile_id) -> list[dict]:
    ensure_tables(conn)
    return [dict(r) for r in conn.execute("""SELECT c.name AS category, l.source, SUM(l.enabled) AS enabled, COUNT(*) AS total
        FROM lexicon_entries l JOIN entity_categories c ON c.category_id = l.category_id WHERE l.profile_id = ?
        GROUP BY c.name, l.source ORDER BY c.name, l.source""", (profile_id,))]


def set_enabled(conn, entry_ids, on: bool) -> int:
    ensure_tables(conn)
    for eid in entry_ids:
        conn.execute("UPDATE lexicon_entries SET enabled = ? WHERE entry_id = ?", (1 if on else 0, eid))
    db.log_audit(conn, "lexicon_entries", ",".join(map(str, entry_ids))[:200], "enabled" if on else "disabled")
    return len(entry_ids)


def delete_entries(conn, entry_ids) -> int:
    ensure_tables(conn)
    n = 0
    for eid in entry_ids:
        n += conn.execute("DELETE FROM lexicon_entries WHERE entry_id = ?", (eid,)).rowcount
    db.log_audit(conn, "lexicon_entries", ",".join(map(str, entry_ids))[:200], "deleted", new_value=str(n))
    return n


def update_entry(conn, entry_id, *, term, variants, category_id, scientific_name) -> None:
    if not term.strip():
        raise ValueError("Term cannot be empty.")
    conn.execute("UPDATE lexicon_entries SET term = ?, variants = ?, category_id = ?, scientific_name = ? WHERE entry_id = ?",
                 (term.strip(), variants.strip() or None, category_id, scientific_name.strip() or None, entry_id))
    db.log_audit(conn, "lexicon_entries", str(entry_id), "updated", new_value=term.strip())


def active_lexicon(conn, profile_id) -> list[dict]:
    """Enabled entries for recognition: [{term, variants, category_id, info}]."""
    ensure_tables(conn)
    return [dict(r) for r in conn.execute("""SELECT term, variants, category_id, scientific_name, wikidata_id, group_label, source
        FROM lexicon_entries WHERE profile_id = ? AND enabled = 1""", (profile_id,))]


def lookup(conn, profile_id, term) -> dict | None:
    ensure_tables(conn)
    r = conn.execute("SELECT * FROM lexicon_entries WHERE profile_id = ? AND enabled = 1 AND (term = ? OR ',' || REPLACE(variants, ', ', ',') || ',' LIKE ?)",
                     (profile_id, term, f"%,{term},%")).fetchone()
    return dict(r) if r else None


def record_download(conn, profile_id, preset, root_ids, query, received, saved) -> None:
    ensure_tables(conn)
    conn.execute("INSERT INTO lexicon_downloads (profile_id, preset, root_ids, query, retrieved_at, rows_received, rows_saved) VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (profile_id, preset, ",".join(root_ids), query, db.utc_now(), received, saved))


def downloads(conn, profile_id) -> list[dict]:
    ensure_tables(conn)
    return [dict(r) for r in conn.execute("SELECT * FROM lexicon_downloads WHERE profile_id = ? ORDER BY download_id DESC", (profile_id,))]


# ---------------------------------------------------------------- files
def parse_import(data: bytes, filename: str) -> list[dict]:
    """CSV with a header (term[, variants, scientific_name, wikidata_id, category]) or plain text, one term per line.
    Wikidata Query Service CSV downloads (item, bn, sci, alt ...) are recognised too."""
    text = data.decode("utf-8-sig")
    if filename.lower().endswith((".csv", ".tsv")):
        dialect = "excel-tab" if filename.lower().endswith(".tsv") else "excel"
        rows = list(csv.DictReader(io.StringIO(text), dialect=dialect))
        out = []
        for r in rows:
            r = {k.strip().lower(): (v or "").strip() for k, v in r.items() if k}
            term = r.get("term") or r.get("bn") or r.get("name") or r.get("label") or ""
            item = r.get("wikidata_id") or r.get("item") or ""
            out.append({"term": term, "variants": r.get("variants") or r.get("alt") or r.get("aliases") or "",
                        "scientific_name": r.get("scientific_name") or r.get("sci") or "",
                        "wikidata_id": item.rsplit("/", 1)[-1] if item else "", "category": r.get("category", "")})
        return [r for r in out if r["term"]]
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            term, _, variants = line.partition(",")
            out.append({"term": term.strip(), "variants": variants.strip()})
    return out


def export_csv(conn, profile_id) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["term", "variants", "category", "scientific_name", "wikidata_id", "group_label", "source", "source_detail", "enabled"])
    for e in list_entries(conn, profile_id):
        w.writerow([e["term"], e["variants"] or "", e["category_name"], e["scientific_name"] or "", e["wikidata_id"] or "",
                    e["group_label"] or "", e["source"], e["source_detail"] or "", e["enabled"]])
    return buf.getvalue()
