"""Analysis at every level of a text: units, the features given to them, and links between them.

A unit is a stretch of text (word, phrase, clause, sentence, line), a whole passage (paragraph), a
section (its heading stands for it) or a whole text. A feature says something about a unit under a
method. Who produced a feature (you, a rule, a count, a model) and what you decided about it are kept
apart. Positions follow every text correction (modules.corrections).
"""
from __future__ import annotations

import json
import random
from collections import Counter, defaultdict

from database import db
from modules import methods as mt, segment, suggest

SPAN_LEVELS = ("word", "phrase", "clause", "sentence", "line")
WHOLE_LEVELS = ("paragraph", "section", "text")
DECISIONS = ("open", "accepted", "disputed", "rejected")
_CONTEXT = 30


# ---------------------------------------------------------------- units
def get_unit(conn, *, doc_id: str, level: str, passage_id: str | None = None, start: int | None = None, end: int | None = None) -> str:
    """The unit at this place, made if it does not exist yet."""
    if level not in segment.LEVELS:
        raise ValueError(f"Unknown level: {level}")
    if level == "text":
        passage_id = start = end = None
        surface = before = after = ""
    else:
        p = conn.execute("SELECT * FROM passages WHERE passage_id=? AND doc_id=?", (passage_id, doc_id)).fetchone()
        if p is None:
            raise ValueError("Passage not found.")
        text = p["plain_text"]
        if level == "section" and p["passage_type"] != "heading":
            raise ValueError("A section is marked at its heading.")
        if level in WHOLE_LEVELS:
            start = end = None
            surface, before, after = text[:80], "", ""
        else:
            if start is None or end is None or not 0 <= start < end <= len(text) or not text[start:end].strip():
                raise db.OffsetValidationError("Offsets out of bounds.")
            surface, before, after = text[start:end], text[max(0, start - _CONTEXT):start], text[end:end + _CONTEXT]
    # + keeps SQLite on the index of the passage or unit; it would otherwise read through the whole text each time
    row = conn.execute("""SELECT unit_id, deleted_at FROM analysis_units WHERE +doc_id=? AND level=? AND passage_id IS ? AND char_start IS ? AND char_end IS ?
                          ORDER BY deleted_at IS NOT NULL LIMIT 1""", (doc_id, level, passage_id, start, end)).fetchone()
    if row:
        if row["deleted_at"]:
            conn.execute("UPDATE analysis_units SET deleted_at=NULL, surface_form=? WHERE unit_id=?", (surface, row["unit_id"]))
        return row["unit_id"]
    uid = db._new_random_id(conn, "analysis_units", "unit_id", "UNT")
    conn.execute("INSERT INTO analysis_units VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
                 (uid, doc_id, passage_id, level, start, end, surface, before, after, db.utc_now()))
    return uid


def spans(conn, passage_id: str, level: str) -> list[tuple[int, int]]:
    """Where the units of a level stand in a passage, worked out from the text (nothing is saved)."""
    p = conn.execute("SELECT plain_text, text FROM passages WHERE passage_id=?", (passage_id,)).fetchone()
    text = p["plain_text"] or ""
    if level == "word":
        return segment.words(text)
    if level == "sentence":
        return segment.sentences(text)
    if level == "line":
        return segment.lines(text, p["text"])
    if level == "clause":
        out = []
        for s, e in segment.sentences(text):
            out += [(a, b) for a, b, _k, _w in segment.clauses(text, s, e)] or [(s, e)]
        return out
    return []


# ---------------------------------------------------------------- features
def add_feature(conn, unit_id: str, method: dict, category: str, value: str, *, by: str = "you", tool: str | None = None,
                reason: str | None = None, note: str | None = None, version: str | None = None) -> int | None:
    """Give a unit a feature. The same value given twice is one feature: marking what a rule proposed accepts it."""
    c = mt.category(method, category)
    if c is None:
        raise ValueError(f"This method has no category '{category}'.")
    value = " ".join(str(value or "").split())
    if not value:
        raise ValueError("Give a value.")
    if by == "you" and not c.get("free") and value not in [v["key"] for v in c["values"]]:
        raise ValueError(f"'{value}' is not one of the values of this category.")
    old = conn.execute("""SELECT feature_id, decision FROM analysis_features WHERE unit_id=? AND +method_id=? AND +category=? AND +value=? AND deleted_at IS NULL""",
                       (unit_id, method["id"], category, value)).fetchone()
    if old:
        if by == "you":
            decide(conn, [old["feature_id"]], "accepted")
            if note:
                conn.execute("UPDATE analysis_features SET note=? WHERE feature_id=?", (note, old["feature_id"]))
            return old["feature_id"]
        return None
    version = version or mt.remember(conn, method)
    now = db.utc_now()
    decision = "accepted" if by in ("you", "count") else "open"
    cur = conn.execute("""INSERT INTO analysis_features (unit_id, method_id, method_version, category, value, produced_by, tool, reason, decision, note, created_at, decided_at)
                          VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                       (unit_id, method["id"], version, category, value, by, tool, reason, decision, note or None, now, now if by == "you" else None))
    return cur.lastrowid


def decide(conn, feature_ids, decision: str) -> int:
    if decision not in DECISIONS:
        raise ValueError(f"Unknown decision: {decision}")
    n = 0
    for f in feature_ids:
        old = conn.execute("SELECT decision FROM analysis_features WHERE feature_id=?", (f,)).fetchone()
        if old and old[0] != decision:
            conn.execute("UPDATE analysis_features SET decision=?, decided_at=? WHERE feature_id=?", (decision, db.utc_now(), f))
            db.log_audit(conn, "analysis_features", str(f), "decided", old[0], decision)
            n += 1
    return n


def remove_feature(conn, feature_id: int) -> None:
    conn.execute("UPDATE analysis_features SET deleted_at=? WHERE feature_id=?", (db.utc_now(), feature_id))
    db.log_audit(conn, "analysis_features", str(feature_id), "soft_deleted")


_SELECT = """SELECT f.*, u.doc_id, u.passage_id, u.level, u.char_start, u.char_end, u.surface_form, p.plain_text, p.sequence, p.heading_path, d.title, d.author, d.corpus_id
             FROM analysis_features f JOIN analysis_units u ON u.unit_id=f.unit_id AND u.deleted_at IS NULL
             JOIN documents d ON d.doc_id=u.doc_id AND d.deleted_at IS NULL LEFT JOIN passages p ON p.passage_id=u.passage_id
             WHERE f.deleted_at IS NULL"""


def features(conn, *, passage_id: str | None = None, doc_ids: list[str] | None = None, method_id: str | None = None, category: str | None = None,
             value: str | None = None, decisions=("open", "accepted", "disputed"), level: str | None = None, limit: int | None = None, offset: int = 0) -> list[dict]:
    sql, args = _SELECT, []
    for clause, v in (("u.passage_id=?", passage_id), ("f.method_id=?", method_id), ("f.category=?", category), ("f.value=?", value), ("u.level=?", level)):
        if v is not None:
            sql += f" AND {clause}"
            args.append(v)
    if doc_ids is not None:
        sql += f" AND u.doc_id IN (SELECT value FROM json_each(?))"
        args.append(json.dumps(list(doc_ids)))
    if decisions:
        sql += f" AND f.decision IN ({','.join('?' * len(decisions))})"
        args += list(decisions)
    sql += " ORDER BY LENGTH(u.doc_id), u.doc_id, p.sequence, u.char_start, f.feature_id"
    if limit is not None:
        sql += " LIMIT ? OFFSET ?"
        args += [limit, offset]
    return [dict(r) for r in conn.execute(sql, args)]


def run_suggestions(conn, method: dict, doc_ids: list[str], categories: list[str] | None = None) -> dict:
    """Let a method's rules propose features. What you decided before, also a rejection, is never proposed again.
    Counted facts are refreshed; nothing you marked is touched."""
    cats = [c for c in method["categories"] if c.get("suggest") and (categories is None or c["key"] in categories)]
    rules = {c["suggest"] for c in cats}
    keys = {c["key"] for c in cats}
    done = Counter()
    if not cats:
        return dict(done)
    version = mt.remember(conn, method)
    for d in doc_ids:
        known = {(r[0], r[1], r[2], r[3], r[4], r[5]) for r in conn.execute(
            """SELECT u.passage_id, u.level, u.char_start, u.char_end, f.category, f.value FROM analysis_features f JOIN analysis_units u ON u.unit_id=f.unit_id
               WHERE u.doc_id=? AND f.method_id=? AND u.deleted_at IS NULL""", (d, method["id"]))}
        for p in conn.execute("SELECT passage_id, passage_type, plain_text, text FROM passages WHERE doc_id=? ORDER BY sequence", (d,)).fetchall():
            if p["passage_type"] in ("heading", "code_block"):
                continue
            for name in sorted(rules):
                for x in suggest.SUGGESTERS[name](p["plain_text"] or "", p["text"]):
                    key = (p["passage_id"], x["level"], x["start"], x["end"], x["category"], x["value"])
                    if x["category"] not in keys or key in known:
                        continue
                    known.add(key)
                    uid = get_unit(conn, doc_id=d, level=x["level"], passage_id=p["passage_id"], start=x["start"], end=x["end"])
                    by = "count" if name in suggest.COUNTED else "rule"
                    add_feature(conn, uid, method, x["category"], x["value"], by=by, tool=name, reason=x["why"], version=version)
                    done[x["category"]] += 1
    return dict(done)


def clear_open_suggestions(conn, method_id: str, doc_ids: list[str]) -> int:
    """Remove proposals nobody has decided on. Yours, and everything decided, stay."""
    return conn.execute("""DELETE FROM analysis_features WHERE method_id=? AND produced_by<>'you' AND (decision='open' OR produced_by='count') AND decided_at IS NULL
                           AND note IS NULL AND unit_id IN (SELECT unit_id FROM analysis_units WHERE doc_id IN (SELECT value FROM json_each(?)))
                           AND unit_id NOT IN (SELECT unit_id FROM claim_evidence WHERE unit_id IS NOT NULL)""", (method_id, json.dumps(list(doc_ids)))).rowcount


def rule_accuracy(conn, method_id: str | None = None, doc_ids: list[str] | None = None) -> list[dict]:
    """How often each rule was right in what you have checked, with a 95% range (Wilson). The range assumes
    that what you checked is a fair sample; checking only the doubtful ones makes a rule look worse than it is."""
    args = [method_id, method_id, json.dumps(doc_ids) if doc_ids is not None else None]
    rows = conn.execute("""SELECT f.method_id, f.category, f.tool, SUM(f.decision='accepted') AS ok, SUM(f.decision='rejected') AS wrong, COUNT(*) AS n
                           FROM analysis_features f JOIN analysis_units u ON u.unit_id=f.unit_id AND u.deleted_at IS NULL
                           WHERE f.produced_by IN ('rule', 'model') AND f.deleted_at IS NULL AND (? IS NULL OR f.method_id=?)
                           AND (?3 IS NULL OR u.doc_id IN (SELECT value FROM json_each(?3))) GROUP BY f.method_id, f.category, f.tool ORDER BY 1, 2""".replace("? IS NULL OR f.method_id=?", "?1 IS NULL OR f.method_id=?2"), args)
    out = []
    for r in rows:
        checked = r["ok"] + r["wrong"]
        lo, hi = wilson(r["ok"], checked)
        out.append({"method_id": r["method_id"], "category": r["category"], "rule": r["tool"], "proposed": r["n"], "checked": checked, "right": r["ok"],
                    "share": r["ok"] / checked if checked else None, "low": lo, "high": hi})
    return out


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float | None, float | None]:
    if not n:
        return None, None
    p, z2 = k / n, z * z
    mid, half = (p + z2 / (2 * n)) / (1 + z2 / n), z * ((p * (1 - p) / n + z2 / (4 * n * n)) ** 0.5) / (1 + z2 / n)
    return max(0.0, mid - half), min(1.0, mid + half)


# ---------------------------------------------------------------- links between units
def link_units(conn, source: str, target: str, method: dict, relation: str, note: str | None = None) -> int:
    if source == target:
        raise ValueError("A link joins two different units.")
    if relation not in [x["key"] for x in method.get("links") or []]:
        raise ValueError(f"This method has no link '{relation}'.")
    old = conn.execute("SELECT link_id FROM analysis_links WHERE source_unit_id=? AND target_unit_id=? AND method_id=? AND relation=? AND deleted_at IS NULL",
                       (source, target, method["id"], relation)).fetchone()
    if old:
        return old[0]
    mt.remember(conn, method)
    return conn.execute("INSERT INTO analysis_links (source_unit_id, target_unit_id, method_id, relation, note, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                        (source, target, method["id"], relation, note, db.utc_now())).lastrowid


def links(conn, doc_ids: list[str], method_id: str | None = None) -> list[dict]:
    return [dict(r) for r in conn.execute("""
        SELECT l.*, a.surface_form AS source_text, b.surface_form AS target_text, a.passage_id AS source_passage, b.passage_id AS target_passage, a.doc_id
        FROM analysis_links l JOIN analysis_units a ON a.unit_id=l.source_unit_id AND a.deleted_at IS NULL
        JOIN analysis_units b ON b.unit_id=l.target_unit_id AND b.deleted_at IS NULL
        WHERE l.deleted_at IS NULL AND (?1 IS NULL OR l.method_id=?1) AND a.doc_id IN (SELECT value FROM json_each(?2)) ORDER BY l.link_id""",
        (method_id, json.dumps(list(doc_ids))))]


def remove_link(conn, link_id: int) -> None:
    conn.execute("UPDATE analysis_links SET deleted_at=? WHERE link_id=?", (db.utc_now(), link_id))


# ---------------------------------------------------------------- patterns: counting across texts
GROUPS = ("document", "author", "corpus", "section", "value")
BASES = ("words", "sentences")


def _sizes(conn, doc_ids, base: str, group: str) -> dict[str, int]:
    """How much text each group has, so that groups of different size can be compared."""
    out: Counter = Counter()
    for p in conn.execute("""SELECT p.doc_id, p.heading_path, p.plain_text, d.title, d.author, c.name AS corpus FROM passages p JOIN documents d ON d.doc_id=p.doc_id AND d.deleted_at IS NULL
                             LEFT JOIN corpora c ON c.corpus_id=d.corpus_id WHERE p.passage_type NOT IN ('heading', 'code_block') AND p.doc_id IN (SELECT value FROM json_each(?))""",
                          (json.dumps(list(doc_ids)),)):
        out[_group(p, group)] += len(segment.words(p["plain_text"]) if base == "words" else segment.sentences(p["plain_text"]))
    return out


def _group(r, group: str) -> str:
    if group == "document":
        return f"{r['doc_id']} · {r['title']}"
    if group == "author":
        return r["author"] or "—"
    if group == "corpus":
        return r["corpus"] or "—"
    if group == "section":
        return (r["heading_path"] or "").split(" > ")[0] or "—"
    return "all"


def pattern(conn, spec: dict) -> dict:
    """Count a feature. spec: method_id, category, value (None = any), doc_ids, decisions, group, base, and optionally
    `near`: {method_id, category, value}, another feature on a unit that holds or stands inside this one."""
    decisions = tuple(spec.get("decisions") or ("accepted",))
    found = features(conn, doc_ids=spec["doc_ids"], method_id=spec["method_id"], category=spec["category"], value=spec.get("value") or None, decisions=decisions)
    near = spec.get("near")
    if near:
        places = defaultdict(list)
        for f in features(conn, doc_ids=spec["doc_ids"], method_id=near["method_id"], category=near["category"], value=near.get("value") or None, decisions=decisions):
            places[f["passage_id"]].append((f["char_start"], f["char_end"], f["unit_id"]))
        inside = lambda a, b: a[0] is None or b[0] is None or (a[0] <= b[0] and a[1] >= b[1]) or (b[0] <= a[0] and b[1] >= a[1])
        found = [f for f in found if any(inside((f["char_start"], f["char_end"]), x) for x in places[f["passage_id"]])]
    corpus = {r[0]: r[1] for r in conn.execute("SELECT corpus_id, name FROM corpora")}
    group, base = spec.get("group") or "document", spec.get("base") or "words"
    counts: Counter = Counter()
    for f in found:
        counts[f["value"] if group == "value" else _group(f | {"corpus": corpus.get(f["corpus_id"])}, group)] += 1
    sizes = _sizes(conn, spec["doc_ids"], base, "all" if group == "value" else group)
    rows = []
    for g in (counts if group == "value" else sizes):
        size = sizes["all"] if group == "value" else sizes[g]
        rows.append({"group": g, "count": counts[g], "size": size, "rate": 1000 * counts[g] / size if size else 0.0})
    rows.sort(key=lambda r: -r["rate"])
    return {"total": len(found), "rows": rows, "hits": found, "by_rule": sum(f["produced_by"] in ("rule", "model") and f["decided_at"] is None for f in found)}


def save_pattern(conn, name: str, spec: dict, project_id: int | None = None) -> int:
    if not (name or "").strip():
        raise ValueError("Give the pattern a name.")
    n = pattern(conn, spec)["total"]
    return conn.execute("INSERT INTO analysis_patterns (project_id, name, spec_json, result_count, result_at, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                        (project_id, name.strip(), json.dumps(spec, ensure_ascii=False), n, db.utc_now(), db.utc_now())).lastrowid


def patterns(conn) -> list[dict]:
    return [dict(r) | {"spec": json.loads(r["spec_json"])} for r in conn.execute("SELECT * FROM analysis_patterns WHERE deleted_at IS NULL ORDER BY pattern_id DESC")]


def rerun_pattern(conn, pattern_id: int, keep: bool = True) -> tuple[int | None, int]:
    """(count at the last run, count now)."""
    r = conn.execute("SELECT * FROM analysis_patterns WHERE pattern_id=?", (pattern_id,)).fetchone()
    now = pattern(conn, json.loads(r["spec_json"]))["total"]
    if keep:
        conn.execute("UPDATE analysis_patterns SET result_count=?, result_at=? WHERE pattern_id=?", (now, db.utc_now(), pattern_id))
    return r["result_count"], now


def delete_pattern(conn, pattern_id: int) -> None:
    conn.execute("UPDATE analysis_patterns SET deleted_at=? WHERE pattern_id=?", (db.utc_now(), pattern_id))


# ---------------------------------------------------------------- samples
def draw_sample(conn, name: str, doc_ids: list[str], level: str, size: int, seed: int) -> int:
    """A random choice of sentences or paragraphs. The same texts, size and seed always give the same sample."""
    if level not in ("sentence", "paragraph"):
        raise ValueError("A sample is made of sentences or paragraphs.")
    pool = []
    for p in conn.execute("""SELECT doc_id, passage_id, plain_text FROM passages WHERE passage_type NOT IN ('heading', 'code_block')
                             AND doc_id IN (SELECT value FROM json_each(?)) ORDER BY LENGTH(doc_id), doc_id, sequence""", (json.dumps(list(doc_ids)),)):
        if level == "paragraph":
            pool.append((p["doc_id"], p["passage_id"], None, None))
        else:
            pool += [(p["doc_id"], p["passage_id"], s, e) for s, e in segment.sentences(p["plain_text"] or "")]
    if not pool:
        raise ValueError("There is no text in this scope.")
    chosen = sorted(random.Random(seed).sample(range(len(pool)), min(size, len(pool))))
    ids = [get_unit(conn, doc_id=d, level=level, passage_id=pid, start=s, end=e) for d, pid, s, e in (pool[i] for i in chosen)]
    return conn.execute("INSERT INTO analysis_samples (name, level, seed, population, items_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                        ((name or "").strip() or f"{level} {seed}", level, seed, len(pool), json.dumps(ids), db.utc_now())).lastrowid


def samples(conn) -> list[dict]:
    return [dict(r) | {"items": json.loads(r["items_json"])} for r in conn.execute("SELECT * FROM analysis_samples WHERE deleted_at IS NULL ORDER BY sample_id DESC")]


def sample_result(conn, sample: dict, method_id: str, category: str) -> dict:
    """What the marked part of a sample shows, with a 95% range for each value and how much is still unmarked."""
    live = {r[0]: r[1] for r in conn.execute("SELECT unit_id, surface_form FROM analysis_units WHERE deleted_at IS NULL AND unit_id IN (SELECT value FROM json_each(?))", (sample["items_json"],))}
    marks = defaultdict(set)
    for r in conn.execute("""SELECT unit_id, value FROM analysis_features WHERE method_id=? AND category=? AND decision='accepted' AND decided_at IS NOT NULL AND deleted_at IS NULL
                             AND unit_id IN (SELECT value FROM json_each(?))""", (method_id, category, sample["items_json"])):
        if r[0] in live:
            marks[r[0]].add(r[1])
    n = len(marks)
    values = Counter(v for vs in marks.values() for v in vs)
    rows = [{"value": v, "count": k, "share": k / n, "low": wilson(k, n)[0], "high": wilson(k, n)[1]} for v, k in values.most_common()]
    return {"size": len(sample["items"]), "marked": n, "missing": len(sample["items"]) - len(live), "population": sample["population"], "rows": rows,
            "next": next((u for u in sample["items"] if u in live and u not in marks), None)}


def find_again(conn, unit_id: str) -> tuple[int, int] | None:
    """Where a unit's exact words now stand, if they moved: the place whose surroundings agree best with
    those recorded. None if the words are gone or two places fit equally well."""
    from utils.search_form import find_all
    u = unit(conn, unit_id)
    text = u["plain_text"] or ""

    def score(s, e):
        before, after = text[max(0, s - _CONTEXT):s], text[e:e + _CONTEXT]
        same = lambda a, b: next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
        return same(before[::-1], u["context_before"][::-1]) + same(after, u["context_after"])
    places = sorted(((score(s, e), s, e) for s, e in find_all(text, u["surface_form"])), reverse=True)
    if not places or (len(places) > 1 and places[0][0] == places[1][0]):
        return None
    return places[0][1:]


def move_unit(conn, unit_id: str, start: int, end: int) -> None:
    u = unit(conn, unit_id)
    text = u["plain_text"]
    conn.execute("UPDATE analysis_units SET char_start=?, char_end=?, surface_form=?, context_before=?, context_after=? WHERE unit_id=?",
                 (start, end, text[start:end], text[max(0, start - _CONTEXT):start], text[end:end + _CONTEXT], unit_id))
    db.log_audit(conn, "analysis_units", unit_id, "moved", f"{u['char_start']}-{u['char_end']}", f"{start}-{end}")


def unit(conn, unit_id: str) -> dict | None:
    r = conn.execute("""SELECT u.*, p.plain_text, p.sequence, p.heading_path, d.title FROM analysis_units u JOIN documents d ON d.doc_id=u.doc_id
                        LEFT JOIN passages p ON p.passage_id=u.passage_id WHERE u.unit_id=?""", (unit_id,)).fetchone()
    return dict(r) if r else None
