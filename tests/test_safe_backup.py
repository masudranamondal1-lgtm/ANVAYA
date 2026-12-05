"""db.create_safe_backup: consistent, integrity-checked copies (the Dashboard backup button)."""
import sqlite3
from pathlib import Path

import pytest

from database import db


def test_backup_contains_committed_data_and_passes_integrity_check(tmp_path):
    source = tmp_path / "source.db"
    with sqlite3.connect(source) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE records (id INTEGER PRIMARY KEY, value TEXT)")
        conn.execute("INSERT INTO records(value) VALUES ('বাংলা গবেষণা')")
    backup = Path(db.create_safe_backup(source))
    assert backup.is_file() and backup.parent == source.parent and backup != source
    with sqlite3.connect(backup) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT value FROM records").fetchone()[0] == "বাংলা গবেষণা"


def test_backup_of_a_real_database_keeps_documents(tmp_path):
    path = tmp_path / "real.db"
    db.init_db(path)
    with db.get_connection(path) as conn:
        db.save_document(conn, title="T", original_filename="a.md", source_text="# T\n", passages=[])
    backup = Path(db.create_safe_backup(path))
    with sqlite3.connect(backup) as conn:
        assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1


def test_backup_missing_source_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        db.create_safe_backup(tmp_path / "does-not-exist.db")


def test_two_backups_do_not_overwrite_each_other(tmp_path):
    path = tmp_path / "x.db"
    db.init_db(path)
    assert db.create_safe_backup(path) != db.create_safe_backup(path)
