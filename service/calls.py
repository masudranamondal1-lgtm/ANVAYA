"""Everything the window can ask for. Each function opens the database, uses the same core as the older pages,
and returns plain data. Offsets are counted in Unicode code points, as everywhere in ANVAYA."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import subprocess
import sys
import threading
from collections import OrderedDict, defaultdict
from functools import wraps
from pathlib import Path

from database import db, entity_ops as ops, lexicon, taxonomy_packs
from modules import analysis as an, claims as cl, corpus_search, corrections as cx, doc_import, methods as mt, parser, spatial, versions
from modules.bengali_nlp import span_editor, variants
from ui import bengali_text, tokens
from utils import app_settings, i18n, search_form, version

REGISTRY: dict = {}
DOWNLOADS: dict = {}
PAGE = 25


def call(fn):
    """Register fn(conn, ...) as a call with a connection of its own; one failure undoes all of it."""
    @wraps(fn)
    def run(**args):
        with db.get_connection() as conn:
            return fn(conn, **args)
    REGISTRY[fn.__name__] = run
    return fn


def plain(fn):
    REGISTRY[fn.__name__] = fn
    return fn


def rows(items) -> list[dict]:
    return [dict(r) for r in items]


def _profile(conn) -> int:
    row = conn.execute("SELECT profile_id FROM taxonomy_profiles WHERE deleted_at IS NULL ORDER BY is_active DESC, profile_id LIMIT 1").fetchone()
    if row is None:
        raise ValueError("There is no taxonomy profile. Make one under Taxonomy.")
    return row[0]


# ================================================================ start and settings
@call
def boot(conn):
    settings = app_settings.load()
    settings["whg_token"] = ""                                 # not needed here, so it does not leave the file
    bn = i18n.catalogue("bn")
    return {"version": version.app_version(), "settings": settings, "themes": tokens.THEMES, "phrases": i18n.phrasebook("bn"),
            "categories_bn": {k[9:]: v for k, v in bn.items() if k.startswith("category.")}, "folder": str(Path(db.DB_PATH).parent),
            "documents": conn.execute("SELECT COUNT(*) FROM documents WHERE deleted_at IS NULL").fetchone()[0]}


@plain
def save_settings(values: dict):
    allowed = {k: v for k, v in values.items() if k in app_settings.DEFAULTS and k != "whg_token"}
    if not app_settings.save(allowed):
        raise ValueError("The settings file could not be written.")
    out = app_settings.load()
    out["whg_token"] = ""
    return out


@plain
def open_folder():
    folder = str(Path(db.DB_PATH).parent)
    if sys.platform == "win32":
        os.startfile(folder)                                     # noqa: S606 - the app's own folder
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", folder])


@plain
def backup():
    return Path(db.create_safe_backup()).name


def replace_database(incoming: Path) -> dict:
    """Use a copy of another ANVAYA database here. The present one is backed up first; the file given is not changed."""
    try:
        source = sqlite3.connect(incoming)
        try:
            tables = {r[0] for r in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"documents", "passages", "entities", "mentions"} <= tables:
                raise ValueError("This is not an ANVAYA database.")
            if source.execute("PRAGMA user_version").fetchone()[0] > db.SCHEMA_VERSION:
                raise ValueError("This database was made by a newer version of ANVAYA.")
            if source.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("This database file is damaged.")
            source.execute("PRAGMA journal_mode = DELETE")
        finally:
            source.close()
        db.init_db(incoming)                                     # upgrade the copy; if that fails nothing here has changed
    except sqlite3.DatabaseError as exc:
        raise ValueError("This is not an ANVAYA database, or it is damaged.") from exc
    finally:
        for p in incoming.parent.glob(incoming.stem + ".backup-*"):
            p.unlink(missing_ok=True)
    kept = Path(db.create_safe_backup()).name
    source, target = sqlite3.connect(incoming), sqlite3.connect(db.DB_PATH, timeout=30)
    try:
        source.backup(target)
    finally:
        source.close()
        target.close()
    db.init_db()
    with db.get_connection() as conn:
        return {"backup": kept, "documents": conn.execute("SELECT COUNT(*) FROM documents WHERE deleted_at IS NULL").fetchone()[0]}


# ================================================================ library and import
@call
def library(conn):
    corpora = rows(conn.execute("""SELECT c.corpus_id, c.project_id, c.name, c.description FROM corpora c JOIN projects p ON p.project_id=c.project_id
                                   WHERE c.deleted_at IS NULL AND p.deleted_at IS NULL ORDER BY c.corpus_id"""))
    docs = rows(conn.execute("""SELECT d.doc_id, d.corpus_id, d.title, d.author, d.language, d.publication_info, d.original_filename, d.import_date,
                                (SELECT COUNT(*) FROM passages p WHERE p.doc_id=d.doc_id) AS passages,
                                (SELECT COUNT(*) FROM mentions m WHERE m.doc_id=d.doc_id AND m.deleted_at IS NULL) AS mentions
                                FROM documents d WHERE d.deleted_at IS NULL ORDER BY LENGTH(d.doc_id), d.doc_id"""))
    live = {c["corpus_id"] for c in corpora}
    return {"projects": [{"project_id": p["project_id"], "name": p["name"], "description": p["description"]} for p in db.list_projects(conn)], "corpora": corpora,
            "documents": [d for d in docs if d["corpus_id"] in live or d["corpus_id"] is None]}


@call
def add_project(conn, name: str, description: str = ""):
    if not name.strip():
        raise ValueError("Give the project a name.")
    if conn.execute("SELECT 1 FROM projects WHERE name=?", (name.strip(),)).fetchone():
        raise ValueError("A project with this name already exists.")
    db.create_project(conn, name.strip(), description.strip())
    pid = conn.execute("SELECT project_id FROM projects WHERE name=?", (name.strip(),)).fetchone()[0]
    if not conn.execute("SELECT 1 FROM corpora WHERE project_id=?", (pid,)).fetchone():
        db.create_corpus(conn, pid, name.strip(), "")
    return pid


@call
def add_corpus(conn, project_id: int, name: str):
    if not name.strip():
        raise ValueError("Give the corpus a name.")
    db.create_corpus(conn, project_id, name.strip(), "")


@call
def save_document(conn, doc_id: str, title: str, author: str = "", language: str = "", publication_info: str = "", corpus_id: int | None = None):
    if not title.strip():
        raise ValueError("The title cannot be empty.")
    db.update_document_metadata(conn, doc_id, title.strip(), author.strip(), language.strip(), publication_info.strip())
    now = db.get_document(conn, doc_id)
    if corpus_id is not None and now["corpus_id"] != corpus_id:
        db.move_document_to_corpus(conn, doc_id, corpus_id)


@call
def trash_document(conn, doc_id: str, restore: bool = False):
    (db.restore_document if restore else db.soft_delete_document)(conn, doc_id)


_waiting: OrderedDict[str, dict] = OrderedDict()              # files read but not yet saved
_waiting_lock = threading.Lock()


def preview_import(data: bytes, name: str, page_headings: bool = False) -> dict:
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    r = doc_import.read(data, name, page_headings=page_headings)
    passages = parser.parse_markdown(r.markdown)
    if not passages:
        raise ValueError("No text was found in this file.")
    with db.get_connection() as conn:
        digest = hashlib.sha256(r.markdown.encode("utf-8")).hexdigest()
        same = conn.execute("SELECT doc_id, title FROM documents WHERE file_hash=?", (digest,)).fetchone()
    key = secrets.token_hex(8)
    with _waiting_lock:
        _waiting[key] = {"text": r.markdown, "passages": passages, "name": name}
        while len(_waiting) > 60:
            _waiting.popitem(last=False)
    return {"key": key, "name": name, "title": parser.guess_title(passages) or name.rsplit(".", 1)[0], "notes": r.notes, "grade": r.grade, "pages": r.pages,
            "passages": len(passages), "preview": [{"heading": p["passage_type"] == "heading", "text": p["plain_text"][:1500]} for p in passages[:40]],
            "already": f"{same['doc_id']} · {same['title']}" if same else None}


@call
def save_import(conn, key: str, title: str, corpus_id: int, author: str = "", language: str = ""):
    with _waiting_lock:
        item = _waiting.get(key)
    if item is None:
        raise ValueError("This file has to be chosen again.")
    doc = db.save_document(conn, title=title.strip() or item["name"], original_filename=item["name"], source_text=item["text"], passages=item["passages"],
                           language=language.strip() or None, author=author.strip() or None, corpus_id=corpus_id)
    with _waiting_lock:
        _waiting.pop(key, None)
    return doc


@plain
def drop_import(key: str):
    with _waiting_lock:
        _waiting.pop(key, None)


# ================================================================ reader
def _pieces(text: str, marks: list[tuple[int, int, str]]) -> list[list]:
    """The text cut wherever a mark begins or ends: [[text, start, [mark keys]], ...]. A cut never falls inside a
    Bengali letter; the exact offsets of a mark are kept separately."""
    shown = []
    for s, e, key in marks:
        if 0 <= s < e <= len(text):
            a, b = bengali_text.display_span(text, s, e)
            shown.append((a, b, key))
    cuts = sorted({0, len(text)} | {x for a, b, _k in shown for x in (a, b)})
    return [[text[a:b], a, [k for s, e, k in shown if s <= a and b <= e]] for a, b in zip(cuts, cuts[1:])]


@call
def reader_page(conn, doc_id: str, page: int = 1, passage_id: str | None = None):
    doc = conn.execute("SELECT doc_id, title, author, corpus_id FROM documents WHERE doc_id=? AND deleted_at IS NULL", (doc_id,)).fetchone()
    if doc is None:
        raise ValueError("This text is no longer here.")
    total = db.count_passages(conn, doc_id)
    pages = max(1, -(-total // PAGE))
    if passage_id:
        before = conn.execute("SELECT COUNT(*) FROM passages WHERE doc_id=? AND sequence < (SELECT sequence FROM passages WHERE passage_id=?)", (doc_id, passage_id)).fetchone()[0]
        page = before // PAGE + 1
    page = min(max(1, page), pages)
    ps = db.get_passages_paginated(conn, doc_id, PAGE, (page - 1) * PAGE)
    ids = json.dumps([p["passage_id"] for p in ps])
    cx.ensure_tables(conn)
    marks: dict[str, list] = defaultdict(list)
    info: dict[str, dict] = {}
    for m in conn.execute("""SELECT m.mention_id, m.passage_id, m.char_start, m.char_end, m.entity_id, e.canonical_name, c.name AS category FROM mentions m
                             JOIN entities e ON e.entity_id=m.entity_id AND e.deleted_at IS NULL LEFT JOIN entity_categories c ON c.category_id=e.category_id
                             WHERE m.deleted_at IS NULL AND m.char_start IS NOT NULL AND m.passage_id IN (SELECT value FROM json_each(?))""", (ids,)):
        marks[m["passage_id"]].append((m["char_start"], m["char_end"], m["mention_id"]))
        info[m["mention_id"]] = {"kind": "entity", "entity_id": m["entity_id"], "name": m["canonical_name"], "category": m["category"],
                                 "colours": [tokens.category_colour(m["category"], t) for t in tokens.THEMES], "place": spatial.is_place(m["category"] or "")}
    whole: dict[str, list] = defaultdict(list)
    for f in conn.execute("""SELECT f.feature_id, f.method_id, f.category, f.value, f.note, u.unit_id, u.level, u.passage_id, u.char_start, u.char_end FROM analysis_features f
                             JOIN analysis_units u ON u.unit_id=f.unit_id AND u.deleted_at IS NULL WHERE f.deleted_at IS NULL AND f.decided_at IS NOT NULL
                             AND f.decision IN ('accepted', 'disputed') AND u.passage_id IN (SELECT value FROM json_each(?))""", (ids,)):
        key = f"F{f['feature_id']}"
        info[key] = {"kind": "analysis", "method_id": f["method_id"], "category": f["category"], "value": f["value"], "level": f["level"], "note": f["note"], "feature_id": f["feature_id"]}
        if f["char_start"] is None:
            whole[f["passage_id"]].append(key)
        else:
            marks[f["passage_id"]].append((f["char_start"], f["char_end"], key))
    for c in conn.execute("""SELECT comment_id, passage_id, char_start, char_end, quoted, body FROM text_comments WHERE deleted_at IS NULL
                             AND passage_id IN (SELECT value FROM json_each(?))""", (ids,)):
        key = f"C{c['comment_id']}"
        info[key] = {"kind": "comment", "body": c["body"], "quoted": c["quoted"], "comment_id": c["comment_id"]}
        if c["char_start"] < c["char_end"]:
            marks[c["passage_id"]].append((c["char_start"], c["char_end"], key))
        else:
            whole[c["passage_id"]].append(key)
    first = ps[0]["sequence"] if ps else 0
    number = conn.execute("SELECT COUNT(*) FROM passages WHERE doc_id=? AND passage_type<>'heading' AND sequence<?", (doc_id, first)).fetchone()[0]
    out = []
    for p in ps:
        if p["passage_type"] != "heading":
            number += 1
        out.append({"id": p["passage_id"], "type": p["passage_type"], "level": p["heading_level"], "number": number if p["passage_type"] != "heading" else None,
                    "text": p["plain_text"], "pieces": _pieces(p["plain_text"] or "", marks[p["passage_id"]]), "whole": whole[p["passage_id"]]})
    return {"doc": dict(doc), "page": page, "pages": pages, "passages": out, "marks": info}


@call
def outline(conn, doc_id: str):
    return rows(conn.execute("""SELECT passage_id, heading_level AS level, plain_text AS text FROM passages WHERE doc_id=? AND passage_type='heading' ORDER BY sequence LIMIT 2000""", (doc_id,)))


def _exact(conn, passage_id: str, start: int, end: int, text: str | None = None) -> str:
    row = conn.execute("SELECT plain_text FROM passages WHERE passage_id=?", (passage_id,)).fetchone()
    if row is None or not 0 <= start < end <= len(row[0]) or (text is not None and row[0][start:end] != text):
        raise ValueError("The text has changed since it was shown. Open the page again.")
    return row[0][start:end]


@call
def selection(conn, doc_id: str, passage_id: str, start: int, end: int, text: str):
    """What can be done with the selected words: ways to shorten them, the entity they may be, the same name elsewhere."""
    surface = _exact(conn, passage_id, start, end, text)
    entities_ = db.get_entities(conn, _profile(conn))
    parts = []
    for label, (a, b) in span_editor.span_options(surface).items():
        match, how = variants.match_entity(label, entities_)
        parts.append({"text": label, "start": start + a, "end": start + b, "match": match, "how": how})
    whole_text = conn.execute("SELECT plain_text FROM passages WHERE passage_id=?", (passage_id,)).fetchone()[0]
    return {"parts": parts, "one_word": (start, end) in an.spans(conn, passage_id, "word"), "passage": whole_text}


@call
def same_name(conn, doc_id: str, text: str, passage_id: str | None = None, start: int | None = None):
    hits = cx.occurrences(conn, doc_id, text)
    return [h for h in hits if not (h["passage_id"] == passage_id and h["start"] == start)][:500]


@call
def annotate(conn, doc_id: str, passage_id: str, start: int, end: int, entity_id: str | None = None, name: str | None = None, category: dict | None = None,
             note: str = "", also: list | None = None):
    surface = _exact(conn, passage_id, start, end)
    if not entity_id:
        profile = _profile(conn)
        entity_id = ops.create_entity(conn, profile, (name or "").strip(), _category(conn, profile, category))
    db.save_mention(conn, entity_id=entity_id, doc_id=doc_id, passage_id=passage_id, surface_form=surface, char_start=start, char_end=end, note=note.strip() or None)
    more = cx.link_occurrences(conn, doc_id, entity_id, surface, also) if also else 0
    return {"entity_id": entity_id, "more": more}


def _category(conn, profile: int, choice: dict | None) -> int:
    if choice and choice.get("id"):
        return int(choice["id"])
    if choice and (choice.get("name") or "").strip():
        return taxonomy_packs.create_category(conn, profile, choice["name"].strip(), None, "Created while annotating")
    raise ValueError("Choose a category.")


@call
def mention(conn, mention_id: str):
    m = conn.execute("""SELECT m.*, p.plain_text, e.canonical_name, c.name AS category FROM mentions m JOIN passages p ON p.passage_id=m.passage_id
                        JOIN entities e ON e.entity_id=m.entity_id LEFT JOIN entity_categories c ON c.category_id=e.category_id
                        WHERE m.mention_id=? AND m.deleted_at IS NULL""", (mention_id,)).fetchone()
    if m is None:
        raise ValueError("This annotation no longer exists.")
    return dict(m) | {"total": conn.execute("SELECT COUNT(*) FROM mentions WHERE entity_id=? AND deleted_at IS NULL", (m["entity_id"],)).fetchone()[0],
                      "place": spatial.is_place(m["category"] or "")}


@call
def change_mention(conn, mention_id: str, entity_id: str | None = None, start: int | None = None, end: int | None = None):
    if entity_id:
        ops.reassign_mention(conn, mention_id, entity_id)
    if start is not None and end is not None:
        cx.set_mention_span(conn, mention_id, start, end)


@call
def remove_mention(conn, mention_id: str, restore: bool = False):
    if restore:
        conn.execute("UPDATE mentions SET deleted_at=NULL WHERE mention_id=?", (mention_id,))
        db.log_audit(conn, "mentions", mention_id, "restored")
    else:
        ops.trash_mention(conn, mention_id)


# ---------------------------------------------------------------- corrections and comments
@call
def find_for_correction(conn, doc_id: str, text: str, scope: str):
    hits = _correction_hits(conn, doc_id, text, scope)
    return {"total": len(hits), "examples": [h["context"] for h in hits[:100]]}


def _correction_hits(conn, doc_id, text, scope):
    corpus = db.get_document(conn, doc_id)["corpus_id"]
    return cx.find_word(conn, text, doc_id=doc_id if scope == "doc" else None, corpus_id=corpus if scope == "corpus" else None)


@call
def correct(conn, doc_id: str, passage_id: str, start: int, end: int, text: str, new: str, kind: str, reason: str, scope: str = "here", expected: int | None = None):
    _exact(conn, passage_id, start, end, text)
    if not reason.strip():
        raise ValueError("Give the reason for the change.")
    if scope == "here":
        cx.edit_text(conn, passage_id, start, text, new, kind=kind, reason=reason)
        return {"done": 1, "problems": []}
    hits = _correction_hits(conn, doc_id, text, scope)
    if expected is not None and len(hits) != expected:
        raise ValueError("The number of places has changed. Look at the list again.")
    _batch, done, problems = cx.replace_all(conn, hits, text, new, kind=kind, reason=reason)
    return {"done": done, "problems": problems}


@call
def edit_paragraph(conn, passage_id: str, old: str, new: str, kind: str, reason: str):
    if not reason.strip():
        raise ValueError("Give the reason for the change.")
    if conn.execute("SELECT plain_text FROM passages WHERE passage_id=?", (passage_id,)).fetchone()[0] != old:
        raise ValueError("The text has changed since it was shown. Open the page again.")
    cx.edit_passage(conn, passage_id, new, kind=kind, reason=reason)


@call
def corrections(conn, doc_id: str):
    cx.ensure_tables(conn)
    return {"edits": [{k: e[k] for k in ("edit_id", "batch_id", "passage_id", "old_text", "new_text", "kind", "reason", "created_at", "undone_at")} for e in cx.edits(conn, doc_id)],
            "comments": [{k: c[k] for k in ("comment_id", "passage_id", "quoted", "body", "reason", "created_at")} for c in cx.comments(conn, doc_id)]}


@call
def undo_correction(conn, edit_id: int | None = None, batch_id: str | None = None, redo: bool = False):
    if batch_id:
        (cx.redo_batch if redo else cx.undo_batch)(conn, batch_id)
    else:
        (cx.redo_edit if redo else cx.undo_edit)(conn, edit_id)


@call
def comment(conn, passage_id: str, start: int, end: int, text: str, body: str):
    _exact(conn, passage_id, start, end, text)
    if not body.strip():
        raise ValueError("Write the comment.")
    return cx.add_comment(conn, passage_id, start, end, body.strip(), "")


@call
def remove_comment(conn, comment_id: int, restore: bool = False):
    cx.ensure_tables(conn)
    cx.delete_comment(conn, comment_id, restore=restore)


# ================================================================ entities and categories
@call
def entities(conn):
    profile = _profile(conn)
    return {"entities": [{"id": e["entity_id"], "name": e["canonical_name"], "category": e["category_name"], "mentions": e["mentions"]} for e in ops.entity_frequency(conn, profile)],
            "categories": [{"id": c["category_id"], "name": c["name"]} for c in db.get_categories(conn, profile)]}


# ================================================================ analysis
def _methods() -> dict:
    return mt.load_all()[0]


def _method(method_id: str) -> dict:
    m = _methods().get(method_id)
    if m is None:
        raise ValueError("This method is no longer here.")
    return m


@plain
def methods():
    ms, notes = mt.load_all()
    return {"methods": list(ms.values()), "notes": notes}


@plain
def add_method(text: str):
    return mt.save_user_method(text)["id"]


@call
def used_values(conn, method_id: str, category: str):
    return [r[0] for r in conn.execute("""SELECT value FROM analysis_features WHERE method_id=? AND category=? AND deleted_at IS NULL
                                          GROUP BY value ORDER BY COUNT(*) DESC, value LIMIT 300""", (method_id, category))]


@call
def units(conn, passage_id: str, level: str):
    return an.spans(conn, passage_id, level)


@call
def mark(conn, doc_id: str, level: str, method_id: str, category: str, value: str, passage_id: str | None = None, start: int | None = None, end: int | None = None, note: str = ""):
    uid = an.get_unit(conn, doc_id=doc_id, level=level, passage_id=passage_id, start=start, end=end)
    return an.add_feature(conn, uid, _method(method_id), category, value, note=note.strip() or None)


@call
def remove_mark(conn, feature_id: int, restore: bool = False):
    if restore:
        conn.execute("UPDATE analysis_features SET deleted_at=NULL WHERE feature_id=?", (feature_id,))
        db.log_audit(conn, "analysis_features", str(feature_id), "restored")
    else:
        an.remove_feature(conn, feature_id)


@call
def text_marks(conn, doc_id: str):
    """Marks on the text as a whole and on its sections."""
    return [_hit(f) for level in ("text", "section") for f in an.features(conn, doc_ids=[doc_id], level=level) if f["decided_at"]]


def _hit(f: dict, width: int = 70) -> dict:
    text, s, e = f.get("plain_text") or "", f.get("char_start"), f.get("char_end")
    if s is None:
        left, middle, right = "", (text[:260] + ("…" if len(text) > 260 else "")) or f.get("title") or "", ""
    else:
        (left, right), middle = search_form.context(text, s, e, width), text[s:e]
    keep = ("feature_id", "unit_id", "doc_id", "passage_id", "title", "level", "method_id", "category", "value", "produced_by", "decision", "reason", "note")
    return {k: f[k] for k in keep if k in f} | {"left": left, "match": middle, "right": right}


@call
def run_rules(conn, method_id: str, doc_id: str):
    return sum(an.run_suggestions(conn, _method(method_id), [doc_id]).values())


@call
def clear_rules(conn, method_id: str, doc_ids: list):
    return an.clear_open_suggestions(conn, method_id, doc_ids)


@call
def suggestions(conn, method_id: str, doc_ids: list, category: str | None = None, value: str | None = None, limit: int = 15):
    counts = rows(conn.execute("""SELECT f.category, f.value, COUNT(*) AS n FROM analysis_features f JOIN analysis_units u ON u.unit_id=f.unit_id AND u.deleted_at IS NULL
                                  WHERE f.method_id=? AND f.decision='open' AND f.deleted_at IS NULL AND u.doc_id IN (SELECT value FROM json_each(?))
                                  GROUP BY f.category, f.value ORDER BY f.category, n DESC""", (method_id, json.dumps(doc_ids))))
    if counts and not any(c["category"] == category and c["value"] == value for c in counts):
        category, value = counts[0]["category"], counts[0]["value"]
    items = an.features(conn, doc_ids=doc_ids, method_id=method_id, category=category, value=value, decisions=("open",), limit=limit) if counts else []
    return {"counts": counts, "category": category, "value": value, "items": [_hit(f) for f in items],
            "accuracy": [r for r in an.rule_accuracy(conn, method_id, doc_ids) if r["checked"]]}


@call
def decide(conn, ids: list, decision: str):
    return an.decide(conn, ids, decision)


@call
def pattern(conn, spec: dict, offset: int = 0, limit: int = 15):
    r = an.pattern(conn, spec)
    return {"total": r["total"], "by_rule": r["by_rule"], "rows": r["rows"], "hits": [_hit(f) for f in r["hits"][offset:offset + limit]]}


@call
def save_pattern(conn, name: str, spec: dict):
    return an.save_pattern(conn, name, spec)


@call
def patterns(conn):
    return an.patterns(conn)


@call
def recount_pattern(conn, pattern_id: int):
    return an.rerun_pattern(conn, pattern_id)


@call
def remove_pattern(conn, pattern_id: int):
    an.delete_pattern(conn, pattern_id)


@call
def draw_sample(conn, name: str, doc_ids: list, level: str, size: int, seed: int):
    if not 1 <= size <= 5000:
        raise ValueError("Choose a size between 1 and 5000.")
    return an.draw_sample(conn, name, doc_ids, level, size, seed)


@call
def samples(conn):
    return [{k: s[k] for k in ("sample_id", "name", "level", "seed", "population")} | {"size": len(s["items"])} for s in an.samples(conn)]


@call
def sample(conn, sample_id: int, method_id: str, category: str):
    s = next((x for x in an.samples(conn) if x["sample_id"] == sample_id), None)
    if s is None:
        raise ValueError("This sample is no longer here.")
    r = an.sample_result(conn, s, method_id, category)
    u = an.unit(conn, r["next"]) if r["next"] else None
    return r | {"unit": _hit(u, 400) | {"start": u["char_start"], "end": u["char_end"]} if u else None}


@call
def compare(conn, first: str, second: str, kind: str, only_changes: bool = True, offset: int = 0, limit: int = 20):
    side = lambda p: {"id": p["passage_id"], "text": p["plain_text"]} if p else None
    if kind == "translation":
        found = versions.align_translation(conn, first, second)
        return {"total": len(found), "counts": {}, "rows": [{"a": side(r["a"]), "b": side(r["b"]), "sentences": r["sentences"], "kind": "", "changes": []} for r in found[offset:offset + limit]]}
    r = versions.compare_editions(conn, first, second)
    found = [x for x in r["rows"] if x["kind"] != "same"] if only_changes else r["rows"]
    return {"total": len(found), "counts": r["counts"], "rows": [{"a": side(x["a"]), "b": side(x["b"]), "kind": x["kind"], "changes": x["changes"]} for x in found[offset:offset + limit]]}


# ================================================================ claims
@call
def claims(conn):
    ls = cl.links(conn)
    return {"claims": [c | {"bare": cl.is_bare(c, ls)} for c in cl.all_claims(conn)], "links": ls}


@call
def claim(conn, claim_id: int):
    out = []
    for e in cl.evidence(conn, claim_id):
        base = {k: e[k] for k in ("evidence_id", "stance", "pattern_id", "count_then", "note", "doc_id", "passage_id", "title", "pattern_name")}
        out.append(base | (_hit(e, 50) if e["unit_id"] else {}) | {"note": e["note"], "gone": bool(e["unit_deleted"] or e["doc_deleted"] or e["pattern_deleted"])})
    return out


@call
def save_claim(conn, **values):
    return cl.save(conn, **values)


@call
def trash_claim(conn, claim_id: int, restore: bool = False):
    cl.delete(conn, claim_id, restore=restore)


@call
def add_evidence(conn, claim_id: int, stance: str, note: str = "", pattern_id: int | None = None, unit: dict | None = None):
    uid = None
    if unit:
        uid = an.get_unit(conn, doc_id=unit["doc_id"], level=unit["level"], passage_id=unit.get("passage_id"), start=unit.get("start"), end=unit.get("end"))
    return cl.add_evidence(conn, claim_id, stance, unit_id=uid, pattern_id=pattern_id, note=note)


@call
def remove_evidence(conn, evidence_id: int, restore: bool = False):
    if restore:
        conn.execute("UPDATE claim_evidence SET deleted_at=NULL WHERE evidence_id=?", (evidence_id,))
    else:
        cl.remove_evidence(conn, evidence_id)


@call
def link_claims(conn, source: int, target: int, relation: str):
    cl.link(conn, source, target, relation)


@call
def unlink_claims(conn, link_id: int):
    cl.unlink(conn, link_id)


@call
def argument(conn, claim_id: int):
    return [{"depth": d, "relation": r, "claim": c, "bare": b} for d, r, c, b in cl.tree(conn, claim_id)]


@call
def check_project(conn):
    found = cl.check_project(conn)
    for f in found:
        if f["kind"] == "quotation" and str(f["id"]).startswith("UNT-"):
            f["place"] = an.find_again(conn, f["id"])
    n = conn.execute("""SELECT (SELECT COUNT(*) FROM mentions WHERE deleted_at IS NULL) + (SELECT COUNT(*) FROM analysis_units WHERE deleted_at IS NULL)""").fetchone()[0]
    return {"checked": n, "found": found[:500]}


@call
def move_unit(conn, unit_id: str, start: int, end: int):
    an.move_unit(conn, unit_id, start, end)


@call
def accept_counts(conn, claim_id: int):
    cl.recount(conn, claim_id)


# ================================================================ search
@call
def search(conn, query: str, mode: str = "start", doc_ids: list | None = None, offset: int = 0, limit: int = 25):
    return corpus_search.search(conn, query, mode=mode, doc_ids=doc_ids, offset=offset, limit=limit)


# ================================================================ annotation: names found by the rules
progress: dict[str, list[int]] = {}


@plain
def recognition_progress(doc_id: str):
    return progress.get(doc_id)


@plain
def find_names(doc_id: str):
    """Look for names in one text with the built-in rules and the researcher's word lists. Nothing leaves the computer."""
    from modules import ai_recognizer
    if doc_id in progress:
        raise ValueError("Names are already being looked for in this text.")
    progress[doc_id] = [0, 1]
    try:
        with db.get_connection() as conn:
            profile = _profile(conn)
            passages = db.get_passages(conn, doc_id)
            cats = {c["name"].lower(): c["category_id"] for c in db.get_categories(conn, profile)}
            known, never, words = db.get_entities(conn, profile), ops.suppressed_forms(conn), lexicon.active_lexicon(conn, profile)
        found = ai_recognizer.recognize_candidates(passages, cats, known, progress_callback=lambda a, b: progress.__setitem__(doc_id, [a, b]),
                                                   rejected_surfaces=never, lexicon=words)
        with db.get_connection() as conn:
            db.clear_pending_candidates(conn, doc_id)
            return db.bulk_save_candidates(conn, found)
    finally:
        progress.pop(doc_id, None)


@call
def names_waiting(conn, doc_id: str, min_confidence: float = 0.7):
    profile = _profile(conn)
    known = db.get_entities(conn, profile)
    names = {e["entity_id"]: e["canonical_name"] for e in known}
    out = []
    for g in ops.pending_groups(conn, doc_id, min_confidence):
        form = g["surface_form"]
        match, _how = variants.match_entity(form, known)
        text = form
        if not match:
            for label, _span in span_editor.span_options(form).items():
                match, _how = variants.match_entity(label, known)
                if match:
                    text = label
                    break
        s = ops.group_samples(conn, doc_id, form, limit=1)
        example = None
        if s:
            left, right = search_form.context(s[0]["plain_text"], s[0]["char_start"], s[0]["char_end"], 55)
            example = {"left": left, "match": form, "right": right, "passage_id": s[0]["passage_id"]}
        out.append({"word": form, "times": g["n"], "confidence": g["confidence"], "category_id": g["category_id"], "match": match, "match_name": names.get(match),
                    "text": text, "parts": list(span_editor.span_options(form)), "example": example})
    hidden = len(ops.pending_groups(conn, doc_id, 0.0)) - len(out)
    return {"words": out, "hidden": hidden, "rejected": [{"word": s["surface_form"], "times": s["rejected"]} for s in ops.decision_summary(conn, doc_id) if s["rejected"]],
            "never": ops.suppressed_forms(conn)}


@call
def name_examples(conn, doc_id: str, word: str):
    out = []
    for s in ops.group_samples(conn, doc_id, word, limit=12):
        left, right = search_form.context(s["plain_text"], s["char_start"], s["char_end"], 80)
        out.append({"left": left, "match": word, "right": right, "passage_id": s["passage_id"]})
    return out


@call
def decide_names(conn, doc_id: str, decisions: list):
    """Apply many decisions together. Each: {word, action: accept|reject|never, text, entity_id | name + category_id}."""
    profile = _profile(conn)
    done = {"linked": 0, "created": 0, "rejected": 0, "left": 0}
    made: dict[tuple, str] = {}
    for d in decisions:
        word = d["word"]
        if d["action"] in ("reject", "never"):
            done["rejected"] += ops.reject_group(conn, doc_id, word, never_again=d["action"] == "never")
            continue
        text = (d.get("text") or word).strip()
        at = word.find(text)
        if at < 0:
            raise ValueError(f"'{text}' is not part of '{word}'.")
        target = d.get("entity_id")
        if not target:
            name = (d.get("name") or text).strip()
            key = (search_form.search_form(name), d.get("category_id"))
            target = made.get(key)
            if not target:
                target = made[key] = ops.create_entity(conn, profile, name, _category(conn, profile, {"id": d.get("category_id")}))
                done["created"] += 1
        linked, left = ops.accept_candidates_by_surface(conn, doc_id, word, target, at, at + len(text), text)
        done["linked"] += linked
        done["left"] += left
    return done


@call
def restore_names(conn, doc_id: str, word: str):
    return ops.restore_rejected(conn, doc_id, word)


@call
def allow_word(conn, word: str):
    ops.unsuppress_form(conn, word)


# ================================================================ relationships
ASSESSMENTS = ("unassessed", "tentative", "supported", "strong", "contested", "rejected")
VERIFICATION = ("unverified", "checked", "corroborated", "contested", "rejected")


@call
def relationships(conn):
    types = {t["name"]: t["directed"] for t in db.get_relationship_types(conn, _profile(conn))}
    return {"relationships": [dict(r) | {"directed": bool(types.get(r["type_name"], 1))} for r in db.list_relationships(conn, scope="all")],
            "types": [{k: t[k] for k in ("type_id", "name", "group_name", "description", "directed")} for t in db.get_relationship_types(conn, _profile(conn))]}


@call
def add_relationship_type(conn, name: str, directed: bool = True, group: str = "General"):
    return taxonomy_packs.create_relationship_type(conn, _profile(conn), name, group or "General", directed)


def _assessment(value: str) -> str:
    if value not in ASSESSMENTS:
        raise ValueError("Unknown assessment.")
    return value


@call
def add_relationship(conn, source: str, target: str, type_id: int, description: str = "", doc_id: str | None = None, assessment: str = "unassessed", passage_id: str | None = None):
    return ops.create_relationship(conn, source, target, type_id, description.strip(), doc_id=doc_id, assessment=_assessment(assessment), evidence_passage_id=passage_id)


@call
def save_relationship(conn, relationship_id: str, source: str, target: str, type_id: int, description: str = "", doc_id: str | None = None, assessment: str = "unassessed"):
    if source == target:
        raise ValueError("A relationship must connect two different entities.")
    other = ops.relationship_exists(conn, source, target, type_id, exclude=relationship_id)
    if other:
        raise ValueError("The same relationship already exists.")
    old = conn.execute("SELECT confidence FROM relationships WHERE relationship_id=?", (relationship_id,)).fetchone()
    db.update_relationship(conn, relationship_id, source, target, type_id, description.strip(), doc_id=doc_id, confidence=old["confidence"] if old else None, research_assessment=_assessment(assessment))


@call
def trash_relationship(conn, relationship_id: str, restore: bool = False):
    (db.restore_relationship if restore else db.soft_delete_relationship)(conn, relationship_id)


@call
def relationship_evidence(conn, relationship_id: str):
    r = conn.execute("SELECT source_entity_id AS s, target_entity_id AS t FROM relationships WHERE relationship_id=?", (relationship_id,)).fetchone()
    ev = rows(db.get_evidence_for_relationship(conn, relationship_id))
    have = {e["source_identifier"] for e in ev}
    return {"evidence": ev, "passages": [p for p in ops.shared_passages(conn, r["s"], r["t"]) if p["passage_id"] not in have]}


@call
def shared_passages(conn, a: str, b: str):
    return ops.shared_passages(conn, a, b)


@call
def add_relationship_evidence(conn, relationship_id: str, passage_id: str | None = None, text: str = "", domain: str = "Literary", title: str = "", author: str = "", year: str = "", pages: str = "", url: str = "", note: str = ""):
    if passage_id:
        p = conn.execute("SELECT * FROM passages WHERE passage_id=?", (passage_id,)).fetchone()
        return db.add_evidence_bundle(conn, relationship_id, "Literary", p["plain_text"], f"Passage {passage_id} ({p['doc_id']})", source_type="passage", source_identifier=passage_id)
    clean = lambda s: s.strip() or None
    return db.add_evidence_bundle(conn, relationship_id, domain, text, "", author=clean(author), source_title=clean(title), publication_year=clean(year), page_reference=clean(pages),
                                  url=clean(url), researcher_note=clean(note))


@call
def verify_evidence(conn, evidence_id: int, status: str):
    if status not in VERIFICATION:
        raise ValueError("Unknown status.")
    db.update_evidence_bundle(conn, evidence_id, verification_status=status)


@call
def remove_relationship_evidence(conn, evidence_id: int, restore: bool = False):
    if restore:
        conn.execute("UPDATE evidence_bundles SET deleted_at=NULL WHERE evidence_id=?", (evidence_id,))
        db.log_audit(conn, "evidence_bundles", str(evidence_id), "restored")
    else:
        db.soft_delete_evidence(conn, evidence_id)


@call
def pairs(conn, doc_id: str | None = None, at_least: int = 2):
    out = ops.cooccurrence_pairs(conn, _profile(conn), doc_id, max(1, at_least), limit=40)
    for p in out:
        p["text"] = conn.execute("SELECT plain_text FROM passages WHERE passage_id=?", (p["sample"],)).fetchone()[0][:300]
    return out


@call
def not_related(conn, a: str, b: str):
    ops.dismiss_cooccurrence(conn, a, b)


# ================================================================ downloads
def _csv(records: list[dict]) -> bytes:
    import csv
    import io
    out = io.StringIO()
    if records:
        w = csv.DictWriter(out, list(records[0]))
        w.writeheader()
        # a cell that a spreadsheet would run as a formula is kept as text
        w.writerows({k: "'" + v if isinstance(v, str) and v[:1] in "=+-@\t" else v for k, v in r.items()} for r in records)
    return out.getvalue().encode("utf-8-sig")


def _file(fn):
    DOWNLOADS[fn.__name__] = lambda q: _with(fn, q)
    return fn


def _with(fn, q):
    with db.get_connection() as conn:
        return fn(conn, **q)


@_file
def search_results(conn, query: str, mode: str = "start", doc_ids: list | None = None):
    return _csv(corpus_search.search(conn, query, mode=mode, doc_ids=doc_ids, limit=None)["hits"]), "anvaya_search.csv", "text/csv"


@_file
def pattern_places(conn, spec: dict):
    keep = ("doc_id", "title", "author", "passage_id", "level", "surface_form", "category", "value", "produced_by", "tool", "decision", "method_id", "method_version", "note")
    return _csv([{k: f[k] for k in keep} for f in an.pattern(conn, spec)["hits"]]), "anvaya_pattern.csv", "text/csv"


@_file
def comparison(conn, first: str, second: str, kind: str):
    r = compare(conn, first, second, kind, only_changes=False, limit=10**9)
    text = lambda p, k: p[k] if p else ""
    return _csv([{"change": x["kind"], "first": text(x["a"], "text"), "second": text(x["b"], "text"), "first_passage": text(x["a"], "id"), "second_passage": text(x["b"], "id")} for x in r["rows"]]), \
        f"anvaya_{first}_{second}.csv", "text/csv"


@_file
def argument_report(conn, claim_id: int, lang: str = "en"):
    tr = lambda s: i18n.tr(s, lang="bn" if lang == "bn" else "en")
    words = {"for": tr("For"), "against": tr("Against"), "context": tr("Context"), "bare": tr("No evidence yet"), "against_if": tr("What would count against it"),
             "supports": tr("Supported by"), "objects": tr("Objection"), "depends": tr("Rests on"), "replies": tr("Reply")}
    return cl.report(conn, claim_id, words).encode("utf-8"), "anvaya_argument.md", "text/markdown"


@_file
def method_file(conn, method_id: str):
    m = {k: v for k, v in _method(method_id).items() if k != "mine"}
    return json.dumps(m, ensure_ascii=False, indent=1).encode("utf-8"), f"{m['id']}.json", "application/json"


@_file
def relationship_table(conn):
    keep = ("relationship_id", "source_name", "type_name", "target_name", "research_assessment", "evidence_count", "doc_id", "description")
    return _csv([{k: r[k] for k in keep} for r in db.list_relationships(conn, scope="all")]), "anvaya_relationships.csv", "text/csv"
