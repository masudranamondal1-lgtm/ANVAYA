"""Bulk import of entities, relationships and places from a light workbook (Excel) or CSV files,
linked to the text of a chosen document, corpus or project.

Layout (the same sheets the app writes with `export_workbook`, so a file can go out and come back):
  Entities       name | category | aliases | description | wikidata_id
  Relationships  source | type | target | description | confidence
  Places         name | latitude | longitude | note

`plan` only reads: it says what would be created, what exists, and what is wrong. `apply` writes, all or
nothing, and links each entity to the unannotated places in the text where its name or an alias stands.
Nothing leaves the computer.
"""
from __future__ import annotations

import csv
import io
import re

from database import db, entity_ops
from modules import corrections, locations
from utils import search_form

COLUMNS = {"entities": ["name", "category", "aliases", "description", "wikidata_id"],
           "relationships": ["source", "type", "target", "description", "confidence"],
           "places": ["name", "latitude", "longitude", "note"]}
SHEETS = {"entities": "Entities", "relationships": "Relationships", "places": "Places"}
_QID = re.compile(r"^Q\d+$", re.I)


def _norm(s) -> str:
    return " ".join(str(s or "").split()).casefold()


_SYNONYMS = {
    "name": ("name", "entity", "label", "canonical_name", "entity_name", "title", "নাম", "উপাদান"),
    "category": ("category", "kind", "class", "entity_type", "entity_category", "শ্রেণি", "বর্গ"),
    "aliases": ("aliases", "alias", "alt_names", "alternative_names", "alternate_names", "variants", "other_names", "উপনাম"),
    "description": ("description", "notes", "note", "comment", "বিবরণ"),
    "wikidata_id": ("wikidata_id", "wikidata", "qid", "wikidata_qid", "wikidata_identifier"),
    "source": ("source", "from", "subject", "source_name", "source_entity", "source_entity_name"),
    "target": ("target", "to", "object", "target_name", "target_entity", "target_entity_name"),
    "type": ("type", "relation", "relationship", "relationship_type", "predicate", "type_name"),
    "confidence": ("confidence", "certainty"),
    "latitude": ("latitude", "lat", "y"),
    "longitude": ("longitude", "lon", "lng", "long", "x"),
}
_CANON = {s: k for k, v in _SYNONYMS.items() for s in v}


def _canon(h) -> str:
    h = _norm(h).replace(" ", "_")
    return _CANON.get(h, h)


def _rows(header, rows):
    head, seen = [], set()
    for h in header:
        c = _canon(h)
        head.append("" if c in seen else c)                     # the first column with a given meaning wins
        seen.add(c)
    for r in rows:
        if any(str(c).strip() for c in r if c is not None):
            yield {h: ("" if v is None else str(v).strip()) for h, v in zip(head, r) if h}


def _kind(head: set) -> str | None:
    if {"source", "target"} <= head:
        return "relationships"
    if {"latitude", "longitude"} <= head:
        return "places"
    return "entities" if "name" in head else None


def _fix(key: str, rows: list[dict]) -> list[dict]:
    if key == "entities":
        for r in rows:
            if "category" not in r and "type" in r:
                r["category"] = r.pop("type")
    if key == "relationships":
        for r in rows:
            c = (r.get("confidence") or "").strip().lower()
            try:
                v = float(c)
                c = "high" if v >= 0.75 else "medium" if v >= 0.4 else "low"
            except ValueError:
                pass
            r["confidence"] = c if c in ("low", "medium", "high") else ""
    return rows


def read_tables(files: list[tuple[str, bytes]]) -> tuple[dict[str, list[dict]], list[str]]:
    """files: (filename, bytes) of .xlsx, .csv or .tsv. Returns rows per kind, and notes about files that were skipped."""
    tables: dict[str, list[dict]] = {k: [] for k in COLUMNS}
    notes: list[str] = []
    for name, data in files:
        low = name.lower()
        if low.endswith(".xlsx"):
            from openpyxl import load_workbook
            wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            for ws in wb.worksheets:
                it = ws.iter_rows(values_only=True)
                header = next(it, None)
                if not header:
                    continue
                key = next((k for k, s in SHEETS.items() if _norm(ws.title) == _norm(s)), None)
                rows = list(_rows(header, it))
                key = key or _kind({h for r in rows[:1] for h in r})
                if key:
                    tables[key] += _fix(key, rows)
                    notes.append(f"{name} · {ws.title}: {len(rows)} rows read as {key} (columns: {', '.join(sorted({h for r in rows[:1] for h in r}))})")
                else:
                    notes.append(f"{name} · {ws.title}: not recognised, skipped")
        elif low.endswith((".csv", ".tsv")):
            text = data.decode("utf-8-sig", errors="replace")
            reader = csv.reader(io.StringIO(text), delimiter="\t" if low.endswith(".tsv") else ",")
            header = next(reader, None) or []
            rows = list(_rows(header, reader))
            key = _kind({_canon(h) for h in header}) or next((k for k in COLUMNS if k in low), None)
            if key:
                tables[key] += _fix(key, rows)
                notes.append(f"{name}: {len(rows)} rows read as {key} (columns: {', '.join(h for h in dict.fromkeys(_canon(h) for h in header) if h)})")
            else:
                notes.append(f"{name}: not recognised, skipped (columns found: {', '.join(header)})")
        else:
            notes.append(f"{name}: only .xlsx, .csv and .tsv are read")
    return tables, notes


# ---------------------------------------------------------------- fast scan of the text
class _Scan:
    """Passages and existing marks of some documents, read once. Finding a name is then a search in memory, not a database query."""
    def __init__(self, conn, doc_ids: list[str]):
        self.docs = {}
        for d in doc_ids:
            taken: dict[str, list[tuple]] = {}
            for m in conn.execute("SELECT passage_id, char_start, char_end FROM mentions WHERE doc_id=? AND deleted_at IS NULL", (d,)):
                taken.setdefault(m["passage_id"], []).append((m["char_start"], m["char_end"]))
            self.docs[d] = ([(p["passage_id"], p["plain_text"] or "") for p in conn.execute("SELECT passage_id, plain_text FROM passages WHERE doc_id=? ORDER BY sequence", (d,))], taken)

    def find(self, doc_id: str, surface: str, claim: bool = False) -> list[dict]:
        surface = (surface or "").strip()
        if not surface:
            return []
        passages, taken = self.docs[doc_id]
        out = []
        for pid, text in passages:
            for i, e in search_form.find_all(text, surface):
                busy = any(s0 is not None and s0 < e and i < e0 for s0, e0 in taken.get(pid, []))
                if corrections.name_at(text, i, e) and not busy:
                    out.append({"passage_id": pid, "start": i, "end": e, "found": text[i:e], "context": text[max(0, i - 40):i] + "【" + text[i:e] + "】" + text[e:e + 40]})
                    if claim:
                        taken.setdefault(pid, []).append((i, e))
        return out


# ---------------------------------------------------------------- plan
def plan(conn, profile_id: int, tables: dict[str, list[dict]], doc_ids: list[str]) -> dict:
    cats = {_norm(c["name"]): c["category_id"] for c in db.get_categories(conn, profile_id)}
    ents = {}
    for e in db.get_entities(conn, profile_id):
        for n in [e["canonical_name"]] + [a for a in re.split(r"[;,|]", e["alt_names"] or "") if a.strip()]:
            ents.setdefault(_norm(n), e["entity_id"])
    types = {_norm(t["name"]): t["type_id"] for t in db.get_relationship_types(conn, profile_id)}
    out = {"entities": [], "relationships": [], "places": [], "problems": [], "links": {}}
    new_names: dict[str, str] = {}                              # normalised name → category label to create
    out["new_categories"] = []

    for i, r in enumerate(tables["entities"], 2):
        name, cat = r.get("name", ""), r.get("category", "")
        if not name:
            out["problems"].append(f"Entities row {i}: no name")
            continue
        if _norm(name) in ents:
            out["entities"].append({**r, "action": "exists", "entity_id": ents[_norm(name)]})
        elif not cat:
            out["problems"].append(f"Entities row {i} ({name}): no category")
        elif r.get("wikidata_id") and not _QID.match(r["wikidata_id"]):
            out["problems"].append(f"Entities row {i} ({name}): '{r['wikidata_id']}' is not a Wikidata id like Q123")
        else:
            if _norm(cat) not in cats and cat not in out["new_categories"]:
                out["new_categories"].append(cat)                # created when you press Import
            out["entities"].append({**r, "action": "create", "category_id": cats.get(_norm(cat))})
            new_names[_norm(name)] = name

    known = lambda n: _norm(n) in ents or _norm(n) in new_names
    for i, r in enumerate(tables["relationships"], 2):
        s, t, o = r.get("source", ""), r.get("type", ""), r.get("target", "")
        bad = [x for x, v in (("source", s), ("type", t), ("target", o)) if not v] + [x for x, v in (("source", s), ("target", o)) if v and not known(v)]
        if bad:
            out["problems"].append(f"Relationships row {i}: " + ", ".join(f"{b} {'missing' if not r.get(b) else repr(r[b]) + ' is not in the entity list'}" for b in bad))
            continue
        if r.get("confidence") and r["confidence"].lower() not in ("low", "medium", "high"):
            out["problems"].append(f"Relationships row {i}: confidence must be low, medium or high")
            continue
        if _norm(s) == _norm(o) or (_norm(s) in ents and ents[_norm(s)] == ents.get(_norm(o))):
            out["problems"].append(f"Relationships row {i}: source and target are the same entity ({s})")
            continue
        dup = False
        if _norm(s) in ents and _norm(o) in ents and _norm(t) in types:
            dup = bool(conn.execute("SELECT 1 FROM relationships WHERE source_entity_id=? AND target_entity_id=? AND type_id=? AND deleted_at IS NULL",
                                    (ents[_norm(s)], ents[_norm(o)], types[_norm(t)])).fetchone())
        out["relationships"].append({**r, "action": "exists" if dup else "create", "new_type": _norm(t) not in types})

    place_cat = next((cats[k] for k in cats if k in ("place", "location", "স্থান")), None)
    for i, r in enumerate(tables["places"], 2):
        name = r.get("name", "")
        try:
            lat, lon = float(r["latitude"]), float(r["longitude"])
            assert -90 <= lat <= 90 and -180 <= lon <= 180
        except (KeyError, ValueError, AssertionError):
            out["problems"].append(f"Places row {i} ({name}): latitude and longitude must be numbers (−90…90, −180…180)")
            continue
        if not known(name) and place_cat is None and "Place" not in out["new_categories"]:
            out["new_categories"].append("Place")
        out["places"].append({**r, "lat": lat, "lon": lon, "action": "create" if not known(name) else "locate",
                              "category_id": place_cat})

    names = {}
    for e in out["entities"]:
        for n in [e.get("name", "")] + re.split(r"[;,|]", e.get("aliases", "")):
            if n.strip():
                names[n.strip()] = e.get("name")
    scan = _Scan(conn, doc_ids)
    for n in dict.fromkeys(sorted(names, key=len, reverse=True)):
        out["links"][n] = sum(len(scan.find(d, n)) for d in doc_ids)
    return out


# ---------------------------------------------------------------- apply
def apply(conn, profile_id: int, pl: dict, doc_ids: list[str]) -> dict:
    conn.execute("PRAGMA busy_timeout = 30000")                # wait up to 30 s if something else is writing
    cats = {_norm(c["name"]): c["category_id"] for c in db.get_categories(conn, profile_id)}
    ids: dict[str, str] = {}
    for e in db.get_entities(conn, profile_id):
        for n in [e["canonical_name"]] + [a for a in re.split(r"[;,|]", e["alt_names"] or "") if a.strip()]:
            ids.setdefault(_norm(n), e["entity_id"])
    done = {"entities": 0, "relationships": 0, "places": 0, "links": 0, "types": 0, "categories": 0}
    from database import taxonomy_packs
    for label in pl.get("new_categories", []):
        cats[_norm(label)] = taxonomy_packs.create_category(conn, profile_id, label)
        done["categories"] += 1
    aliases_of: dict[str, list[str]] = {}

    for r in pl["entities"]:
        alias = [a.strip() for a in re.split(r"[;,|]", r.get("aliases", "")) if a.strip()]
        if r["action"] == "create":
            eid = entity_ops.create_entity(conn, profile_id, r["name"], r["category_id"] or cats[_norm(r["category"])], ", ".join(alias) or None, r.get("description") or None)
            done["entities"] += 1
        else:
            eid = r["entity_id"]
            if alias:
                entity_ops.add_aliases(conn, eid, alias)
            if r.get("description") and not conn.execute("SELECT description FROM entities WHERE entity_id=?", (eid,)).fetchone()[0]:
                entity_ops.update_entity(conn, eid, description=r["description"])
        for n in [r["name"]] + alias:
            ids.setdefault(_norm(n), eid)
        aliases_of[eid] = [r["name"]] + alias
        if r.get("wikidata_id"):
            _set_wikidata(conn, eid, r["wikidata_id"].upper())

    types = {_norm(t["name"]): t["type_id"] for t in db.get_relationship_types(conn, profile_id)}
    for r in pl["relationships"]:
        if r["action"] != "create":
            continue
        if _norm(r["type"]) not in types:
            types[_norm(r["type"])] = db.save_relationship_type(conn, profile_id=profile_id, group_name="Imported", name=r["type"],
                                                                description="", directed=1)
            done["types"] += 1
        db.save_relationship(conn, ids[_norm(r["source"])], ids[_norm(r["target"])], types[_norm(r["type"])], r.get("description") or "",
                             doc_id=doc_ids[0] if len(doc_ids) == 1 else None, confidence=(r.get("confidence") or "").lower() or None)
        done["relationships"] += 1

    for r in pl["places"]:
        if _norm(r["name"]) not in ids:
            eid = entity_ops.create_entity(conn, profile_id, r["name"], r["category_id"] or cats[_norm("Place")], None, r.get("note") or None)
            ids[_norm(r["name"])] = eid
            aliases_of[eid] = [r["name"]]
            done["entities"] += 1
        eid = ids[_norm(r["name"])]
        conn.execute("UPDATE entities SET latitude=?, longitude=? WHERE entity_id=?", (r["lat"], r["lon"], eid))
        locations.add_geometry(conn, eid, locations.point(r["lat"], r["lon"]), role="site", source="Imported file", note=r.get("note") or None)
        done["places"] += 1

    pairs = sorted(((n, e) for e, ns in aliases_of.items() for n in ns), key=lambda p: len(p[0]), reverse=True)
    scan = _Scan(conn, doc_ids)
    for name, eid in pairs:                                   # longest first; spans already marked are not marked twice
        for d in doc_ids:
            done["links"] += corrections.link_occurrences(conn, d, eid, name, scan.find(d, name, claim=True))
    done["batch"] = _record_batch(conn, list(aliases_of), doc_ids)
    return done


def _set_wikidata(conn, entity_id: str, qid: str) -> None:
    db.init_external_authorities(conn)
    auth = conn.execute("SELECT authority_id FROM external_authorities WHERE lower(provider_name) LIKE 'wikidata%' LIMIT 1").fetchone()
    if auth and not conn.execute("SELECT 1 FROM entity_identifiers WHERE entity_id=? AND external_identifier=?", (entity_id, qid)).fetchone():
        db.add_entity_identifier(conn, entity_id, auth[0], qid, f"https://www.wikidata.org/entity/{qid}", None, "accepted")


# ---------------------------------------------------------------- files out
def export_workbook(conn, profile_id: int, template: bool = False) -> bytes:
    """The current data (or a small example) in the layout `read_tables` reads."""
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    ents = db.get_entities(conn, profile_id)
    name_of = {e["entity_id"]: e["canonical_name"] for e in ents}
    data = {"entities": [], "relationships": [], "places": []}
    if template:
        data["entities"] = [["ইছামতী", "River or hydrological feature", "ইছামতীর", "river on the border", "Q1234567"], ["বনগাঁ", "Place", "", "", ""]]
        data["relationships"] = [["ইছামতী", "flows through", "বনগাঁ", "", "medium"]]
        data["places"] = [["বনগাঁ", 23.04, 88.83, "approximate centre"]]
    else:
        cat = {c["category_id"]: c["name"] for c in db.get_categories(conn, profile_id)}
        for e in ents:
            data["entities"].append([e["canonical_name"], cat.get(e["category_id"], ""), e["alt_names"] or "", e["description"] or "", ""])
            if e["latitude"] is not None and e["longitude"] is not None:
                data["places"].append([e["canonical_name"], e["latitude"], e["longitude"], ""])
        for r in conn.execute("""SELECT r.*, t.name AS type_name FROM relationships r JOIN relationship_types t ON t.type_id=r.type_id
                                 WHERE r.deleted_at IS NULL"""):
            if r["source_entity_id"] in name_of and r["target_entity_id"] in name_of:
                data["relationships"].append([name_of[r["source_entity_id"]], r["type_name"], name_of[r["target_entity_id"]],
                                              r["description"] or "", r["confidence"] or ""])
    for kind, sheet in SHEETS.items():
        ws = wb.create_sheet(sheet)
        ws.append(COLUMNS[kind])
        for row in data[kind]:
            ws.append(row)
        ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---- review of what an import brought in (kept in the audit log; no new table) ----
def _record_batch(conn, ids: list[str], doc_ids: list[str]) -> str:
    import json
    from datetime import datetime
    batch = datetime.now().strftime("%Y%m%d-%H%M%S")
    db.log_audit(conn, "bulk_import", batch, "imported", new_value=json.dumps({"entities": ids, "docs": doc_ids}), origin="bulk_import")
    return batch


def batches(conn, limit: int = 10) -> list[dict]:
    """Recent imports, newest first: batch id, when, entity ids, document ids."""
    import json
    out = []
    for r in conn.execute("SELECT record_id, timestamp, new_value FROM audit_log WHERE record_type='bulk_import' ORDER BY log_id DESC LIMIT ?", (limit,)):
        try:
            d = json.loads(r["new_value"])
        except Exception:
            continue
        out.append({"batch": r["record_id"], "when": r["timestamp"], "entities": d.get("entities", []), "docs": d.get("docs", [])})
    return out


def review_rows(conn, batch: dict) -> list[dict]:
    """For each imported entity: category, how many marks it has in the batch's documents, relationships, coordinates."""
    docs = batch["docs"]
    rows = []
    for eid in batch["entities"]:
        e = conn.execute("""SELECT e.canonical_name, e.alt_names, e.latitude, c.name AS category FROM entities e
                            JOIN entity_categories c ON c.category_id = e.category_id WHERE e.entity_id=? AND e.deleted_at IS NULL""", (eid,)).fetchone()
        if not e:
            continue
        marks = conn.execute(f"SELECT COUNT(*) FROM mentions WHERE entity_id=? AND deleted_at IS NULL AND doc_id IN ({','.join('?' * len(docs))})",
                             [eid, *docs]).fetchone()[0] if docs else 0
        rels = conn.execute("SELECT COUNT(*) FROM relationships WHERE deleted_at IS NULL AND (source_entity_id=? OR target_entity_id=?)", (eid, eid)).fetchone()[0]
        rows.append({"entity_id": eid, "name": e["canonical_name"], "aliases": e["alt_names"] or "", "category": e["category"], "marks": marks,
                     "relationships": rels, "has_place": e["latitude"] is not None})
    return rows


def relink(conn, batch: dict, entity_ids: list[str] | None = None) -> int:
    """Mark names (and aliases) again in the batch's documents, only where nothing is marked yet."""
    names: list[tuple[str, str]] = []
    for eid in (entity_ids or batch["entities"]):
        e = conn.execute("SELECT canonical_name, alt_names FROM entities WHERE entity_id=? AND deleted_at IS NULL", (eid,)).fetchone()
        if e:
            names += [(n, eid) for n in [e["canonical_name"]] + [a.strip() for a in re.split(r"[;,|]", e["alt_names"] or "") if a.strip()]]
    total = 0
    scan = _Scan(conn, batch["docs"])
    for name, eid in sorted(names, key=lambda p: len(p[0]), reverse=True):
        for d in batch["docs"]:
            total += corrections.link_occurrences(conn, d, eid, name, scan.find(d, name, claim=True))
    return total
