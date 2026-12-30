"""Claims, their evidence, and the argument they form: observation → pattern → claim → thesis."""
from __future__ import annotations

import json

from database import db
from modules import analysis

KINDS = ("observation", "claim", "hypothesis", "proposal", "thesis", "question")
VOICES = ("researcher", "author", "narrator", "character", "other")
STANCES = ("for", "against", "context")
RELATIONS = ("supports", "objects", "depends", "replies")


def save(conn, *, statement: str, kind: str = "claim", voice: str = "researcher", voice_name: str | None = None, against_if: str | None = None,
         note: str | None = None, decision: str = "open", project_id: int | None = None, claim_id: int | None = None) -> int:
    statement = " ".join((statement or "").split())
    if not statement:
        raise ValueError("Write the statement.")
    if kind not in KINDS or voice not in VOICES or decision not in analysis.DECISIONS:
        raise ValueError("Unknown kind, voice or decision.")
    clean = lambda x: (x or "").strip() or None
    values = (kind, statement, voice, clean(voice_name), clean(against_if), clean(note), decision)
    if claim_id is None:
        cur = conn.execute("INSERT INTO claims (kind, statement, voice, voice_name, against_if, note, decision, project_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                           values + (project_id, db.utc_now()))
        db.log_audit(conn, "claims", str(cur.lastrowid), "created", new_value=statement)
        return cur.lastrowid
    old = conn.execute("SELECT * FROM claims WHERE claim_id=? AND deleted_at IS NULL", (claim_id,)).fetchone()
    if old is None:
        raise ValueError("Claim not found.")
    conn.execute("UPDATE claims SET kind=?, statement=?, voice=?, voice_name=?, against_if=?, note=?, decision=?, updated_at=? WHERE claim_id=?", values + (db.utc_now(), claim_id))
    db.log_audit(conn, "claims", str(claim_id), "updated", json.dumps(dict(old), ensure_ascii=False), statement)
    return claim_id


def all_claims(conn, project_id: int | None = None) -> list[dict]:
    return [dict(r) for r in conn.execute("""
        SELECT c.*, (SELECT COUNT(*) FROM claim_evidence e WHERE e.claim_id=c.claim_id AND e.stance='for' AND e.deleted_at IS NULL) AS n_for,
               (SELECT COUNT(*) FROM claim_evidence e WHERE e.claim_id=c.claim_id AND e.stance='against' AND e.deleted_at IS NULL) AS n_against
        FROM claims c WHERE c.deleted_at IS NULL AND (?1 IS NULL OR c.project_id=?1 OR c.project_id IS NULL)
        ORDER BY CASE c.kind WHEN 'thesis' THEN 0 WHEN 'question' THEN 1 WHEN 'hypothesis' THEN 2 WHEN 'claim' THEN 3 WHEN 'proposal' THEN 4 ELSE 5 END, c.claim_id""", (project_id,))]


def delete(conn, claim_id: int, restore: bool = False) -> None:
    conn.execute("UPDATE claims SET deleted_at=? WHERE claim_id=?", (None if restore else db.utc_now(), claim_id))
    db.log_audit(conn, "claims", str(claim_id), "restored" if restore else "soft_deleted")


def add_evidence(conn, claim_id: int, stance: str, *, unit_id: str | None = None, pattern_id: int | None = None, note: str | None = None) -> int:
    if stance not in STANCES:
        raise ValueError("Unknown stance.")
    if (unit_id is None) == (pattern_id is None):
        raise ValueError("Evidence is a passage or a saved pattern.")
    old = conn.execute("SELECT evidence_id FROM claim_evidence WHERE claim_id=? AND unit_id IS ? AND pattern_id IS ? AND deleted_at IS NULL", (claim_id, unit_id, pattern_id)).fetchone()
    if old:
        conn.execute("UPDATE claim_evidence SET stance=?, note=COALESCE(?, note) WHERE evidence_id=?", (stance, note, old[0]))
        return old[0]
    count = conn.execute("SELECT result_count FROM analysis_patterns WHERE pattern_id=?", (pattern_id,)).fetchone()[0] if pattern_id is not None else None
    return conn.execute("INSERT INTO claim_evidence (claim_id, stance, unit_id, pattern_id, count_then, note, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (claim_id, stance, unit_id, pattern_id, count, (note or "").strip() or None, db.utc_now())).lastrowid


def evidence(conn, claim_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute("""
        SELECT e.*, u.doc_id, u.passage_id, u.level, u.char_start, u.char_end, u.surface_form, u.deleted_at AS unit_deleted, p.plain_text, d.title,
               d.deleted_at AS doc_deleted, q.name AS pattern_name, q.result_count, q.deleted_at AS pattern_deleted
        FROM claim_evidence e LEFT JOIN analysis_units u ON u.unit_id=e.unit_id LEFT JOIN passages p ON p.passage_id=u.passage_id
        LEFT JOIN documents d ON d.doc_id=u.doc_id LEFT JOIN analysis_patterns q ON q.pattern_id=e.pattern_id
        WHERE e.claim_id=? AND e.deleted_at IS NULL ORDER BY e.stance='context', e.stance='against', e.evidence_id""", (claim_id,))]


def remove_evidence(conn, evidence_id: int) -> None:
    conn.execute("UPDATE claim_evidence SET deleted_at=? WHERE evidence_id=?", (db.utc_now(), evidence_id))


def _reaches(conn, start: int, goal: int) -> bool:
    todo, seen = [start], set()
    while todo:
        c = todo.pop()
        if c == goal:
            return True
        if c in seen:
            continue
        seen.add(c)
        # reading "x rests on y": y supports x, or x depends on y
        todo += [r[0] for r in conn.execute("SELECT source_claim_id FROM claim_links WHERE target_claim_id=? AND relation='supports'", (c,))]
        todo += [r[0] for r in conn.execute("SELECT target_claim_id FROM claim_links WHERE source_claim_id=? AND relation='depends'", (c,))]
    return False


def link(conn, source: int, target: int, relation: str) -> None:
    if relation not in RELATIONS:
        raise ValueError("Unknown relation.")
    if source == target:
        raise ValueError("A claim cannot be linked to itself.")
    if (relation == "supports" and _reaches(conn, source, target)) or (relation == "depends" and _reaches(conn, target, source)):
        raise ValueError("This would make the argument circular: the claim would rest on itself.")
    conn.execute("INSERT OR IGNORE INTO claim_links (source_claim_id, target_claim_id, relation, created_at) VALUES (?, ?, ?, ?)", (source, target, relation, db.utc_now()))


def links(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("""SELECT l.* FROM claim_links l JOIN claims a ON a.claim_id=l.source_claim_id AND a.deleted_at IS NULL
                                             JOIN claims b ON b.claim_id=l.target_claim_id AND b.deleted_at IS NULL ORDER BY l.link_id""")]


def unlink(conn, link_id: int) -> None:
    conn.execute("DELETE FROM claim_links WHERE link_id=?", (link_id,))


def is_bare(claim: dict, all_links: list[dict]) -> bool:
    """No evidence of its own for it, and no other claim under it."""
    return claim["kind"] != "question" and not claim["n_for"] and not any(
        (l["relation"] == "supports" and l["target_claim_id"] == claim["claim_id"]) or (l["relation"] == "depends" and l["source_claim_id"] == claim["claim_id"]) for l in all_links)


def tree(conn, root: int, project_id: int | None = None) -> list[tuple[int, str, dict, bool]]:
    """The argument under a claim, as (depth, relation, claim, bare) from top to bottom."""
    claims_ = {c["claim_id"]: c for c in all_claims(conn, project_id)}
    ls = links(conn)
    out: list = []

    def walk(cid, depth, relation, path):
        if cid not in claims_:
            return
        out.append((depth, relation, claims_[cid], is_bare(claims_[cid], ls)))
        if cid in path:
            return
        for l in ls:
            if l["target_claim_id"] == cid and l["relation"] in ("supports", "objects", "replies"):
                walk(l["source_claim_id"], depth + 1, l["relation"], path | {cid})
            elif l["source_claim_id"] == cid and l["relation"] == "depends":
                walk(l["target_claim_id"], depth + 1, "depends", path | {cid})
    walk(root, 0, "", frozenset())
    return out


def check_project(conn) -> list[dict]:
    """Test every quotation and count again. Each finding: {level: 'fault'|'warning', kind, id, detail, ...}."""
    out = []
    add = lambda level, kind, id_, detail, **more: out.append({"level": level, "kind": kind, "id": id_, "detail": detail, **more})
    for table, key in (("mentions", "mention_id"), ("analysis_units", "unit_id")):
        for r in conn.execute(f"""SELECT m.{key} AS id, m.char_start, m.char_end, m.surface_form, m.passage_id, m.doc_id, p.plain_text FROM {table} m
                                  JOIN passages p ON p.passage_id=m.passage_id JOIN documents d ON d.doc_id=m.doc_id AND d.deleted_at IS NULL
                                  WHERE m.deleted_at IS NULL AND m.char_start IS NOT NULL"""):
            if r["plain_text"][r["char_start"]:r["char_end"]] != r["surface_form"]:
                add("fault", "quotation", r["id"], r["surface_form"][:80], doc_id=r["doc_id"], passage_id=r["passage_id"])
    ls = links(conn)
    for c in all_claims(conn):
        ev = evidence(conn, c["claim_id"])
        for e in ev:
            if e["unit_id"] and (e["unit_deleted"] or e["doc_deleted"]):
                add("fault", "evidence_gone", c["claim_id"], e["surface_form"][:80] or e["title"], claim=c["statement"])
            elif e["pattern_id"] and e["pattern_deleted"]:
                add("fault", "evidence_gone", c["claim_id"], e["pattern_name"], claim=c["statement"])
            elif e["pattern_id"]:
                _last, now = analysis.rerun_pattern(conn, e["pattern_id"], keep=False)
                if now != e["count_then"]:
                    add("fault", "count_changed", c["claim_id"], f"{e['pattern_name']}: {e['count_then']} → {now}", claim=c["statement"])
        if is_bare(c, ls):
            add("warning", "bare", c["claim_id"], c["statement"], claim=c["statement"])
        if c["kind"] == "hypothesis" and not c["against_if"]:
            add("warning", "no_test", c["claim_id"], c["statement"], claim=c["statement"])
        if c["decision"] == "accepted" and c["kind"] in ("claim", "hypothesis", "thesis") and not c["n_against"]:
            add("warning", "one_sided", c["claim_id"], c["statement"], claim=c["statement"])
        if c["decision"] == "accepted":
            weak = [x for x in ls if x["relation"] in ("supports", "depends") and
                    (x["target_claim_id"] if x["relation"] == "supports" else x["source_claim_id"]) == c["claim_id"]]
            for x in weak:
                under = x["source_claim_id"] if x["relation"] == "supports" else x["target_claim_id"]
                r = conn.execute("SELECT statement, decision FROM claims WHERE claim_id=?", (under,)).fetchone()
                if r["decision"] in ("rejected", "disputed"):
                    add("fault", "rests_on_rejected", c["claim_id"], r["statement"], claim=c["statement"])
    return out


def recount(conn, claim_id: int) -> None:
    """Accept today's counts as the evidence for a claim (after looking at what changed)."""
    for e in evidence(conn, claim_id):
        if e["pattern_id"] and not e["pattern_deleted"]:
            _old, now = analysis.rerun_pattern(conn, e["pattern_id"])
            conn.execute("UPDATE claim_evidence SET count_then=? WHERE evidence_id=?", (now, e["evidence_id"]))


def report(conn, root: int, words: dict | None = None) -> str:
    """The argument under a claim as Markdown, with every passage quoted and its place given."""
    w = {"for": "For", "against": "Against", "context": "Context", "bare": "No evidence yet", "against_if": "Would count against it", "supports": "supported by",
         "objects": "objection", "depends": "rests on", "replies": "reply"} | (words or {})
    lines = []
    for depth, relation, c, bare in tree(conn, root):
        lines.append("#" * min(6, depth + 1) + " " + (f"({w[relation]}) " if relation else "") + c["statement"])
        if c["against_if"]:
            lines.append(f"*{w['against_if']}:* {c['against_if']}")
        if bare:
            lines.append(f"**{w['bare']}.**")
        for e in evidence(conn, c["claim_id"]):
            if e["pattern_id"]:
                lines.append(f"- **{w[e['stance']]}:** {e['pattern_name']}: {e['count_then']}" + (f". {e['note']}" if e["note"] else ""))
            else:
                quote = e["surface_form"] if e["char_start"] is not None else (e["plain_text"] or "")[:300]
                lines.append(f"- **{w[e['stance']]}:** “{' '.join(quote.split())}” ({e['title']}, {e['passage_id'] or e['doc_id']})" + (f". {e['note']}" if e["note"] else ""))
        lines.append("")
    return "\n\n".join(x for x in lines if x) + "\n"
