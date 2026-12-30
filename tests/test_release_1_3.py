"""Release 1.3: one test for each fault found in the December 2026 audit."""
import gzip
import io
import json
import re
import sqlite3
import unicodedata
import zipfile
from pathlib import Path

import numpy as np
import pytest
from lxml import etree

from database import db, entity_ops as ops
from modules import bulk_import, corrections as cx, exporter, parser, rasters
from modules.bengali_nlp.morphology.suffixes import suffix_splits
from utils import safe_zip, search_form as sf

FIXTURES = Path(__file__).resolve().parent / "fixtures"
ROY = "রা\u09df"                                              # রায় with য় as one code point
ROY_NFC = "রা\u09af\u09bc"                                    # the same word, য + nukta


def _doc(c, text, title="t"):
    return db.save_document(c, title=title, original_filename="a.md", source_text=text, passages=parser.parse_markdown(text), corpus_id=1)


@pytest.fixture()
def w(tmp_path):
    path = tmp_path / "textencode.db"
    db.init_db(path)
    with db.get_connection(path) as c:
        prof = db.get_profiles(c)[0]["profile_id"]
        cats = {r["name"]: r["category_id"] for r in db.get_categories(c, prof)}
        a = ops.create_entity(c, prof, "ইছামতী", cats["River or hydrological feature"])
        b = ops.create_entity(c, prof, "বনগাঁ", cats["Material object"])
        doc = _doc(c, "নদী ইছামতী বয়ে যায়।\n\nদ্বিতীয় অনুচ্ছেদ।\n")
        pid = db.get_passages(c, doc)[0]["passage_id"]
        mid = db.save_mention(c, entity_id=a, doc_id=doc, passage_id=pid, surface_form="ইছামতী", char_start=4, char_end=10)
        yield {"c": c, "path": path, "prof": prof, "cats": cats, "a": a, "b": b, "doc": doc, "pid": pid, "mid": mid}


# ------------------------------------------------------------------ identifiers
def test_numbered_ids_continue_past_999(w):
    c = w["c"]
    c.execute("UPDATE documents SET doc_id='DOC-999' WHERE 0")
    c.execute("INSERT INTO documents(doc_id,title,original_filename,file_hash,source_text,import_date) VALUES('DOC-999','a','a','h','x','n')")
    assert [_doc(c, "এক"), _doc(c, "দুই"), _doc(c, "তিন")] == ["DOC-1000", "DOC-1001", "DOC-1002"]
    assert [d["doc_id"] for d in db.list_documents(c)][-4:] == ["DOC-999", "DOC-1000", "DOC-1001", "DOC-1002"]


def test_random_ids_are_retried_and_old_ones_are_kept(w, monkeypatch):
    c = w["c"]
    c.execute("UPDATE mentions SET mention_id='MEN-0A1B2C3D' WHERE mention_id=?", (w["mid"],))     # an ID from an older version

    class Fake:
        def __init__(self, h): self.hex = h
    ids = iter(["a" * 32, "a" * 32, "b" * 32])
    monkeypatch.setattr(db.uuid, "uuid4", lambda: Fake(next(ids)))
    first = db.save_mention(c, entity_id=w["b"], doc_id=w["doc"], passage_id=w["pid"], surface_form="নদী", char_start=0, char_end=3)
    second = db.save_mention(c, entity_id=w["a"], doc_id=w["doc"], passage_id=w["pid"], surface_form="নদী", char_start=0, char_end=3)
    assert (first, second) == ("MEN-" + "A" * 16, "MEN-" + "B" * 16)
    assert c.execute("SELECT 1 FROM mentions WHERE mention_id='MEN-0A1B2C3D'").fetchone()


# ------------------------------------------------------------------ one search form
@pytest.mark.parametrize("stored", [ROY, ROY_NFC])
@pytest.mark.parametrize("typed", [ROY, ROY_NFC])
def test_both_encodings_find_each_other_with_exact_positions(w, stored, typed):
    c = w["c"]
    text = f"শ্রী {stored}ের বাড়ি"
    doc = _doc(c, text)
    (hit,) = cx.find_word(c, typed, doc_id=doc)
    assert text[hit["start"]:hit["end"]] == stored == hit["found"]
    (occ,) = cx.occurrences(c, doc, typed)
    assert cx.link_occurrences(c, doc, w["b"], typed, [occ]) == 1
    batch, done, problems = cx.replace_all(c, [hit], typed, "সেন", kind="typo", reason="x")
    assert (done, problems) == (1, [])
    cx.undo_batch(c, batch)
    assert db.get_passages(c, doc)[0]["plain_text"] == text
    assert len(db.search_passages_fts(c, typed + "ের", doc)) == 1


def test_search_form_positions():
    text = "ক\u09c7\u09beন ব\u09be\u09dc\u09bf র\u200d্যাব উত\u09cd\u200dসব café"
    for word in ("কোন", "বা\u09a1\u09bcি", "উৎসব", "cafe\u0301"):
        ((s, e),) = sf.find_all(text, word)
        assert sf.search_form(text[s:e]) == sf.search_form(word)
    assert sf.find_all("পড\u09bc", "পড") == []                          # পড is not a word inside পড়
    assert sf.search_form(unicodedata.normalize("NFD", "রায়ের কোনো")) == sf.search_form("রায়ের কোনো")
    assert sf.find_all("aAa", "a") == [(0, 1), (2, 3)] and len(sf.find_all("aAa", "a", ignore_case=True)) == 3


def test_suffix_splits_do_not_depend_on_the_encoding():
    one, two = suffix_splits(ROY + "ের"), suffix_splits(ROY_NFC + "ের")
    assert [x[1:] for x in one] == [x[1:] for x in two]
    assert [sf.search_form(x[0]) for x in one] == [x[0] for x in two]
    assert all((ROY + "ের").startswith(x[0]) for x in one)                 # the stem is cut from the word as it is stored


# ------------------------------------------------------------------ corrections
def test_deleting_a_marked_word_trashes_the_mark_and_undo_restores_it(w):
    c = w["c"]
    cid = cx.add_comment(c, w["pid"], 4, 10, "নদীর নাম")
    before = dict(c.execute("SELECT * FROM passages WHERE passage_id=?", (w["pid"],)).fetchone())
    edit = cx.edit_text(c, w["pid"], 4, "ইছামতী", "", kind="other", reason="x")
    assert c.execute("SELECT deleted_at FROM mentions WHERE mention_id=?", (w["mid"],)).fetchone()[0]
    assert [x["quoted"] for x in cx.comments(c)] == ["ইছামতী"]
    assert c.execute("SELECT content_hash FROM passages WHERE passage_id=?", (w["pid"],)).fetchone()[0] != before["content_hash"]
    other = cx.edit_text(c, w["pid"], 0, "নদী", "নদ", kind="typo", reason="x")       # an unrelated change before it
    for _ in range(2):
        cx.undo_edit(c, edit)
        m = c.execute("SELECT * FROM mentions WHERE mention_id=?", (w["mid"],)).fetchone()
        text = db.get_passages(c, w["doc"])[0]["plain_text"]
        assert m["deleted_at"] is None and text[m["char_start"]:m["char_end"]] == m["surface_form"] == "ইছামতী"
        cx.redo_edit(c, edit)
        assert c.execute("SELECT deleted_at FROM mentions WHERE mention_id=?", (w["mid"],)).fetchone()[0]
    cx.undo_edit(c, edit)
    cx.undo_edit(c, other)
    assert dict(c.execute("SELECT * FROM passages WHERE passage_id=?", (w["pid"],)).fetchone()) == before
    assert cx.comments(c)[0]["comment_id"] == cid


def test_corrections_leave_the_offsets_into_the_imported_source(w):
    c = w["c"]
    cx.edit_text(c, w["pid"], 0, "নদী", "একটি নদী", kind="other", reason="x")
    src = db.get_document(c, w["doc"])["source_text"]
    p1, p2 = db.get_passages(c, w["doc"])
    assert src[p1["char_start"]:p1["char_end"]].startswith("নদী ইছামতী") and src[p2["char_start"]:p2["char_end"]] == p2["text"]


def test_ensure_tables_does_not_commit_the_callers_work(tmp_path):
    path = tmp_path / "t.db"
    db.init_db(path)
    with pytest.raises(RuntimeError):
        with db.get_connection(path) as c:
            c.execute("INSERT INTO projects(name, created_at) VALUES('half done', 'n')")
            cx.ensure_tables(c)
            raise RuntimeError
    with db.get_connection(path) as c:
        assert not c.execute("SELECT 1 FROM projects WHERE name='half done'").fetchone()


def test_partial_marks_skips_marks_without_positions(w):
    w["c"].execute("UPDATE mentions SET char_start=NULL, char_end=NULL")
    assert cx.partial_marks(w["c"]) == []


# ------------------------------------------------------------------ entities
def test_merge_moves_locations_and_reports_conflicting_identifiers(w):
    c, a = w["c"], w["a"]
    b = ops.create_entity(c, w["prof"], "ইছামতি", w["cats"]["Place"])
    db.init_external_authorities(c)
    auth = c.execute("SELECT authority_id FROM external_authorities WHERE namespace='wikidata'").fetchone()[0]
    db.add_entity_identifier(c, a, auth, "Q111", "", "")
    db.add_entity_identifier(c, b, auth, "Q222", "", "")
    c.execute("UPDATE entities SET latitude=23.0, longitude=88.8, coordinate_source='survey' WHERE entity_id=?", (b,))
    c.execute("INSERT INTO entity_geometries(entity_id,geometry_type,geometry_json,is_primary,created_at) VALUES(?,'Point','{}',1,'n')", (b,))
    before = {x: dict(c.execute("SELECT * FROM entities WHERE entity_id=?", (x,)).fetchone()) for x in (a, b)}
    (log,) = ops.merge_entities(c, a, [b])
    assert c.execute("SELECT entity_id, is_primary FROM entity_geometries").fetchall()[0][:] == (a, 1)
    assert c.execute("SELECT latitude FROM entities WHERE entity_id=?", (a,)).fetchone()[0] == 23.0
    (conflict,) = ops.identifier_conflicts(c)
    assert conflict["entity_id"] == a and conflict["identifiers"] == "Q111, Q222"
    ops.undo_merge(c, log)
    assert {x: dict(c.execute("SELECT * FROM entities WHERE entity_id=?", (x,)).fetchone()) for x in (a, b)} == before
    assert c.execute("SELECT entity_id FROM entity_geometries").fetchone()[0] == b and ops.identifier_conflicts(c) == []


def test_undoing_a_merge_keeps_names_added_since(w):
    c, a = w["c"], w["a"]
    b = ops.create_entity(c, w["prof"], "ইছামতি", w["cats"]["Place"])
    (log,) = ops.merge_entities(c, a, [b])
    ops.add_aliases(c, a, ["ইচ্ছামতী"])
    ops.undo_merge(c, log)
    assert c.execute("SELECT alt_names FROM entities WHERE entity_id=?", (a,)).fetchone()[0] == "ইচ্ছামতী"


def test_a_relationship_needs_two_entities_everywhere(w):
    c = w["c"]
    t = db.get_relationship_types(c, w["prof"])[0]
    with pytest.raises(ValueError):
        db.save_relationship(c, w["a"], w["a"], t["type_id"], "x")
    plan = bulk_import.plan(c, w["prof"], {"entities": [], "places": [], "relationships": [{"source": "ইছামতী", "target": "ইছামতী", "type": t["name"]}]}, [w["doc"]])
    assert plan["relationships"] == [] and "same entity" in plan["problems"][0]


def test_permanent_deletion_needs_the_trash_and_leaves_a_record(w):
    c, a = w["c"], w["a"]
    db.save_relationship(c, a, w["b"], db.get_relationship_types(c, w["prof"])[0]["type_id"], "x")
    with pytest.raises(ValueError):
        db.permanent_delete_entity(c, a)
    db.soft_delete_entity(c, a)
    assert db.permanent_delete_entity(c, a) == {"mentions": 1, "relationships": 1}
    row = c.execute("SELECT old_value FROM audit_log WHERE record_id=? AND operation='permanently_deleted'", (a,)).fetchone()
    assert json.loads(row[0])["canonical_name"] == "ইছামতী"
    assert c.execute("PRAGMA foreign_key_check").fetchall() == []


# ------------------------------------------------------------------ schema 9
def test_the_common_lookups_use_an_index(w):
    for sql in ("SELECT * FROM mentions WHERE entity_id='x'", "SELECT * FROM mentions WHERE passage_id='x'", "SELECT * FROM mentions WHERE doc_id='x'",
                "SELECT * FROM relationships WHERE target_entity_id='x'", "SELECT * FROM entity_candidates WHERE doc_id='x' AND review_status='pending'"):
        assert "USING INDEX" in w["c"].execute("EXPLAIN QUERY PLAN " + sql).fetchone()[3], sql


@pytest.mark.parametrize("name", ["legacy_v1_0_1", "legacy_v1_0_2", "legacy_v2_0_3", "legacy_v3_0_3_1"])
def test_an_old_database_accepts_a_second_profile_with_the_same_names(tmp_path, name):
    path = tmp_path / "r.db"
    with sqlite3.connect(path) as k:
        k.executescript((FIXTURES / f"{name}.sql").read_text(encoding="utf-8"))
    db.init_db(path)
    with db.get_connection(path) as c:
        c.execute("INSERT INTO taxonomy_profiles(name, created_at) VALUES('second', 'n')")
        pid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
        for table in ("entity_categories", "relationship_types"):
            n = c.execute(f"SELECT name FROM {table} LIMIT 1").fetchone()[0]
            c.execute(f"INSERT INTO {table}(profile_id, name) VALUES(?, ?)", (pid, n))
        assert c.execute("PRAGMA foreign_key_check").fetchall() == [] and c.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_upgrade_from_schema_8_repairs_what_corrections_had_moved(w):
    c = w["c"]
    cx.ensure_tables(c)
    good = [dict(p) for p in db.get_passages(c, w["doc"])]
    c.execute("INSERT INTO text_edits(doc_id,passage_id,char_start,old_text,new_text,kind,reason,created_at) VALUES(?,?,0,'ab','abcde','typo','x','n')", (w["doc"], w["pid"]))
    c.execute("UPDATE passages SET char_end=char_end+3 WHERE passage_id=?", (w["pid"],))
    c.execute("UPDATE passages SET char_start=char_start+3, char_end=char_end+3 WHERE doc_id=? AND sequence>1", (w["doc"],))
    c.execute("UPDATE mentions SET surface_form='', char_start=4, char_end=4")
    c.execute("PRAGMA user_version = 8")
    c.commit()
    assert db.init_db(w["path"]) is not None                               # with a backup
    assert [dict(p) for p in db.get_passages(c, w["doc"])] == good
    assert c.execute("SELECT deleted_at FROM mentions").fetchone()[0]


# ------------------------------------------------------------------ exports and files
@pytest.fixture(scope="module")
def tei_schema():
    with gzip.open(FIXTURES / "tei_all-4.9.0.rng.gz") as f:
        return etree.RelaxNG(etree.parse(f))


def test_tei_is_valid_against_the_tei_schema(w, tei_schema):
    c = w["c"]
    doc = _doc(c, "ভূমিকা।\n\n# এক\n\n## এক দশমিক এক\n\nইছামতী নদী\n\n- তালিকা\n\n> উদ্ধৃতি\n\n# দুই\n\nশেষ", "বই")
    p = next(p for p in db.get_passages(c, doc) if p["plain_text"].startswith("ইছামতী"))
    db.save_mention(c, entity_id=w["a"], doc_id=doc, passage_id=p["passage_id"], surface_form="ইছামতী", char_start=0, char_end=6)
    c.execute("UPDATE entities SET latitude=23.1, longitude=88.8, alt_names='ইছামতি' WHERE entity_id=?", (w["a"],))
    db.init_external_authorities(c)
    for a in c.execute("SELECT authority_id FROM external_authorities").fetchall():
        db.add_entity_identifier(c, w["a"], a[0], f"X{a[0]}", f"https://example.org/{a[0]}", "")
    for t in db.get_relationship_types(c, w["prof"])[-3:]:
        db.save_relationship(c, w["a"], w["b"], t["type_id"], "একটি সম্পর্ক", doc_id=doc)
    c.execute("UPDATE relationship_types SET name='flows through' WHERE name='transforms'")
    c.execute("UPDATE documents SET language='bn', author='লেখক', publication_info='কলকাতা' WHERE doc_id=?", (doc,))
    xml = exporter.generate_tei_xml(c, doc)
    tree = etree.fromstring(xml.encode())
    assert tei_schema.validate(tree), str(tei_schema.error_log)[:1500]
    assert "TextEncode" not in xml


def test_gephi_files_keep_undirected_relationships_undirected(w):
    c = w["c"]
    types = {t["directed"]: t["type_id"] for t in db.get_relationship_types(c, w["prof"])}
    for t in types.values():
        db.save_relationship(c, w["a"], w["b"], t, "x")
    gexf, _n, edges = exporter.generate_gephi_data(c)
    assert sorted(re.findall(rb'<edge [^>]*type="(\w+)"', gexf)) == [b"directed", b"undirected"]
    assert edges.decode("utf-8-sig").splitlines()[0] == "Id,Source,Target,Label,Type"


def test_a_raster_with_many_bands_is_not_turned_round():
    class Page:
        def __init__(self, p): self.planarconfig = p
    shape = lambda s, p=None: rasters._bands_last(np.zeros(s, "uint8"), Page(p) if p else None).shape
    assert shape((256, 256, 600)) == (256, 256, 600) == shape((256, 256, 600), 1)
    assert shape((4, 600, 700)) == (600, 700, 4) and shape((600, 700, 4)) == (600, 700, 4) and shape((9, 5, 7), 2) == (5, 7, 9)


def test_a_zip_that_unpacks_too_large_is_refused():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("a.kml", b"0" * 2_000_000)
    with zipfile.ZipFile(buf) as z:
        assert len(safe_zip.read(z, "a.kml")) == 2_000_000
        with pytest.raises(ValueError):
            safe_zip.read(z, "a.kml", limit=1000)
        with pytest.raises(ValueError):
            safe_zip.check(z, max_total=1000)


def test_labels_are_escaped_before_they_reach_the_page(monkeypatch):
    from ui import components
    seen = []
    monkeypatch.setattr(components.st, "markdown", lambda s, **k: seen.append(s))
    components.empty_state("<script>x</script>")
    assert "<script>" not in seen[0]
