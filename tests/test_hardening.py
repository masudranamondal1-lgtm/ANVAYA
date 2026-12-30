"""Regression tests for the post-audit hardening: deletion, search, mentions, exports."""
import json
import sqlite3

import pytest
from lxml import etree

from database import db
from modules import exporter, parser

NS = {"t": "http://www.tei-c.org/ns/1.0", "x": "http://www.w3.org/XML/1998/namespace"}
SRC = "# ইছামতী\n\nইছামতী নদী শান্ত ছিল। **জেলে** মাছ ধরে।\n"
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "h.db"
    db.init_db(p)
    return p


def _setup(path, src=SRC, name="a.md"):
    """Import a document and create two entities, one mention each and one relationship."""
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="ইছামতী", original_filename=name, source_text=src, passages=parser.parse_markdown(src))
        prof = db.get_profiles(c)[0]["profile_id"]
        cats = {r["name"]: r["category_id"] for r in db.get_categories(c, prof)}
        river, jele = db.next_entity_id(c), None
        c.execute("INSERT INTO entities (entity_id, profile_id, canonical_name, category_id, doc_id, created_at) VALUES (?,?,?,?,?,?)", (river, prof, "ইছামতী", cats["River or hydrological feature"], doc, db.utc_now()))
        jele = db.next_entity_id(c)
        c.execute("INSERT INTO entities (entity_id, profile_id, canonical_name, category_id, created_at) VALUES (?,?,?,?,?)", (jele, prof, "জেলে", cats["Person"], db.utc_now()))
        passages = db.get_passages(c, doc)
        para = next(p for p in passages if p["passage_type"] == "paragraph")
        text = para["plain_text"]
        m1 = db.save_mention(c, entity_id=river, doc_id=doc, passage_id=para["passage_id"], surface_form="ইছামতী", char_start=0, char_end=6)
        s = text.index("জেলে")
        m2 = db.save_mention(c, entity_id=jele, doc_id=doc, passage_id=para["passage_id"], surface_form="জেলে", char_start=s, char_end=s + 4)
        tid = db.get_relationship_types(c, prof)[0]["type_id"]
        rel = db.save_relationship(c, jele, river, tid, "depends", doc_id=doc)
        db.add_evidence_bundle(c, rel, "Literary", "quote")
    return dict(doc=doc, river=river, jele=jele, m1=m1, m2=m2, rel=rel, para=para["passage_id"], prof=prof)


# ----------------------------------------------------------- search (Bengali + safety)

def test_bengali_word_is_one_token_so_fragment_search_has_no_false_hit(path):
    _setup(path)
    with db.get_connection(path) as c:
        assert len(db.search_passages_fts(c, "ইছামতী")) == 2   # heading + paragraph
        assert db.search_passages_fts(c, "ইছা") == []          # was a false positive before
        assert len(db.search_passages_fts(c, "জেলে")) == 1
        assert len(db.search_passages_fts(c, "শান্ত")) == 1


def test_search_survives_quotes_and_blank_queries(path):
    _setup(path)
    with db.get_connection(path) as c:
        assert db.search_passages_fts(c, 'a"b') == []
        assert db.search_passages_fts(c, '"') == []
        assert db.search_passages_fts(c, "   ") == []


def test_soft_deleted_document_is_not_searchable_or_counted_until_restored(path):
    ids = _setup(path)
    with db.get_connection(path) as c:
        before = db.database_stats(c)["passages"]
        db.soft_delete_document(c, ids["doc"])
        assert db.search_passages_fts(c, "ইছামতী") == []
        assert db.database_stats(c)["passages"] == 0
        db.restore_document(c, ids["doc"])
        assert len(db.search_passages_fts(c, "ইছামতী")) == 2
        assert db.database_stats(c)["passages"] == before


def test_old_default_tokenizer_index_is_rebuilt_on_upgrade(path):
    _setup(path)
    conn = sqlite3.connect(path)
    conn.execute("DROP TABLE passage_search")
    conn.execute("CREATE VIRTUAL TABLE passage_search USING fts5(passage_id UNINDEXED, doc_id UNINDEXED, plain_text, tokenize='unicode61')")
    conn.execute("INSERT INTO passage_search SELECT passage_id, doc_id, plain_text FROM passages")
    conn.commit(); conn.close()
    db.init_db(path)
    with db.get_connection(path) as c:
        assert db.search_passages_fts(c, "ইছা") == []
        assert len(db.search_passages_fts(c, "ইছামতী")) == 2


# ----------------------------------------------------------- mentions

def test_same_span_cannot_be_linked_twice_but_deleted_span_can_be_relinked(path):
    ids = _setup(path)
    with db.get_connection(path) as c:
        with pytest.raises(db.DuplicateMentionError):
            db.save_mention(c, entity_id=ids["river"], doc_id=ids["doc"], passage_id=ids["para"], surface_form="ইছামতী", char_start=0, char_end=6)
        db.delete_mention(c, ids["m1"])
        again = db.save_mention(c, entity_id=ids["river"], doc_id=ids["doc"], passage_id=ids["para"], surface_form="ইছামতী", char_start=0, char_end=6)
        assert c.execute("SELECT deleted_at FROM mentions WHERE mention_id=?", (again,)).fetchone()[0] is None


def test_mention_with_wrong_offsets_is_refused(path):
    ids = _setup(path)
    with db.get_connection(path) as c:
        with pytest.raises(db.OffsetValidationError):
            db.save_mention(c, entity_id=ids["river"], doc_id=ids["doc"], passage_id=ids["para"], surface_form="নদী", char_start=0, char_end=3)


# ----------------------------------------------------------- permanent deletion

def test_permanent_delete_removes_dependents_keeps_entities_and_audits(path):
    ids = _setup(path)
    with db.get_connection(path) as c:
        db.permanent_delete_document(c, ids["doc"])
    with db.get_connection(path) as c:
        count = lambda sql: c.execute(sql).fetchone()[0]
        assert count("SELECT COUNT(*) FROM documents") == 0
        assert count("SELECT COUNT(*) FROM passages") == 0
        assert count("SELECT COUNT(*) FROM mentions") == 0
        assert count("SELECT COUNT(*) FROM relationships") == 0
        assert count("SELECT COUNT(*) FROM evidence_bundles") == 0
        assert count("SELECT COUNT(*) FROM passage_search") == 0
        assert count("SELECT COUNT(*) FROM entities") == 2              # research objects survive
        assert c.execute("SELECT doc_id FROM entities WHERE entity_id=?", (ids["river"],)).fetchone()[0] is None
        assert c.execute("PRAGMA foreign_key_check").fetchall() == []
        log = c.execute("SELECT * FROM audit_log WHERE record_id=? AND operation='permanently_deleted'", (ids["doc"],)).fetchone()
        assert log is not None and "mentions" in log["new_value"]


def test_permanent_delete_of_unknown_document_is_an_error(path):
    with db.get_connection(path) as c:
        with pytest.raises(ValueError):
            db.permanent_delete_document(c, "DOC-999")


def test_hard_delete_corpus_and_project_cascade_fully_and_audit(path):
    ids = _setup(path)
    with db.get_connection(path) as c:
        corpus = db.get_document(c, ids["doc"])["corpus_id"] or db.get_corpora(c, 1)[0]["corpus_id"]
        c.execute("UPDATE documents SET corpus_id=? WHERE doc_id=?", (corpus, ids["doc"]))
        project = c.execute("SELECT project_id FROM corpora WHERE corpus_id=?", (corpus,)).fetchone()[0]
        db.hard_delete_project(c, project)
    with db.get_connection(path) as c:
        for table in ("documents", "passages", "mentions", "relationships", "evidence_bundles", "passage_search", "corpora", "projects"):
            assert c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0, table
        assert c.execute("SELECT COUNT(*) FROM audit_log WHERE operation='hard_deleted'").fetchone()[0] == 1
        assert c.execute("PRAGMA foreign_key_check").fetchall() == []


def test_hard_delete_corpus_keeps_other_corpora(path):
    ids = _setup(path)
    with db.get_connection(path) as c:
        project = db.get_projects(c)[0]["project_id"]
        other = db.create_corpus(c, project, "Other", "")
        db.hard_delete_corpus(c, other)
        assert db.get_document(c, ids["doc"]) is not None


# ----------------------------------------------------------- get_relationships (used by ui/network_page.py)

def test_get_relationships_scopes_and_hides_deleted_endpoints(path):
    ids = _setup(path)
    with db.get_connection(path) as c:
        assert [r["relationship_id"] for r in db.get_relationships(c)] == [ids["rel"]]
        assert [r["relationship_id"] for r in db.get_relationships(c, doc_id=ids["doc"])] == [ids["rel"]]
        assert db.get_relationships(c, unscoped_only=True) == []
        row = db.get_relationships(c)[0]
        assert (row["source_name"], row["type_name"], row["target_name"]) == ("জেলে", db.get_relationship_types(c, ids["prof"])[0]["name"], "ইছামতী")
        db.soft_delete_entity(c, ids["jele"])
        assert db.get_relationships(c) == []


# ----------------------------------------------------------- exports

def test_tei_is_well_formed_has_inline_mentions_and_standoff(path):
    ids = _setup(path)
    with db.get_connection(path) as c:
        xml = exporter.generate_tei_xml(c, ids["doc"])
    root = etree.fromstring(xml.encode("utf-8"))
    assert root.tag == "{%s}TEI" % NS["t"]
    assert [e.tag.split("}")[1] for e in root] == ["teiHeader", "standOff", "text"]
    assert not root.xpath("//t:teiHeader//t:listPerson | //t:teiHeader//t:listPlace", namespaces=NS)
    head = root.xpath("//t:body/t:div/t:head", namespaces=NS)          # a <head> is only valid at the start of a division
    assert len(head) == 1
    rs = {e.get("ref"): e for e in root.xpath("//t:body//t:rs", namespaces=NS)}
    assert set(rs) == {"#" + ids["river"], "#" + ids["jele"]}
    assert rs["#" + ids["jele"]].text == "জেলে"
    assert rs["#" + ids["jele"]].get(XML_ID) == ids["m2"]
    para = root.xpath("//t:body/t:div/t:p", namespaces=NS)[0]
    assert "".join(para.itertext()) == "ইছামতী নদী শান্ত ছিল। জেলে মাছ ধরে।"   # text unchanged by encoding
    assert root.xpath("//t:standOff/t:listPlace/t:place/t:placeName", namespaces=NS)[0].text == "ইছামতী"
    assert root.xpath("//t:standOff/t:listPerson/t:person/t:persName", namespaces=NS)[0].text == "জেলে"
    rel = root.xpath("//t:listRelation/t:relation", namespaces=NS)[0]
    assert rel.get("active") == "#" + ids["jele"] and rel.get("passive") == "#" + ids["river"]
    # xml:id values are unique
    all_ids = root.xpath("//@x:id", namespaces=NS)
    assert len(all_ids) == len(set(all_ids))


def test_tei_excludes_deleted_entities_and_mentions(path):
    ids = _setup(path)
    with db.get_connection(path) as c:
        db.soft_delete_entity(c, ids["jele"])
        db.delete_mention(c, ids["m1"])
        xml = exporter.generate_tei_xml(c, ids["doc"])
    root = etree.fromstring(xml.encode("utf-8"))
    assert root.xpath("//t:body//t:rs", namespaces=NS) == []
    assert root.xpath("//t:standOff", namespaces=NS) == []
    assert "জেলে" in "".join(root.xpath("//t:body", namespaces=NS)[0].itertext())  # the TEXT is still there


def test_tei_overlapping_mentions_are_reported_not_corrupting(path):
    ids = _setup(path)
    with db.get_connection(path) as c:
        db.save_mention(c, entity_id=ids["jele"], doc_id=ids["doc"], passage_id=ids["para"], surface_form="ইছামতী নদী", char_start=0, char_end=10)
        xml = exporter.generate_tei_xml(c, ids["doc"])
    root = etree.fromstring(xml.encode("utf-8"))
    para = root.xpath("//t:body/t:div/t:p", namespaces=NS)[0]
    assert "".join(para.itertext()).startswith("ইছামতী নদী শান্ত")
    assert any("overlapping" in (p.text or "") for p in root.xpath("//t:encodingDesc/t:p", namespaces=NS))


def test_tei_of_unknown_document_is_empty(path):
    with db.get_connection(path) as c:
        assert exporter.generate_tei_xml(c, "DOC-404") == ""


def test_json_export_is_self_describing_and_excludes_deleted(path):
    ids = _setup(path)
    with db.get_connection(path) as c:
        db.soft_delete_entity(c, ids["jele"])
        data = json.loads(exporter.generate_json_export(c))
    meta = data["export_meta"]
    assert meta["mention_offset_space"] == "passages.plain_text" and meta["offset_unit"] == "unicode_code_point"
    assert [e["entity_id"] for e in data["entities"]] == [ids["river"]]
    assert data["relationships"] == [] and data["evidence_bundles"] == []
    assert data["entity_categories"] and data["relationship_types"]


def test_json_export_omits_passages_of_soft_deleted_documents(path):
    ids = _setup(path)
    with db.get_connection(path) as c:
        db.soft_delete_document(c, ids["doc"])
        data = json.loads(exporter.generate_json_export(c))
    assert data["documents"] == [] and data["passages"] == []


def test_geojson_works_on_a_fresh_database_and_includes_geometry(path):
    ids = _setup(path)
    with db.get_connection(path) as c:
        assert json.loads(exporter.generate_qgis_geojson(c))["features"] == []   # used to raise: no such column
        db.set_entity_geometry(c, ids["river"], "Point", None, 23.0, 88.5)
        feats = json.loads(exporter.generate_qgis_geojson(c))["features"]
    assert len(feats) == 1 and feats[0]["geometry"]["coordinates"] == [88.5, 23.0]
    assert feats[0]["properties"]["coordinate_provenance"] == "researcher"


def test_gephi_has_one_edge_per_relationship_and_no_deleted_nodes(path):
    ids = _setup(path)
    with db.get_connection(path) as c:
        gexf, nodes_csv, edges_csv = exporter.generate_gephi_data(c, ids["doc"])
        assert gexf.count(b"<edge ") == 1          # used to be one per mention of the source
        db.soft_delete_entity(c, ids["jele"])
        gexf2, _, edges2 = exporter.generate_gephi_data(c)
    assert gexf2.count(b"<edge ") == 0 and gexf2.count(b"<node ") == 1


# ----------------------------------------------------------- init_db invariants

def test_fresh_database_has_every_added_column_and_no_backup(tmp_path):
    p = tmp_path / "f.db"
    assert db.init_db(p) is None
    conn = sqlite3.connect(p)
    for table, cols in db._ADDED_COLUMNS.items():
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        assert {n for n, _ in cols} <= have, table
    conn.close()
    assert db.init_db(p) is None
