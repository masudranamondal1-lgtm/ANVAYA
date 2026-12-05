"""Structured evidence metadata on evidence bundles."""
import pytest

from database import db


@pytest.fixture
def conn(tmp_path):
    path = tmp_path / "ev.db"
    db.init_db(path)
    with db.get_connection(path) as c:
        yield c


def _relationship(conn):
    profile = conn.execute("SELECT profile_id FROM taxonomy_profiles LIMIT 1").fetchone()[0]
    category = conn.execute("SELECT category_id FROM entity_categories WHERE profile_id=? LIMIT 1", (profile,)).fetchone()[0]
    type_id = conn.execute("SELECT type_id FROM relationship_types WHERE profile_id=? LIMIT 1", (profile,)).fetchone()[0]
    now = db.utc_now()
    for eid, name in (("E1", "River"), ("E2", "Community")):
        conn.execute("INSERT INTO entities(entity_id,profile_id,canonical_name,category_id,created_at) VALUES(?,?,?,?,?)", (eid, profile, name, category, now))
    conn.execute("INSERT INTO relationships(relationship_id,source_entity_id,target_entity_id,type_id,created_at) VALUES('R1','E1','E2',?,?)", (type_id, now))
    return "R1"


def test_metadata_is_stored(conn):
    rel = _relationship(conn)
    ev = db.add_evidence_bundle(conn, rel, "Literary", "A quoted passage", "Chapter 2", source_type="Book",
                                author="A. Author", source_title="A River Text", publication_year=1998,
                                page_reference="p. 42", verification_status="checked")
    row = conn.execute("SELECT * FROM evidence_bundles WHERE evidence_id=?", (ev,)).fetchone()
    assert row["author"] == "A. Author"
    assert row["publication_year"] == "1998"      # TEXT column by design: allows "c. 1998", "1998-99"
    assert row["verification_status"] == "checked"


def test_year_may_be_a_range_or_circa(conn):
    rel = _relationship(conn)
    ev = db.add_evidence_bundle(conn, rel, "Historical", "x", publication_year="c. 1890-95")
    assert conn.execute("SELECT publication_year FROM evidence_bundles WHERE evidence_id=?", (ev,)).fetchone()[0] == "c. 1890-95"


def test_invalid_verification_status_rejected(conn):
    with pytest.raises(ValueError, match="Invalid verification status"):
        db.add_evidence_bundle(conn, "missing", "Literary", "text", verification_status="approved-ish")


def test_empty_source_text_rejected(conn):
    with pytest.raises(ValueError):
        db.add_evidence_bundle(conn, "R1", "Literary", "   ")
