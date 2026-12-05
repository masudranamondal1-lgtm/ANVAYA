"""Milestone 1: upgrading EXISTING databases.

The fixtures in tests/fixtures/ are real databases produced by the historical
code of TextEncode v0.1, v0.2, v0.3 and v0.3.1 (see each file's header), with a
document, two entities, a mention and a relationship added. They test the thing
that matters most in this phase: that upgrading never loses or duplicates
researcher data, and that a verified backup exists before anything is changed.
"""

import sqlite3
from pathlib import Path

import pytest

from database import db

FIXTURES = Path(__file__).resolve().parent / "fixtures"
LEGACY = ["legacy_v1_0_1", "legacy_v1_0_2", "legacy_v2_0_3", "legacy_v3_0_3_1"]

SOURCE = "# Title\n\nইছামতী নদী বয়ে গেছে।\n\n- item\n"


def _make_legacy(tmp_path, name, user_version=None) -> Path:
    path = tmp_path / "research.db"
    conn = sqlite3.connect(path)
    conn.executescript((FIXTURES / f"{name}.sql").read_text(encoding="utf-8"))
    if user_version is not None:
        conn.execute(f"PRAGMA user_version = {user_version}")
    conn.commit()
    conn.close()
    return path


def _dump(path, table, columns):
    conn = sqlite3.connect(path)
    try:
        cols = ", ".join(columns)
        return conn.execute(f"SELECT {cols} FROM {table} ORDER BY 1").fetchall()
    finally:
        conn.close()


def _backups(path):
    return sorted(path.parent.glob(f"{path.stem}.backup-*{path.suffix}"))


# What a researcher entered, as columns that exist in EVERY legacy version.
PRESERVED = {
    "documents": ["doc_id", "title", "original_filename", "file_hash", "source_text", "import_date"],
    "passages": ["passage_id", "doc_id", "passage_type", "sequence", "text", "plain_text", "char_start", "char_end", "content_hash"],
    "entities": ["entity_id", "canonical_name", "category_id", "created_at"],
    "mentions": ["mention_id", "entity_id", "doc_id", "passage_id", "surface_form", "char_start", "char_end", "created_at"],
    "relationships": ["relationship_id", "source_entity_id", "target_entity_id", "type_id", "description", "created_at"],
    "entity_categories": ["category_id", "name"],
    "relationship_types": ["type_id", "name", "directed"],
}


@pytest.mark.parametrize("name", LEGACY)
def test_legacy_database_upgrades_and_is_current(tmp_path, name):
    path = _make_legacy(tmp_path, name)
    backup = db.init_db(path)

    assert backup is not None and backup.exists()
    conn = sqlite3.connect(path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        for table, columns in db._ADDED_COLUMNS.items():
            existing = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            assert {c for c, _ in columns} <= existing, f"{table} missing columns after upgrade"
    finally:
        conn.close()


@pytest.mark.parametrize("name", LEGACY)
def test_backup_is_a_verified_copy_of_the_original(tmp_path, name):
    path = _make_legacy(tmp_path, name)
    before = {t: _dump(path, t, c) for t, c in PRESERVED.items()}
    legacy_version = sqlite3.connect(path).execute("PRAGMA user_version").fetchone()[0]

    backup = db.init_db(path)

    assert backup.parent == path.parent
    assert backup.suffix == path.suffix  # keeps '*.db' .gitignore protection
    assert f"-v{legacy_version}" in backup.name
    for table, columns in PRESERVED.items():
        assert _dump(backup, table, columns) == before[table], f"backup differs in {table}"
    conn = sqlite3.connect(backup)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == legacy_version
        # The backup must still be the OLD schema: untouched by the migration.
        assert "corpus_id" not in {r[1] for r in conn.execute("PRAGMA table_info(documents)")}
    finally:
        conn.close()


@pytest.mark.parametrize("name", LEGACY)
def test_all_researcher_data_is_preserved_exactly(tmp_path, name):
    path = _make_legacy(tmp_path, name)
    before = {t: _dump(path, t, c) for t, c in PRESERVED.items()}
    db.init_db(path)
    for table, columns in PRESERVED.items():
        assert _dump(path, table, columns) == before[table], f"{table} changed during upgrade"
    # And the source text is still byte-identical to what was imported.
    with db.get_connection(path) as conn:
        assert db.get_document(conn, "DOC-001")["source_text"] == SOURCE


@pytest.mark.parametrize("name", LEGACY)
def test_default_taxonomy_is_adopted_not_duplicated(tmp_path, name):
    path = _make_legacy(tmp_path, name)
    db.init_db(path)
    with db.get_connection(path) as conn:
        profiles = db.get_profiles(conn)
        assert len(profiles) == 1
        pid = profiles[0]["profile_id"]
        assert conn.execute("SELECT COUNT(*) FROM entity_categories").fetchone()[0] == 12
        assert conn.execute("SELECT COUNT(*) FROM relationship_types").fetchone()[0] == 16
        assert conn.execute("SELECT COUNT(*) FROM entity_categories WHERE profile_id != ?", (pid,)).fetchone()[0] == 0
        # Existing entities remain visible in the active profile.
        names = [e["canonical_name"] for e in db.get_entities(conn, pid)]
        assert sorted(names) == sorted(["ইছামতী", "জেলে"])


@pytest.mark.parametrize("name", LEGACY)
def test_documents_are_attached_to_a_corpus_and_listed(tmp_path, name):
    path = _make_legacy(tmp_path, name)
    db.init_db(path)
    with db.get_connection(path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM documents WHERE corpus_id IS NULL").fetchone()[0] == 0
        doc = db.get_document(conn, "DOC-001")
        assert doc["deleted_at"] is None
        assert [d["doc_id"] for d in db.list_documents(conn)] == ["DOC-001"]
        assert [d["doc_id"] for d in db.list_documents(conn, doc["corpus_id"])] == ["DOC-001"]


@pytest.mark.parametrize("name", LEGACY)
def test_full_text_search_works_after_upgrade(tmp_path, name):
    """v0.1 had no FTS table; v0.3.1 fixture has an empty one. Both must be backfilled."""
    path = _make_legacy(tmp_path, name)
    db.init_db(path)
    with db.get_connection(path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM passage_search").fetchone()[0] == db.count_passages(conn, "DOC-001")
        hits = db.search_passages_fts(conn, "item")
        assert [h["passage_id"] for h in hits] == ["DOC-001-P003"]


@pytest.mark.parametrize("name", LEGACY)
def test_application_read_paths_work_on_upgraded_database(tmp_path, name):
    path = _make_legacy(tmp_path, name)
    db.init_db(path)
    with db.get_connection(path) as conn:
        pid = db.get_profiles(conn)[0]["profile_id"]
        stats = db.database_stats(conn)
        assert stats["documents"] == 1 and stats["entities"] == 2
        assert stats["mentions"] == 1 and stats["relationships"] == 1
        rels = db.get_relationships(conn)
        assert [(r["source_name"], r["type_name"], r["target_name"]) for r in rels] == [("জেলে", "depends_on", "ইছামতী")]
        assert [m["surface_form"] for m in db.get_mentions_for_document(conn, "DOC-001")] == ["ইছামতী"]
        assert len(db.get_all_entities_with_stats(conn, pid)) == 2
        # Soft delete / restore (columns that did not exist in legacy versions).
        db.soft_delete_document(conn, "DOC-001")
        assert db.list_documents(conn) == []
        db.restore_document(conn, "DOC-001")
        assert len(db.list_documents(conn)) == 1
        db.soft_delete_entity(conn, "ENT-000002")
        assert len(db.get_entities(conn, pid)) == 1


@pytest.mark.parametrize("name", LEGACY)
def test_second_init_is_a_no_op_and_writes_no_second_backup(tmp_path, name):
    path = _make_legacy(tmp_path, name)
    db.init_db(path)
    snapshot = {t: _dump(path, t, c) for t, c in PRESERVED.items()}
    assert db.init_db(path) is None
    assert len(_backups(path)) == 1
    for table, columns in PRESERVED.items():
        assert _dump(path, table, columns) == snapshot[table]
    with db.get_connection(path) as conn:
        assert len(db.get_profiles(conn)) == 1
        assert conn.execute("SELECT COUNT(*) FROM entity_categories").fetchone()[0] == 12


def test_database_marked_current_but_missing_columns_is_still_repaired(tmp_path):
    """The state a v1 file is left in if opened by code that stamped user_version=5 and crashed."""
    path = _make_legacy(tmp_path, "legacy_v1_0_1", user_version=db.SCHEMA_VERSION)
    backup = db.init_db(path)
    assert backup is not None, "missing columns must trigger a backup even when user_version is current"
    with db.get_connection(path) as conn:
        assert "corpus_id" in {r[1] for r in conn.execute("PRAGMA table_info(documents)")}


# ---------------------------------------------------------------- safety

def test_failed_migration_rolls_back_completely_and_keeps_backup(tmp_path, monkeypatch):
    path = _make_legacy(tmp_path, "legacy_v1_0_1")
    before = {t: _dump(path, t, c) for t, c in PRESERVED.items()}

    def boom(conn):
        raise RuntimeError("simulated crash mid-migration")

    monkeypatch.setattr(db, "_seed_defaults", boom)  # runs AFTER columns were added
    with pytest.raises(RuntimeError, match="simulated crash"):
        db.init_db(path)

    conn = sqlite3.connect(path)
    try:
        # Atomic: the half-applied ALTERs and new tables were rolled back.
        assert "corpus_id" not in {r[1] for r in conn.execute("PRAGMA table_info(documents)")}
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE name = 'projects'").fetchone()[0] == 0
    finally:
        conn.close()
    for table, columns in PRESERVED.items():
        assert _dump(path, table, columns) == before[table]
    assert len(_backups(path)) == 1

    # The database is still upgradable afterwards.
    monkeypatch.undo()
    assert db.init_db(path) is not None
    with db.get_connection(path) as conn:
        assert db.get_document(conn, "DOC-001")["corpus_id"] is not None


def test_migration_is_refused_if_backup_cannot_be_made(tmp_path, monkeypatch):
    path = _make_legacy(tmp_path, "legacy_v2_0_3")
    before = {t: _dump(path, t, c) for t, c in PRESERVED.items()}

    def no_backup(p, v):
        raise RuntimeError("disk full")

    monkeypatch.setattr(db, "_backup_database", no_backup)
    with pytest.raises(RuntimeError, match="disk full"):
        db.init_db(path)
    conn = sqlite3.connect(path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
        assert "corpus_id" not in {r[1] for r in conn.execute("PRAGMA table_info(documents)")}
    finally:
        conn.close()
    for table, columns in PRESERVED.items():
        assert _dump(path, table, columns) == before[table]


def test_no_backup_for_fresh_empty_or_current_databases(tmp_path):
    fresh = tmp_path / "a.db"
    assert db.init_db(fresh) is None  # nonexistent file
    assert db.init_db(fresh) is None  # already current
    empty = tmp_path / "b.db"
    empty.touch()
    assert db.init_db(empty) is None  # zero-byte file
    sqlite3.connect(tmp_path / "c.db").close()  # sqlite file with no tables
    assert db.init_db(tmp_path / "c.db") is None
    assert list(tmp_path.glob("*.backup-*")) == []


def test_orphan_documents_are_attached_even_when_projects_already_exist(tmp_path):
    """Previously the corpus assignment only ran when the projects table was empty."""
    path = tmp_path / "x.db"
    db.init_db(path)
    conn = sqlite3.connect(path)
    conn.execute("INSERT INTO documents (doc_id, title, original_filename, file_hash, source_text, import_date) VALUES ('DOC-009','t','f','h','x','2026-01-01')")
    conn.commit()
    conn.close()
    assert db.init_db(path) is None  # schema is current -> no backup needed
    with db.get_connection(path) as conn:
        assert db.get_document(conn, "DOC-009")["corpus_id"] is not None


def test_init_db_default_path_argument_is_honoured(tmp_path, monkeypatch):
    target = tmp_path / "default.db"
    monkeypatch.setattr(db, "DB_PATH", target)
    db.init_db()
    assert target.exists()
