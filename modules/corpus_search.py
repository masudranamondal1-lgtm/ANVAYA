"""Search across many texts: every occurrence in its context, with the passage it stands in."""
from __future__ import annotations

import re

from database import db
from utils import search_form

MODES = ("start", "word", "anywhere")
_LETTER = re.compile(r"[\w\u0980-\u09ff\u200c\u200d]")


def _candidates(conn, form: str, mode: str, doc_ids: list[str] | None):
    scope, params = "", []
    if doc_ids is not None:
        conn.execute("CREATE TEMP TABLE IF NOT EXISTS search_scope (doc_id TEXT PRIMARY KEY)")
        conn.execute("DELETE FROM search_scope")
        conn.executemany("INSERT OR IGNORE INTO search_scope VALUES (?)", [(d,) for d in doc_ids])
        scope = " AND p.doc_id IN (SELECT doc_id FROM search_scope)"
    # the word index finds words and beginnings of words; "anywhere" has to read every passage
    if mode == "anywhere" or not re.search(r"[^\W_]", form):
        where, params = "instr(lower(f.plain_text), lower(?)) > 0", [form]
    else:
        where, params = "passage_search MATCH ?", [db._fts_phrase(form) + (" *" if mode == "start" else "")]
    return conn.execute(f"""SELECT p.passage_id, p.doc_id, p.sequence, p.heading_path, p.plain_text, d.title, d.author
                            FROM passage_search f JOIN passages p ON p.passage_id = f.passage_id
                            JOIN documents d ON d.doc_id = p.doc_id AND d.deleted_at IS NULL
                            WHERE {where}{scope} ORDER BY LENGTH(p.doc_id), p.doc_id, p.sequence""", params)


def search(conn, query: str, *, mode: str = "start", doc_ids: list[str] | None = None, offset: int = 0, limit: int | None = 25,
           width: int = 60) -> dict:
    """{total, passages, documents: [(doc_id, title, n)], hits: [...]}: counts cover everything found,
    `hits` only the page asked for. Positions index passages.plain_text."""
    query = " ".join((query or "").split())
    form = search_form.search_form(query)
    out = {"total": 0, "passages": 0, "documents": [], "hits": []}
    if not form:
        return out
    per_doc: dict[str, list] = {}
    for p in _candidates(conn, form, mode, doc_ids):
        text = p["plain_text"] or ""
        found = 0
        for s, e in search_form.find_all(text, query, ignore_case=True):
            if mode != "anywhere" and s > 0 and _LETTER.match(text[s]) and _LETTER.match(text[s - 1]):
                continue
            if mode == "word" and e < len(text) and _LETTER.match(text[e - 1]) and _LETTER.match(text[e]):
                continue
            n = out["total"]
            out["total"] += 1
            found += 1
            if n >= offset and (limit is None or n < offset + limit):
                out["hits"].append({"doc_id": p["doc_id"], "title": p["title"], "author": p["author"] or "", "passage_id": p["passage_id"],
                                    "sequence": p["sequence"], "heading": p["heading_path"], "start": s, "end": e,
                                    "left": ("…" if s > width else "") + text[max(0, s - width):s].replace("\n", " "), "match": text[s:e],
                                    "right": text[e:e + width].replace("\n", " ") + ("…" if e + width < len(text) else "")})
        if found:
            out["passages"] += 1
            per_doc.setdefault(p["doc_id"], [p["doc_id"], p["title"], 0])[2] += found
    out["documents"] = sorted((tuple(v) for v in per_doc.values()), key=lambda v: -v[2])
    return out
