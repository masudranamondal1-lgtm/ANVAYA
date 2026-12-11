"""Data health check and repair for review mistakes.

Finds, and on request repairs:
  1. entities renamed to one of their own wrongly linked forms (restores the original name/aliases/category
     from the audit log);
  2. mass mis-links: an entity carrying >= 3 written forms that share nothing with its names - those
     mentions are unlinked and their suggestions put back in the review queue;
  3. names rejected in bulk: a word rejected >= 5 times as a person/place suggestion, or partly rejected and
     partly accepted/pending, is put back to pending (nothing is deleted; it can be rejected again).

Everything is logged in audit_log. Run from the command line (dry run unless --apply):
    python -m database.repair textencode.db [--apply]
"""
from __future__ import annotations

import json
import sys

from . import db, entity_ops as ops

MASS_MISLINK_FORMS = 3
BULK_REJECT_MIN = 5
NAME_METHODS = ("karaka_person", "karaka_fused_title", "named_place", "named_river", "named_institution", "named_event")


def _original_version(conn, entity_id):
    hist = ops.entity_edit_history(conn, entity_id)
    if not hist:
        return None
    oldest = hist[-1]   # history is newest first
    return {"log_id": oldest["log_id"], **{k: v for k, v in oldest["old"].items() if k in ops.ENTITY_FIELDS}}


def plan(conn) -> dict:
    from modules.bengali_nlp.variants import entity_names, norm, variant_reason
    result = {"renamed": [], "mislinks": [], "rejected": []}
    for e in conn.execute("SELECT entity_id, canonical_name, alt_names FROM entities WHERE deleted_at IS NULL").fetchall():
        original = _original_version(conn, e["entity_id"])
        names_now = entity_names(e)
        names = names_now
        forms = {r[0]: r[1] for r in conn.execute("SELECT surface_form, COUNT(*) FROM mentions WHERE entity_id = ? AND deleted_at IS NULL GROUP BY surface_form", (e["entity_id"],))}
        if original and original.get("canonical_name") and original["canonical_name"] != e["canonical_name"] and e["canonical_name"] in forms:
            names = entity_names({"canonical_name": original["canonical_name"], "alt_names": original.get("alt_names")})
            bad_vs_original = [f for f in forms if not any(norm(f) == norm(n) or variant_reason(f, n) for n in names)]
            if len(bad_vs_original) >= MASS_MISLINK_FORMS:
                result["renamed"].append({"entity_id": e["entity_id"], "now": e["canonical_name"], "original": original["canonical_name"],
                                          "log_id": original["log_id"]})
            else:
                names = names_now
        bad = [f for f in forms if not any(norm(f) == norm(n) or variant_reason(f, n) for n in names)]
        if len(bad) >= MASS_MISLINK_FORMS:
            ids = [r[0] for r in conn.execute(
                f"SELECT mention_id FROM mentions WHERE entity_id = ? AND deleted_at IS NULL AND surface_form IN ({','.join('?' * len(bad))})",
                [e["entity_id"]] + bad)]
            result["mislinks"].append({"entity_id": e["entity_id"], "name": names[0], "forms": sorted(bad), "mention_ids": ids})
    returning = {(m["entity_id"], f) for m in result["mislinks"] for f in m["forms"]}
    returning_forms = {f for _, f in returning}
    for d in conn.execute("SELECT doc_id FROM documents WHERE deleted_at IS NULL").fetchall():
        rows = conn.execute(f"""
            SELECT surface_form, SUM(review_status='rejected') AS rej, SUM(review_status='accepted') AS acc, SUM(review_status='pending') AS pen,
                   SUM(review_status='rejected' AND recognition_method IN ({','.join('?' * len(NAME_METHODS))})) AS rej_names
            FROM entity_candidates WHERE doc_id = ? GROUP BY surface_form HAVING rej > 0""", list(NAME_METHODS) + [d[0]]).fetchall()
        for r in rows:
            if r["rej_names"] >= BULK_REJECT_MIN or (r["rej_names"] and (r["acc"] or r["pen"] or r["surface_form"] in returning_forms)):
                result["rejected"].append({"doc_id": d[0], "surface_form": r["surface_form"], "rejected": r["rej"]})
    suppressed = set(ops.suppressed_forms(conn))
    result["rejected"] = [r for r in result["rejected"] if r["surface_form"] not in suppressed]
    return result


def is_clean(p: dict) -> bool:
    return not (p["renamed"] or p["mislinks"] or p["rejected"])


def describe(p: dict) -> list[str]:
    lines = []
    for r in p["renamed"]:
        lines.append(f"Restore the name of {r['entity_id']}: '{r['now']}' -> '{r['original']}' (it was renamed after wrong links)")
    for m in p["mislinks"]:
        lines.append(f"Return {len(m['mention_ids'])} wrongly linked mention(s) of {m['entity_id']} ({m['name']}) to the review queue: "
                     + ", ".join(m["forms"][:15]) + (" …" if len(m["forms"]) > 15 else ""))
    by_doc = {}
    for r in p["rejected"]:
        by_doc.setdefault(r["doc_id"], []).append(r)
    for doc, rs in by_doc.items():
        lines.append(f"{doc}: put {sum(x['rejected'] for x in rs)} rejected suggestion(s) of {len(rs)} word(s) back to pending: "
                     + ", ".join(f"{x['surface_form']}×{x['rejected']}" for x in sorted(rs, key=lambda x: -x['rejected'])[:15]))
    return lines


def apply(conn, p: dict) -> dict:
    done = {"renamed": 0, "returned": 0, "restored": 0}
    for r in p["renamed"]:
        ops.restore_entity_version(conn, r["entity_id"], r["log_id"])
        done["renamed"] += 1
    for m in p["mislinks"]:
        done["returned"] += ops.return_mentions_to_review(conn, m["mention_ids"])
    for r in p["rejected"]:
        done["restored"] += ops.restore_rejected(conn, r["doc_id"], r["surface_form"])
    db.log_audit(conn, "repair", "review_mistakes", "applied", new_value=json.dumps(done))
    return done


def main(argv) -> int:
    if not argv:
        print(__doc__)
        return 2
    path, do_apply = argv[0], "--apply" in argv
    with db.get_connection(path) as conn:
        p = plan(conn)
        if is_clean(p):
            print("Nothing to repair.")
            return 0
        for line in describe(p):
            print(" -", line)
        if do_apply:
            print("Applied:", apply(conn, p))
        else:
            print("(dry run - nothing changed; add --apply to repair)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
