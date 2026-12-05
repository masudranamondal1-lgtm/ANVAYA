import os
import json
import tempfile
import pytest
from database import db
from modules import exporter


@pytest.fixture
def seeded_conn():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        db.init_db(path)
        with db.get_connection(path) as conn:
            # init_db already seeds a default profile + categories.
            profile_id = conn.execute(
                "SELECT profile_id FROM taxonomy_profiles LIMIT 1"
            ).fetchone()[0]
            cat_id = conn.execute(
                "SELECT category_id FROM entity_categories WHERE name='Place' LIMIT 1"
            ).fetchone()[0]
            db.init_external_authorities(conn)
            auth_id = conn.execute(
                "SELECT authority_id FROM external_authorities WHERE provider_name='Wikidata'"
            ).fetchone()[0]
            eid = db.next_entity_id(conn)
            conn.execute(
                "INSERT INTO entities (entity_id, profile_id, canonical_name, category_id, created_at)"
                " VALUES (?, ?, 'Test Place', ?, '2024-01-01')",
                (eid, profile_id, cat_id),
            )
            db.add_entity_identifier(
                conn, eid, auth_id, "Q1348",
                "http://www.wikidata.org/entity/Q1348", "Kolkata",
            )
            yield conn, eid
    finally:
        if os.path.exists(path):
            os.remove(path)


def test_json_export_includes_external_identifiers(seeded_conn):
    conn, eid = seeded_conn
    payload = json.loads(exporter.generate_json_export(conn))
    assert "entity_identifiers" in payload
    assert any(i["external_identifier"] == "Q1348" for i in payload["entity_identifiers"])
    ent = next(e for e in payload["entities"] if e["entity_id"] == eid)
    assert ent["external_identifiers"][0]["external_uri"].endswith("Q1348")


def test_geojson_export_includes_external_uris(seeded_conn):
    conn, eid = seeded_conn
    # give the entity coordinates so it appears in GeoJSON
    conn.execute("UPDATE entities SET latitude=22.57, longitude=88.36 WHERE entity_id=?", (eid,))
    fc = json.loads(exporter.generate_qgis_geojson(conn))
    feat = next(f for f in fc["features"] if f["properties"]["entity_id"] == eid)
    assert "Q1348" in feat["properties"]["external_uris"]
    assert feat["properties"]["coordinate_provenance"].startswith("researcher")


def test_tei_export_includes_idno(seeded_conn):
    """A mentioned entity's external identifier appears as <idno> in the TEI standOff."""
    conn, eid = seeded_conn
    conn.execute(
        "INSERT INTO documents (doc_id, title, original_filename, file_hash, source_text, import_date)"
        " VALUES ('DOC-X','T','t.md','h1','Kolkata','2024-01-01')"
    )
    conn.execute(
        "INSERT INTO passages (passage_id, doc_id, passage_type, sequence, heading_path, text, plain_text, char_start, char_end, content_hash)"
        " VALUES ('DOC-X-P001','DOC-X','paragraph',1,'','Kolkata','Kolkata',0,7,'h')"
    )
    db.save_mention(conn, entity_id=eid, doc_id="DOC-X", passage_id="DOC-X-P001",
                    surface_form="Kolkata", char_start=0, char_end=7)
    xml = exporter.generate_tei_xml(conn, "DOC-X")
    assert "Q1348" in xml and "idno" in xml


def test_tei_does_not_list_entities_the_document_never_mentions(seeded_conn):
    """Design decision: a document's TEI describes only the entities it uses."""
    conn, eid = seeded_conn
    conn.execute(
        "INSERT INTO documents (doc_id, title, original_filename, file_hash, source_text, import_date)"
        " VALUES ('DOC-Y','T','t.md','h2','body','2024-01-01')"
    )
    conn.execute(
        "INSERT INTO passages (passage_id, doc_id, passage_type, sequence, heading_path, text, plain_text, char_start, char_end, content_hash)"
        " VALUES ('DOC-Y-P001','DOC-Y','paragraph',1,'','body','body',0,4,'h')"
    )
    assert "Q1348" not in exporter.generate_tei_xml(conn, "DOC-Y")
