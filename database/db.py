"""SQLite persistence for ANVAYA."""
from __future__ import annotations
import hashlib
import logging
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from utils.search_form import search_form

logger = logging.getLogger(__name__)

# The desktop app keeps research data in a folder of its own, given in ANVAYA_HOME; otherwise it is beside app.py.
DB_PATH = Path(os.environ["ANVAYA_HOME"] if os.environ.get("ANVAYA_HOME") else Path(__file__).resolve().parent.parent) / "textencode.db"
SCHEMA_VERSION = 9

class DuplicateDocumentError(Exception):
    def __init__(self, existing_doc_id: str):
        self.existing_doc_id = existing_doc_id
        super().__init__(f"This exact file has already been imported as {existing_doc_id}.")

class DuplicateMentionError(ValueError):
    """The same entity is already linked to exactly this span of this passage."""

class OffsetValidationError(Exception):
    def __init__(self, message: str):
        super().__init__(message)

DEFAULT_CATEGORIES = [
    ("Person", "Individuals, historical figures and literary characters."),
    ("Plant", "Trees, shrubs, crops, flowers and other plant life."),
    ("Animal", "Animals, birds, fish, insects and other fauna."),
    ("Place", "Settlements, regions, buildings and geographical locations."),
    ("River or hydrological feature", "Rivers, tributaries, canals, wetlands and other water bodies."),
    ("Institution", "Formal or informal organisations and institutions."),
    ("Material object", "Physical objects, tools, artefacts and infrastructure."),
    ("Economic activity", "Occupations, production, exchange, trade and livelihood activities."),
    ("Event", "Historical, social, political, ecological or narrative events."),
    ("Cultural practice", "Rituals, customs, traditions and social practices."),
    ("Ecological entity", "Ecosystems, habitats and ecological formations."),
    ("Other", "Entities that do not fit the existing categories."),
]

DEFAULT_RELATIONSHIP_TYPES = [
    ("inhabits", "Source lives in or occupies target.", 1),
    ("depends_on", "Source relies on target for livelihood or survival.", 1),
    ("affects", "Source acts upon or influences target.", 1),
    ("uses", "Source makes practical use of target.", 1),
    ("owns", "Source holds target as property.", 1),
    ("controls", "Source exercises control over target.", 1),
    ("governs", "Source administers or rules target.", 1),
    ("trades_with", "Source exchanges goods or services with target.", 1),
    ("exploits", "Source extracts value from target.", 1),
    ("protects", "Source safeguards target.", 1),
    ("contests", "Source disputes, resists or competes with target.", 1),
    ("remembers", "Source commemorates or recalls target.", 1),
    ("represents", "Source stands for or symbolises target.", 1),
    ("transforms", "Source changes the state or form of target.", 1),
    ("connected_to", "General association; treat as undirected.", 0),
    ("other", "Any other relationship; describe it in the notes.", 1),
]

def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def create_safe_backup(db_path: str | Path | None = None) -> str:
    source_path = Path(db_path) if db_path is not None else DB_PATH
    if not source_path.is_file():
        raise FileNotFoundError(f"Database file not found: {source_path}")
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    backup_path = source_path.parent / f"{source_path.stem}_backup_{timestamp}{source_path.suffix or '.db'}"
    source = destination = None
    try:
        source = sqlite3.connect(str(source_path), timeout=30)
        destination = sqlite3.connect(str(backup_path), timeout=30)
        source.backup(destination)
        check = destination.execute("PRAGMA integrity_check").fetchone()
        if not check or check[0] != "ok":
            raise sqlite3.DatabaseError(f"Backup integrity check failed: {check[0] if check else 'no result'}")
        destination.commit()
    except Exception:
        if destination is not None:
            destination.close(); destination = None
        backup_path.unlink(missing_ok=True)
        raise
    finally:
        if destination is not None:
            destination.close()
        if source is not None:
            source.close()
    return str(backup_path)

@contextmanager
def get_connection(db_path: str | Path | None = None):
    path = Path(db_path) if db_path is not None else DB_PATH
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

# --------------------------------------------------------------------------
# Schema and migration
# --------------------------------------------------------------------------
# _BASE_SCHEMA describes a FRESH database. "CREATE TABLE IF NOT EXISTS" does
# nothing to a table that already exists, so a database created by an older
# release keeps its old columns. _ADDED_COLUMNS lists every column that was
# added to an existing table after that table's first release; it is applied
# with ALTER TABLE and is the single source of truth for both the upgrade and
# for deciding whether a pre-migration backup is needed. Never remove an entry:
# old databases may still need it. Definitions must be ADD COLUMN-compatible
# (nullable, or with a constant default).
_BASE_SCHEMA = """
            CREATE TABLE IF NOT EXISTS projects (project_id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, description TEXT, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS corpora (corpus_id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE, name TEXT NOT NULL, description TEXT, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS documents (doc_id TEXT PRIMARY KEY, corpus_id INTEGER REFERENCES corpora(corpus_id) ON DELETE SET NULL, title TEXT NOT NULL, original_filename TEXT NOT NULL, file_hash TEXT NOT NULL UNIQUE, language TEXT, author TEXT, publication_info TEXT, source_text TEXT NOT NULL, import_date TEXT NOT NULL, deleted_at TEXT DEFAULT NULL);
            CREATE TABLE IF NOT EXISTS passages (passage_id TEXT PRIMARY KEY, doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE, passage_type TEXT NOT NULL, sequence INTEGER NOT NULL, heading_level INTEGER, heading_path TEXT NOT NULL DEFAULT '', text TEXT NOT NULL, plain_text TEXT NOT NULL, char_start INTEGER NOT NULL, char_end INTEGER NOT NULL, content_hash TEXT NOT NULL, UNIQUE (doc_id, sequence));
            CREATE TABLE IF NOT EXISTS taxonomy_profiles (profile_id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, description TEXT, is_active INTEGER DEFAULT 1, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS entity_categories (category_id INTEGER PRIMARY KEY AUTOINCREMENT, profile_id INTEGER NOT NULL REFERENCES taxonomy_profiles(profile_id) ON DELETE CASCADE, parent_id INTEGER REFERENCES entity_categories(category_id) ON DELETE SET NULL, name TEXT NOT NULL, description TEXT, color TEXT DEFAULT '#808080', icon TEXT DEFAULT '📦', is_default INTEGER NOT NULL DEFAULT 0, UNIQUE(profile_id, name));
            CREATE TABLE IF NOT EXISTS relationship_types (type_id INTEGER PRIMARY KEY AUTOINCREMENT, profile_id INTEGER NOT NULL REFERENCES taxonomy_profiles(profile_id) ON DELETE CASCADE, group_name TEXT DEFAULT 'General', name TEXT NOT NULL, description TEXT, directed INTEGER NOT NULL DEFAULT 1, is_default INTEGER NOT NULL DEFAULT 0, UNIQUE(profile_id, name));
            CREATE TABLE IF NOT EXISTS attribute_definitions (attribute_id INTEGER PRIMARY KEY AUTOINCREMENT, profile_id INTEGER NOT NULL REFERENCES taxonomy_profiles(profile_id) ON DELETE CASCADE, target_table TEXT NOT NULL, category_id INTEGER, name TEXT NOT NULL, data_type TEXT NOT NULL, description TEXT);
            CREATE TABLE IF NOT EXISTS entities (entity_id TEXT PRIMARY KEY, profile_id INTEGER NOT NULL REFERENCES taxonomy_profiles(profile_id), canonical_name TEXT NOT NULL, category_id INTEGER NOT NULL REFERENCES entity_categories(category_id), alt_names TEXT, transliteration TEXT, description TEXT, notes TEXT, doc_id TEXT, latitude REAL, longitude REAL, geometry_type TEXT DEFAULT 'Point', location_status TEXT DEFAULT 'Uncertain', deleted_at TEXT DEFAULT NULL, created_at TEXT NOT NULL, geometry_json TEXT, coordinate_source TEXT);
            CREATE TABLE IF NOT EXISTS relationships (relationship_id TEXT PRIMARY KEY, source_entity_id TEXT NOT NULL REFERENCES entities(entity_id) ON DELETE CASCADE, target_entity_id TEXT NOT NULL REFERENCES entities(entity_id) ON DELETE CASCADE, type_id INTEGER NOT NULL REFERENCES relationship_types(type_id), description TEXT, evidence_passage_id TEXT, doc_id TEXT, note TEXT, confidence TEXT, deleted_at TEXT DEFAULT NULL, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS mentions (mention_id TEXT PRIMARY KEY, entity_id TEXT NOT NULL REFERENCES entities(entity_id) ON DELETE CASCADE, doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE, passage_id TEXT NOT NULL REFERENCES passages(passage_id) ON DELETE CASCADE, surface_form TEXT NOT NULL, char_start INTEGER, char_end INTEGER, status TEXT NOT NULL DEFAULT 'verified', note TEXT, created_at TEXT NOT NULL, deleted_at TEXT DEFAULT NULL);
            CREATE TABLE IF NOT EXISTS evidence_bundles (evidence_id INTEGER PRIMARY KEY AUTOINCREMENT, relationship_id TEXT NOT NULL REFERENCES relationships(relationship_id) ON DELETE CASCADE, evidence_domain TEXT NOT NULL, source_text TEXT NOT NULL, context TEXT, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS entity_candidates (candidate_id INTEGER PRIMARY KEY AUTOINCREMENT, doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE, passage_id TEXT NOT NULL REFERENCES passages(passage_id) ON DELETE CASCADE, surface_form TEXT NOT NULL, char_start INTEGER NOT NULL, char_end INTEGER NOT NULL, suggested_category_id INTEGER REFERENCES entity_categories(category_id), confidence_score REAL DEFAULT 0.0, recognition_method TEXT, contextual_evidence TEXT, review_status TEXT DEFAULT 'pending', created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS audit_log (log_id INTEGER PRIMARY KEY AUTOINCREMENT, record_type TEXT NOT NULL, record_id TEXT NOT NULL, operation TEXT NOT NULL, old_value TEXT, new_value TEXT, timestamp TEXT NOT NULL, origin TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS external_authorities (authority_id INTEGER PRIMARY KEY AUTOINCREMENT, provider_name TEXT NOT NULL UNIQUE, namespace TEXT NOT NULL, base_uri TEXT, enabled INTEGER DEFAULT 1, attribution TEXT, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS entity_identifiers (identifier_id INTEGER PRIMARY KEY AUTOINCREMENT, entity_id TEXT NOT NULL REFERENCES entities(entity_id) ON DELETE CASCADE, authority_id INTEGER NOT NULL REFERENCES external_authorities(authority_id), external_identifier TEXT NOT NULL, external_uri TEXT, external_label TEXT, match_status TEXT DEFAULT 'accepted', researcher_note TEXT, accepted_at TEXT, UNIQUE(entity_id, authority_id, external_identifier));
            CREATE TABLE IF NOT EXISTS map_layers (layer_id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'vector', source TEXT NOT NULL DEFAULT 'file', source_detail TEXT, licence TEXT, attribution TEXT, description TEXT, period_start TEXT, period_end TEXT, style_json TEXT, sort_order INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT, deleted_at TEXT DEFAULT NULL);
            CREATE TABLE IF NOT EXISTS layer_features (feature_id INTEGER PRIMARY KEY AUTOINCREMENT, layer_id INTEGER NOT NULL REFERENCES map_layers(layer_id) ON DELETE CASCADE, name TEXT, geometry_json TEXT NOT NULL, properties_json TEXT, entity_id TEXT REFERENCES entities(entity_id) ON DELETE SET NULL, valid_from TEXT, valid_to TEXT, certainty TEXT, created_at TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS idx_layer_features_layer ON layer_features(layer_id);
            CREATE INDEX IF NOT EXISTS idx_layer_features_entity ON layer_features(entity_id);
            CREATE TABLE IF NOT EXISTS entity_geometries (geometry_id INTEGER PRIMARY KEY AUTOINCREMENT, entity_id TEXT NOT NULL REFERENCES entities(entity_id) ON DELETE CASCADE, role TEXT NOT NULL DEFAULT 'other', geometry_type TEXT NOT NULL, geometry_json TEXT NOT NULL, latitude REAL, longitude REAL, source TEXT, source_id TEXT, certainty TEXT DEFAULT 'Uncertain', valid_from TEXT, valid_to TEXT, is_primary INTEGER NOT NULL DEFAULT 0, note TEXT, created_at TEXT NOT NULL, updated_at TEXT);
            CREATE INDEX IF NOT EXISTS idx_entity_geometries_entity ON entity_geometries(entity_id);
            CREATE TABLE IF NOT EXISTS location_candidates (candidate_id INTEGER PRIMARY KEY AUTOINCREMENT, entity_id TEXT NOT NULL REFERENCES entities(entity_id) ON DELETE CASCADE, source TEXT NOT NULL, source_id TEXT, label TEXT, place_type TEXT, admin TEXT, country TEXT, description TEXT, geometry_type TEXT NOT NULL, geometry_json TEXT NOT NULL, latitude REAL, longitude REAL, score REAL, query TEXT, status TEXT NOT NULL DEFAULT 'pending', geometry_id INTEGER, created_at TEXT NOT NULL, decided_at TEXT);
            CREATE INDEX IF NOT EXISTS idx_location_candidates_entity ON location_candidates(entity_id, status);
            CREATE TABLE IF NOT EXISTS reconciliation_candidates (candidate_id INTEGER PRIMARY KEY AUTOINCREMENT, entity_id TEXT NOT NULL REFERENCES entities(entity_id) ON DELETE CASCADE, authority_id INTEGER NOT NULL REFERENCES external_authorities(authority_id), external_identifier TEXT NOT NULL, external_uri TEXT, external_label TEXT, external_description TEXT, alternative_names TEXT, search_query TEXT, review_status TEXT DEFAULT 'suggested', created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS analysis_methods (method_id TEXT NOT NULL, version TEXT NOT NULL, content_hash TEXT NOT NULL, method_json TEXT NOT NULL, first_used_at TEXT NOT NULL, PRIMARY KEY (method_id, version));
            CREATE TABLE IF NOT EXISTS analysis_units (unit_id TEXT PRIMARY KEY, doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE, passage_id TEXT REFERENCES passages(passage_id) ON DELETE CASCADE, level TEXT NOT NULL, char_start INTEGER, char_end INTEGER, surface_form TEXT NOT NULL DEFAULT '', context_before TEXT NOT NULL DEFAULT '', context_after TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, deleted_at TEXT);
            CREATE INDEX IF NOT EXISTS idx_units_passage ON analysis_units(passage_id, level);
            CREATE INDEX IF NOT EXISTS idx_units_doc ON analysis_units(doc_id, level);
            CREATE TABLE IF NOT EXISTS analysis_features (feature_id INTEGER PRIMARY KEY AUTOINCREMENT, unit_id TEXT NOT NULL REFERENCES analysis_units(unit_id) ON DELETE CASCADE, method_id TEXT NOT NULL, method_version TEXT NOT NULL, category TEXT NOT NULL, value TEXT NOT NULL, produced_by TEXT NOT NULL CHECK (produced_by IN ('you', 'rule', 'count', 'model')), tool TEXT, reason TEXT, decision TEXT NOT NULL DEFAULT 'open' CHECK (decision IN ('open', 'accepted', 'disputed', 'rejected')), note TEXT, created_at TEXT NOT NULL, decided_at TEXT, deleted_at TEXT);
            CREATE INDEX IF NOT EXISTS idx_features_unit ON analysis_features(unit_id);
            CREATE INDEX IF NOT EXISTS idx_features_value ON analysis_features(method_id, category, value, decision);
            CREATE TABLE IF NOT EXISTS analysis_links (link_id INTEGER PRIMARY KEY AUTOINCREMENT, source_unit_id TEXT NOT NULL REFERENCES analysis_units(unit_id) ON DELETE CASCADE, target_unit_id TEXT NOT NULL REFERENCES analysis_units(unit_id) ON DELETE CASCADE, method_id TEXT NOT NULL, relation TEXT NOT NULL, note TEXT, created_at TEXT NOT NULL, deleted_at TEXT);
            CREATE TABLE IF NOT EXISTS analysis_patterns (pattern_id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER REFERENCES projects(project_id) ON DELETE SET NULL, name TEXT NOT NULL, spec_json TEXT NOT NULL, result_count INTEGER, result_at TEXT, created_at TEXT NOT NULL, deleted_at TEXT);
            CREATE TABLE IF NOT EXISTS analysis_samples (sample_id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, level TEXT NOT NULL, seed INTEGER NOT NULL, population INTEGER NOT NULL, items_json TEXT NOT NULL, created_at TEXT NOT NULL, deleted_at TEXT);
            CREATE TABLE IF NOT EXISTS claims (claim_id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER REFERENCES projects(project_id) ON DELETE SET NULL, kind TEXT NOT NULL CHECK (kind IN ('observation', 'claim', 'hypothesis', 'proposal', 'thesis', 'question')), statement TEXT NOT NULL, voice TEXT NOT NULL DEFAULT 'researcher' CHECK (voice IN ('researcher', 'author', 'narrator', 'character', 'other')), voice_name TEXT, against_if TEXT, note TEXT, decision TEXT NOT NULL DEFAULT 'open' CHECK (decision IN ('open', 'accepted', 'disputed', 'rejected')), created_at TEXT NOT NULL, updated_at TEXT, deleted_at TEXT);
            CREATE TABLE IF NOT EXISTS claim_evidence (evidence_id INTEGER PRIMARY KEY AUTOINCREMENT, claim_id INTEGER NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE, stance TEXT NOT NULL CHECK (stance IN ('for', 'against', 'context')), unit_id TEXT REFERENCES analysis_units(unit_id) ON DELETE CASCADE, pattern_id INTEGER REFERENCES analysis_patterns(pattern_id) ON DELETE CASCADE, count_then INTEGER, note TEXT, created_at TEXT NOT NULL, deleted_at TEXT, CHECK ((unit_id IS NULL) <> (pattern_id IS NULL)));
            CREATE INDEX IF NOT EXISTS idx_claim_evidence_claim ON claim_evidence(claim_id);
            CREATE TABLE IF NOT EXISTS claim_links (link_id INTEGER PRIMARY KEY AUTOINCREMENT, source_claim_id INTEGER NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE, target_claim_id INTEGER NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE, relation TEXT NOT NULL CHECK (relation IN ('supports', 'objects', 'depends', 'replies')), created_at TEXT NOT NULL, UNIQUE (source_claim_id, target_claim_id, relation), CHECK (source_claim_id <> target_claim_id));
"""

_ADDED_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "projects": [("deleted_at", "TEXT DEFAULT NULL"), ("updated_at", "TEXT")],
    "corpora": [("deleted_at", "TEXT DEFAULT NULL")],
    "documents": [
        ("corpus_id", "INTEGER REFERENCES corpora(corpus_id) ON DELETE SET NULL"),
        ("deleted_at", "TEXT DEFAULT NULL"),
    ],
    "mentions": [("deleted_at", "TEXT DEFAULT NULL")],
    "taxonomy_profiles": [("deleted_at", "TEXT DEFAULT NULL")],
    "entity_categories": [
        ("profile_id", "INTEGER DEFAULT 1"), ("parent_id", "INTEGER"), ("description", "TEXT"),
        ("color", "TEXT DEFAULT '#808080'"), ("icon", "TEXT DEFAULT '📦'"),
        ("is_default", "INTEGER NOT NULL DEFAULT 0"),
    ],
    "relationship_types": [
        ("profile_id", "INTEGER DEFAULT 1"), ("group_name", "TEXT DEFAULT 'General'"),
        ("description", "TEXT"), ("directed", "INTEGER NOT NULL DEFAULT 1"),
        ("is_default", "INTEGER NOT NULL DEFAULT 0"),
    ],
    "entities": [
        ("profile_id", "INTEGER DEFAULT 1"), ("alt_names", "TEXT"), ("transliteration", "TEXT"),
        ("description", "TEXT"), ("notes", "TEXT"), ("doc_id", "TEXT"),
        ("latitude", "REAL"), ("longitude", "REAL"),
        ("geometry_type", "TEXT DEFAULT 'Point'"), ("location_status", "TEXT DEFAULT 'Uncertain'"),
        ("deleted_at", "TEXT DEFAULT NULL"), ("geometry_json", "TEXT"), ("coordinate_source", "TEXT"),
        ("auto_suggest", "INTEGER DEFAULT 1"),
    ],
    "relationships": [
        ("description", "TEXT"), ("evidence_passage_id", "TEXT"), ("doc_id", "TEXT"),
        ("note", "TEXT"), ("confidence", "TEXT"), ("deleted_at", "TEXT DEFAULT NULL"),
        ("research_assessment", "TEXT DEFAULT 'unassessed'"),
    ],
    "evidence_bundles": [
        ("source_type", "TEXT"), ("source_identifier", "TEXT"), ("author", "TEXT"),
        ("source_title", "TEXT"), ("publisher", "TEXT"), ("publication_year", "TEXT"),
        ("page_reference", "TEXT"), ("url", "TEXT"), ("access_date", "TEXT"),
        ("verification_status", "TEXT DEFAULT 'unverified'"), ("researcher_note", "TEXT"),
        ("deleted_at", "TEXT DEFAULT NULL"),
    ],
}

# FTS5's default unicode61 tokenizer treats Bengali vowel signs (Mc/Mn marks),
# the virama and ZWJ/ZWNJ as separators, which splits ইছামতী into fragments
# and makes a search for "ইছা" match it. These characters are declared token
# characters so a Bengali word stays one token.
_FTS_TOKENCHARS = "".join(chr(c) for c in (
    0x0981, 0x0982, 0x0983, 0x09BC, 0x09BE, 0x09BF, 0x09C0, 0x09C1, 0x09C2, 0x09C3, 0x09C4,
    0x09C7, 0x09C8, 0x09CB, 0x09CC, 0x09CD, 0x09D7, 0x09E2, 0x09E3, 0x200C, 0x200D,
))
_FTS_DDL = (
    "CREATE VIRTUAL TABLE IF NOT EXISTS passage_search USING fts5("
    "passage_id UNINDEXED, doc_id UNINDEXED, plain_text, "
    f"tokenize=\"unicode61 tokenchars '{_FTS_TOKENCHARS}'\")"
)


def _execute_script(conn: sqlite3.Connection, script: str) -> None:
    """Run a multi-statement script INSIDE the caller's transaction.

    ``Connection.executescript`` commits first and then autocommits each
    statement, which would make a migration non-atomic.
    """
    buffer = ""
    for line in script.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            statement = buffer.strip()
            if statement:
                conn.execute(statement)
            buffer = ""
    if buffer.strip():
        raise ValueError("Incomplete SQL statement in schema script.")


def _existing_columns(conn: sqlite3.Connection, table: str) -> set[str] | None:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {r[1] for r in rows} if rows else None


def _needs_migration(path: Path) -> tuple[bool, int]:
    """Inspect an existing database READ-ONLY. Returns (needs_migration, user_version).

    A file with no tables never needs a backup. A database stamped as current
    but missing columns still counts (it was left half-upgraded by older code).
    """
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        has_tables = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0] > 0
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if not has_tables:
            return False, version
        if version < SCHEMA_VERSION:
            return True, version
        for table, columns in _ADDED_COLUMNS.items():
            existing = _existing_columns(conn, table)
            if existing is not None and any(name not in existing for name, _ in columns):
                return True, version
        return False, version
    finally:
        conn.close()


def _backup_database(path: Path, version: int) -> Path:
    """Write a verified copy of *path* next to it (online backup API) and return it.

    The suffix is preserved so ``*.db`` in .gitignore also covers backups.
    Raises, and so aborts the migration, if the copy fails an integrity check.
    """
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = path.with_name(f"{path.stem}.backup-{stamp}-v{version}{path.suffix}")
    source = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        dest = sqlite3.connect(target)
        try:
            source.backup(dest)
            result = dest.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            dest.close()
    finally:
        source.close()
    if result != "ok":
        target.unlink(missing_ok=True)
        raise RuntimeError(f"Backup integrity check failed for {target}: {result}")
    return target


def _apply_added_columns(conn: sqlite3.Connection) -> None:
    for table, columns in _ADDED_COLUMNS.items():
        existing = _existing_columns(conn, table) or set()
        for name, definition in columns:
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def _seed_defaults(conn: sqlite3.Connection) -> None:
    """Create the default project/corpus/taxonomy only where nothing exists yet.

    Existing researcher data is adopted, never duplicated or overwritten.
    """
    now = utc_now()
    if conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0:
        conn.execute("INSERT INTO projects (name, description, created_at) VALUES (?, ?, ?)",
                     ("Default Project", "Automatically created.", now))
    if conn.execute("SELECT COUNT(*) FROM corpora").fetchone()[0] == 0:
        first = conn.execute("SELECT project_id FROM projects ORDER BY project_id LIMIT 1").fetchone()[0]
        conn.execute("INSERT INTO corpora (project_id, name, description, created_at) VALUES (?, ?, ?, ?)",
                     (first, "Default Corpus", "Automatically created.", now))
    # Documents imported before the project/corpus hierarchy have no corpus.
    # Runs every time, not only when the projects table was empty.
    default_corpus = conn.execute("SELECT corpus_id FROM corpora ORDER BY corpus_id LIMIT 1").fetchone()[0]
    conn.execute("UPDATE documents SET corpus_id = ? WHERE corpus_id IS NULL", (default_corpus,))

    if conn.execute("SELECT COUNT(*) FROM taxonomy_profiles").fetchone()[0] == 0:
        conn.execute("INSERT INTO taxonomy_profiles (name, description, created_at) VALUES (?, ?, ?)",
                     ("General DH Profile", "Default categories", now))
        pid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        # Legacy (pre-profile) databases already hold categories and relationship
        # types: adopt them into the new profile instead of adding a second copy.
        if conn.execute("SELECT COUNT(*) FROM entity_categories").fetchone()[0] == 0:
            for name, desc in DEFAULT_CATEGORIES:
                conn.execute("INSERT INTO entity_categories (profile_id, name, description, is_default) VALUES (?, ?, ?, 1)", (pid, name, desc))
        if conn.execute("SELECT COUNT(*) FROM relationship_types").fetchone()[0] == 0:
            for name, desc, directed in DEFAULT_RELATIONSHIP_TYPES:
                conn.execute("INSERT INTO relationship_types (profile_id, name, description, directed, is_default) VALUES (?, ?, ?, ?, 1)", (pid, name, desc, directed))
        for table in ("entity_categories", "relationship_types", "entities"):
            conn.execute(f"UPDATE {table} SET profile_id = ? WHERE profile_id IS NULL OR profile_id NOT IN (SELECT profile_id FROM taxonomy_profiles)", (pid,))


# Indexes for the lookups the app makes most often. Created after the added columns exist, so the
# same list serves a new database and one upgraded from any older release.
_INDEXES = [
    ("idx_documents_corpus", "documents", "corpus_id"),
    ("idx_entities_profile", "entities", "profile_id, deleted_at"),
    ("idx_mentions_entity", "mentions", "entity_id, deleted_at"),
    ("idx_mentions_passage", "mentions", "passage_id"),
    ("idx_mentions_doc", "mentions", "doc_id, deleted_at"),
    ("idx_relationships_source", "relationships", "source_entity_id"),
    ("idx_relationships_target", "relationships", "target_entity_id"),
    ("idx_relationships_doc", "relationships", "doc_id"),
    ("idx_evidence_relationship", "evidence_bundles", "relationship_id"),
    ("idx_candidates_doc", "entity_candidates", "doc_id, review_status, surface_form"),
    ("idx_candidates_passage", "entity_candidates", "passage_id"),
    ("idx_identifiers_entity", "entity_identifiers", "entity_id"),
    ("idx_audit_record", "audit_log", "record_type, record_id"),
]


def _ensure_indexes(conn: sqlite3.Connection) -> None:
    for name, table, columns in _INDEXES:
        conn.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {table}({columns})")


def _rebuild_name_unique(conn: sqlite3.Connection) -> None:
    """Databases from before taxonomy profiles have UNIQUE(name) on categories and relationship types,
    which stops a second profile from using the same name. SQLite can only change that by rebuilding
    the table. Foreign keys must be off (init_db sees to it) and are checked afterwards."""
    for table, key in (("entity_categories", "category_id"), ("relationship_types", "type_id")):
        unique = []
        for row in conn.execute(f"PRAGMA index_list({table})").fetchall():
            if row[2] and row[3] == "u":
                unique.append([r[2] for r in conn.execute(f"PRAGMA index_info('{row[1]}')").fetchall()])
        if ["profile_id", "name"] in unique and ["name"] not in unique:
            continue
        ddl = next(s for s in _BASE_SCHEMA.splitlines() if f"CREATE TABLE IF NOT EXISTS {table} " in s)
        conn.execute(ddl.strip().rstrip(";").replace(f"IF NOT EXISTS {table} ", f"{table}_new ", 1))
        new = [r[1] for r in conn.execute(f"PRAGMA table_info({table}_new)").fetchall()]
        old = _existing_columns(conn, table)
        extra = [r for r in conn.execute(f"PRAGMA table_info({table})").fetchall() if r[1] not in new]
        for r in extra:                                        # a column this version does not know is kept, never dropped
            conn.execute(f'ALTER TABLE {table}_new ADD COLUMN "{r[1]}" {r[2]}')
        cols = [c for c in new if c in old] + [r[1] for r in extra]
        values = [f"COALESCE({c}, 0)" if c == "is_default" else f"COALESCE({c}, 1)" if c == "directed" else f'"{c}"' for c in cols]
        names = ", ".join(f'"{c}"' for c in cols)
        conn.execute(f"INSERT INTO {table}_new ({names}) SELECT {', '.join(values)} FROM {table} ORDER BY {key}")
        conn.execute(f"DROP TABLE {table}")
        conn.execute(f"ALTER TABLE {table}_new RENAME TO {table}")


def _restore_source_offsets(conn: sqlite3.Connection) -> None:
    """Before schema 9 a text correction also moved passages.char_start/char_end, although these index
    documents.source_text, which a correction never changes. Take those moves back."""
    if not _existing_columns(conn, "text_edits"):
        return
    for e in conn.execute("""SELECT e.doc_id, e.passage_id, p.sequence, LENGTH(e.new_text) - LENGTH(e.old_text) AS delta
                             FROM text_edits e JOIN passages p ON p.passage_id = e.passage_id WHERE e.undone_at IS NULL""").fetchall():
        conn.execute("UPDATE passages SET char_end = char_end - ? WHERE passage_id = ?", (e["delta"], e["passage_id"]))
        conn.execute("UPDATE passages SET char_start = char_start - ?, char_end = char_end - ? WHERE doc_id = ? AND sequence > ?",
                     (e["delta"], e["delta"], e["doc_id"], e["sequence"]))


def _clear_empty_marks(conn: sqlite3.Connection) -> None:
    """Marks left with no text when their word was deleted (before schema 9) go to the trash, with a record."""
    for r in conn.execute("SELECT mention_id FROM mentions WHERE deleted_at IS NULL AND char_start IS NOT NULL AND char_start >= char_end").fetchall():
        conn.execute("UPDATE mentions SET deleted_at = ? WHERE mention_id = ?", (utc_now(), r[0]))
        log_audit(conn, "mentions", r[0], "soft_deleted", new_value="its text had been deleted by a correction", origin="migration")


def _ensure_search_index(conn: sqlite3.Connection, rebuild: bool = False) -> None:
    """Create the FTS5 index with the Bengali-aware tokenizer and backfill it.

    The index is derived data (``passages`` is the source of truth), so an index
    built by an older release with the default tokenizer is simply rebuilt.
    """
    row = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'passage_search'").fetchone()
    if row is not None and (rebuild or "tokenchars" not in (row[0] or "")):
        conn.execute("DROP TABLE passage_search")
    conn.execute(_FTS_DDL)
    passages = conn.execute("SELECT COUNT(*) FROM passages").fetchone()[0]
    indexed = conn.execute("SELECT COUNT(*) FROM passage_search").fetchone()[0]
    if passages != indexed:
        conn.execute("DELETE FROM passage_search")
        conn.executemany("INSERT INTO passage_search (passage_id, doc_id, plain_text) VALUES (?, ?, ?)",
                         ((r[0], r[1], search_form(r[2])) for r in conn.execute("SELECT passage_id, doc_id, plain_text FROM passages").fetchall()))


def init_db(db_path: str | Path | None = None) -> Path | None:
    """Create or upgrade the database. Idempotent.

    Returns the path of the pre-migration backup if one was written, else None.
    An existing database that needs upgrading is backed up FIRST (and the
    upgrade is refused if the backup fails), then migrated inside a single
    transaction: every change is applied or none is.
    """
    path = Path(db_path) if db_path is not None else DB_PATH
    backup_path: Path | None = None
    if path.exists() and path.stat().st_size > 0:
        needs, version = _needs_migration(path)
        if needs:
            backup_path = _backup_database(path, version)
            logger.info("Backed up %s to %s before migration (user_version %s -> %s).",
                        path, backup_path, version, SCHEMA_VERSION)
    with get_connection(path) as conn:
        conn.execute("PRAGMA foreign_keys = OFF")             # needed to rebuild a table; checked before the commit
        conn.execute("BEGIN IMMEDIATE")
        old_version = conn.execute("PRAGMA user_version").fetchone()[0]
        already_broken = {tuple(r)[:3] for r in conn.execute("PRAGMA foreign_key_check").fetchall()} if old_version < SCHEMA_VERSION else set()
        _execute_script(conn, _BASE_SCHEMA)
        _apply_added_columns(conn)
        _seed_defaults(conn)
        if old_version < 9:
            _rebuild_name_unique(conn)
            _restore_source_offsets(conn)
            _clear_empty_marks(conn)
        _ensure_indexes(conn)
        _ensure_search_index(conn, rebuild=old_version < 9)
        if old_version < SCHEMA_VERSION:
            broken = {tuple(r)[:3] for r in conn.execute("PRAGMA foreign_key_check").fetchall()} - already_broken
            if broken:
                raise sqlite3.IntegrityError(f"The upgrade would break links in: {sorted({b[0] for b in broken})}. Nothing was changed.")
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    return backup_path

def log_audit(conn, record_type, record_id, operation, old_value=None, new_value=None, origin="ui"):
    conn.execute(
        "INSERT INTO audit_log (record_type, record_id, operation, old_value, new_value, timestamp, origin) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (record_type, record_id, operation, old_value, new_value, utc_now(), origin))

def _next_sequential_id(conn, table, column, prefix, width) -> str:
    """The number after the highest in use. Compared as numbers: as text, DOC-999 sorts after DOC-1000."""
    top = conn.execute(f"SELECT MAX(CAST(SUBSTR({column}, ?) AS INTEGER)) FROM {table} WHERE {column} LIKE ?",
                       (len(prefix) + 2, f"{prefix}-%")).fetchone()[0]
    return f"{prefix}-{(top or 0) + 1:0{width}d}"

def _new_random_id(conn, table, column, prefix) -> str:
    """A 64-bit random ID, checked against the table. IDs made by older versions (32-bit) stay valid."""
    while True:
        new = f"{prefix}-{uuid.uuid4().hex[:16].upper()}"
        if conn.execute(f"SELECT 1 FROM {table} WHERE {column} = ?", (new,)).fetchone() is None:
            return new

def next_doc_id(conn): return _next_sequential_id(conn, "documents", "doc_id", "DOC", 3)
def next_entity_id(conn): return _next_sequential_id(conn, "entities", "entity_id", "ENT", 6)
def next_mention_id(conn): return _new_random_id(conn, "mentions", "mention_id", "MEN")
def next_relationship_id(conn): return _new_random_id(conn, "relationships", "relationship_id", "REL")

def save_document(conn, *, title, original_filename, source_text, passages, language=None, author=None, publication_info=None, corpus_id=None) -> str:
    file_hash = hashlib.sha256(source_text.encode("utf-8")).hexdigest()
    existing = conn.execute("SELECT doc_id FROM documents WHERE file_hash = ?", (file_hash,)).fetchone()
    if existing is not None:
        raise DuplicateDocumentError(existing["doc_id"])
    doc_id = next_doc_id(conn)
    conn.execute("INSERT INTO documents (doc_id, corpus_id, title, original_filename, file_hash, language, author, publication_info, source_text, import_date) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (doc_id, corpus_id, title, original_filename, file_hash, language, author, publication_info, source_text, utc_now()))
    rows, search_rows = [], []
    for seq, p in enumerate(passages, start=1):
        pid = f"{doc_id}-P{seq:03d}"
        rows.append((pid, doc_id, p["passage_type"], seq, p.get("heading_level"), p.get("heading_path") or "", p["text"], p["plain_text"], p["char_start"], p["char_end"], p["content_hash"]))
        search_rows.append((pid, doc_id, search_form(p["plain_text"])))
    conn.executemany("INSERT INTO passages (passage_id, doc_id, passage_type, sequence, heading_level, heading_path, text, plain_text, char_start, char_end, content_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    conn.executemany("INSERT INTO passage_search (passage_id, doc_id, plain_text) VALUES (?, ?, ?)", search_rows)
    return doc_id

def get_projects(conn, include_deleted=False):
    q = "SELECT * FROM projects" + ("" if include_deleted else " WHERE deleted_at IS NULL") + " ORDER BY project_id"
    return conn.execute(q).fetchall()
def create_project(conn, name, description):
    conn.execute("INSERT INTO projects (name, description, created_at) VALUES (?, ?, ?)", (name, description, utc_now()))
    return conn.execute("SELECT last_insert_rowid()").fetchone()[0]
def get_corpora(conn, project_id, include_deleted=False):
    q = "SELECT * FROM corpora WHERE project_id=?" + ("" if include_deleted else " AND deleted_at IS NULL") + " ORDER BY corpus_id"
    return conn.execute(q, (project_id,)).fetchall()
def create_corpus(conn, project_id, name, description):
    conn.execute("INSERT INTO corpora (project_id, name, description, created_at) VALUES (?, ?, ?, ?)", (project_id, name, description, utc_now()))
    return conn.execute("SELECT last_insert_rowid()").fetchone()[0]

def save_mention(conn, *, entity_id, doc_id, passage_id, surface_form, char_start, char_end, note=None) -> str:
    passage = conn.execute("SELECT plain_text FROM passages WHERE passage_id = ?", (passage_id,)).fetchone()
    if not passage:
        raise ValueError("Passage not found.")
    text = passage["plain_text"]
    if char_start < 0 or char_end > len(text) or char_start >= char_end:
        raise OffsetValidationError("Offsets out of bounds.")
    actual_surface = text[char_start:char_end]
    if actual_surface != surface_form:
        raise OffsetValidationError(f"Offset mismatch! Text at [{char_start}:{char_end}] is '{actual_surface}', expected '{surface_form}'.")
    duplicate = conn.execute(
        "SELECT mention_id FROM mentions WHERE entity_id = ? AND passage_id = ? AND char_start = ? AND char_end = ? AND deleted_at IS NULL",
        (entity_id, passage_id, char_start, char_end)).fetchone()
    if duplicate is not None:
        raise DuplicateMentionError(f"This entity is already linked to this span as {duplicate['mention_id']}.")
    trashed = conn.execute("SELECT mention_id FROM mentions WHERE entity_id = ? AND passage_id = ? AND char_start = ? AND char_end = ? AND deleted_at IS NOT NULL",
                           (entity_id, passage_id, char_start, char_end)).fetchone()
    if trashed:  # the same annotation was deleted earlier (e.g. before a text correction): restore it
        conn.execute("UPDATE mentions SET deleted_at = NULL, surface_form = ?, note = COALESCE(?, note) WHERE mention_id = ?",
                     (surface_form, note, trashed["mention_id"]))
        log_audit(conn, "mentions", trashed["mention_id"], "restored", None, surface_form)
        return trashed["mention_id"]
    mention_id = next_mention_id(conn)
    conn.execute("INSERT INTO mentions (mention_id, entity_id, doc_id, passage_id, surface_form, char_start, char_end, note, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (mention_id, entity_id, doc_id, passage_id, surface_form, char_start, char_end, note, utc_now()))
    return mention_id

def get_mentions_for_document(conn, doc_id): return conn.execute("SELECT * FROM mentions WHERE doc_id = ? AND char_start IS NOT NULL AND deleted_at IS NULL", (doc_id,)).fetchall()
def get_candidates_paginated(conn, doc_id, limit=10, offset=0, min_confidence=0.0):
    return conn.execute("SELECT c.*, p.plain_text as passage_text, cat.name as suggested_category_name FROM entity_candidates c JOIN passages p ON c.passage_id = p.passage_id LEFT JOIN entity_categories cat ON c.suggested_category_id = cat.category_id WHERE c.doc_id = ? AND c.review_status = 'pending' AND COALESCE(c.confidence_score, 0) >= ? ORDER BY c.confidence_score DESC, c.passage_id, c.char_start LIMIT ? OFFSET ?", (doc_id, min_confidence, limit, offset)).fetchall()
def count_candidates(conn, doc_id, min_confidence=0.0):
    return conn.execute("SELECT COUNT(*) FROM entity_candidates WHERE doc_id = ? AND review_status = 'pending' AND COALESCE(confidence_score, 0) >= ?", (doc_id, min_confidence)).fetchone()[0]
def get_rejected_surfaces(conn):
    """Every span text the researcher has rejected, in any document (used so it is not proposed again)."""
    return {r[0] for r in conn.execute("SELECT DISTINCT surface_form FROM entity_candidates WHERE review_status = 'rejected'")}
def reject_pending_by_surface(conn, doc_id, surface_form):
    """Reject every still-pending suggestion in this document whose text is exactly `surface_form`."""
    return conn.execute("UPDATE entity_candidates SET review_status = 'rejected' WHERE doc_id = ? AND review_status = 'pending' AND surface_form = ?", (doc_id, surface_form)).rowcount
def count_pending_by_surface(conn, doc_id, surface_form):
    return conn.execute("SELECT COUNT(*) FROM entity_candidates WHERE doc_id = ? AND review_status = 'pending' AND surface_form = ?", (doc_id, surface_form)).fetchone()[0]
def clear_pending_candidates(conn, doc_id):
    """Delete machine suggestions that nobody has reviewed yet. Accepted/rejected ones and all mentions are kept."""
    return conn.execute("DELETE FROM entity_candidates WHERE doc_id = ? AND review_status = 'pending'", (doc_id,)).rowcount
def update_candidate_status(conn, candidate_id, status):
    conn.execute("UPDATE entity_candidates SET review_status = ? WHERE candidate_id = ?", (status, candidate_id))

def list_documents(conn, corpus_id=None, include_deleted=False):
    query = "SELECT doc_id, title, original_filename, language, author, publication_info, import_date, deleted_at, corpus_id, (SELECT COUNT(*) FROM passages p WHERE p.doc_id = d.doc_id) AS passage_count FROM documents d WHERE 1=1"
    params = []
    if not include_deleted: query += " AND deleted_at IS NULL"
    if corpus_id: query += " AND corpus_id = ?"; params.append(corpus_id)
    query += " ORDER BY LENGTH(doc_id), doc_id"
    return conn.execute(query, params).fetchall()
def update_document_metadata(conn, doc_id, title, author, language, publication_info):
    conn.execute("UPDATE documents SET title = ?, author = ?, language = ?, publication_info = ? WHERE doc_id = ?", (title, author, language, publication_info, doc_id))
def soft_delete_document(conn, doc_id): conn.execute("UPDATE documents SET deleted_at = ? WHERE doc_id = ?", (utc_now(), doc_id))
def restore_document(conn, doc_id): conn.execute("UPDATE documents SET deleted_at = NULL WHERE doc_id = ?", (doc_id,))
def _purge_document(conn, doc_id: str) -> dict:
    """Irreversibly remove one document and everything that only exists because of it.

    Removed: passages, FTS rows, mentions, entity candidates, and relationships
    scoped to the document together with their evidence. KEPT: entities (they are
    project-wide research objects; their ``doc_id`` pointer is cleared) and
    relationships scoped to other documents. Returns counts for the audit log.
    The caller is responsible for taking a backup first.
    """
    counts = {
        "passages": conn.execute("SELECT COUNT(*) FROM passages WHERE doc_id=?", (doc_id,)).fetchone()[0],
        "mentions": conn.execute("SELECT COUNT(*) FROM mentions WHERE doc_id=?", (doc_id,)).fetchone()[0],
        "relationships": conn.execute("SELECT COUNT(*) FROM relationships WHERE doc_id=?", (doc_id,)).fetchone()[0],
    }
    conn.execute("DELETE FROM evidence_bundles WHERE relationship_id IN (SELECT relationship_id FROM relationships WHERE doc_id=?)", (doc_id,))
    conn.execute("DELETE FROM relationships WHERE doc_id=?", (doc_id,))
    conn.execute("UPDATE relationships SET evidence_passage_id=NULL WHERE evidence_passage_id IN (SELECT passage_id FROM passages WHERE doc_id=?)", (doc_id,))
    conn.execute("UPDATE entities SET doc_id=NULL WHERE doc_id=?", (doc_id,))
    conn.execute("DELETE FROM entity_candidates WHERE doc_id=?", (doc_id,))
    conn.execute("DELETE FROM passage_search WHERE doc_id=?", (doc_id,))
    conn.execute("DELETE FROM documents WHERE doc_id=?", (doc_id,))  # cascades passages and mentions
    return counts

def permanent_delete_document(conn, doc_id):
    if conn.execute("SELECT 1 FROM documents WHERE doc_id=?", (doc_id,)).fetchone() is None:
        raise ValueError(f"Document not found: {doc_id}")
    counts = _purge_document(conn, doc_id)
    log_audit(conn, "documents", doc_id, "permanently_deleted", new_value=str(counts))
def delete_document(conn, doc_id): permanent_delete_document(conn, doc_id)
def get_document(conn, doc_id): return conn.execute("SELECT * FROM documents WHERE doc_id = ?", (doc_id,)).fetchone()
def get_passages(conn, doc_id): return conn.execute("SELECT * FROM passages WHERE doc_id = ? ORDER BY sequence", (doc_id,)).fetchall()
def get_passages_paginated(conn, doc_id, limit, offset): return conn.execute("SELECT * FROM passages WHERE doc_id = ? ORDER BY sequence LIMIT ? OFFSET ?", (doc_id, limit, offset)).fetchall()
def count_passages(conn, doc_id): return conn.execute("SELECT COUNT(*) FROM passages WHERE doc_id = ?", (doc_id,)).fetchone()[0]

def get_profiles(conn): return conn.execute("SELECT * FROM taxonomy_profiles").fetchall()
def get_categories(conn, profile_id): return conn.execute("SELECT * FROM entity_categories WHERE profile_id = ? ORDER BY name", (profile_id,)).fetchall()
def get_relationship_types(conn, profile_id): return conn.execute("SELECT * FROM relationship_types WHERE profile_id = ?", (profile_id,)).fetchall()
def get_entities(conn, profile_id): return conn.execute("SELECT e.*, c.name as category_name FROM entities e JOIN entity_categories c ON e.category_id = c.category_id WHERE e.profile_id = ? AND e.deleted_at IS NULL ORDER BY e.entity_id", (profile_id,)).fetchall()
def get_all_entities_with_stats(conn, profile_id):
    return conn.execute("""
        SELECT e.entity_id, e.canonical_name, e.alt_names, e.description, c.name as category_name, COUNT(m.mention_id) as mention_count
        FROM entities e JOIN entity_categories c ON e.category_id = c.category_id
        LEFT JOIN mentions m ON e.entity_id = m.entity_id AND m.deleted_at IS NULL
        WHERE e.profile_id = ? AND e.deleted_at IS NULL GROUP BY e.entity_id ORDER BY mention_count DESC, e.entity_id
    """, (profile_id,)).fetchall()
def update_entity_details(conn, entity_id, canonical_name, category_id, alt_names, description):
    conn.execute("UPDATE entities SET canonical_name = ?, category_id = ?, alt_names = ?, description = ? WHERE entity_id = ?", (canonical_name, category_id, alt_names, description, entity_id))
def soft_delete_entity(conn, entity_id): conn.execute("UPDATE entities SET deleted_at = ? WHERE entity_id = ?", (utc_now(), entity_id))
def restore_entity(conn, entity_id): conn.execute("UPDATE entities SET deleted_at = NULL WHERE entity_id = ?", (entity_id,))
def get_mentions_for_entity(conn, entity_id):
    return conn.execute("SELECT m.mention_id, m.surface_form, m.char_start, m.char_end, p.passage_id, p.plain_text FROM mentions m JOIN passages p ON m.passage_id = p.passage_id WHERE m.entity_id = ? AND m.deleted_at IS NULL", (entity_id,)).fetchall()
def delete_mention(conn, mention_id): conn.execute("UPDATE mentions SET deleted_at = ? WHERE mention_id = ?", (utc_now(), mention_id))

def database_stats(conn):
    tables = {"documents": "documents WHERE deleted_at IS NULL", "passages": "passages WHERE doc_id IN (SELECT doc_id FROM documents WHERE deleted_at IS NULL)",
              "entities": "entities WHERE deleted_at IS NULL", "mentions": "mentions WHERE deleted_at IS NULL",
              "relationships": "relationships WHERE deleted_at IS NULL", "categories": "entity_categories"}
    return {key: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for key, table in tables.items()}

def bulk_save_candidates(conn, candidates):
    if not candidates: return 0
    new_candidates = []
    for c in candidates:
        existing = conn.execute("SELECT 1 FROM entity_candidates WHERE passage_id = ? AND char_start = ? AND char_end = ?", (c["passage_id"], c["char_start"], c["char_end"])).fetchone()
        # text the researcher has already linked (with or without its case ending) is never suggested again
        linked = conn.execute("SELECT 1 FROM mentions WHERE passage_id = ? AND deleted_at IS NULL AND char_start < ? AND char_end > ?",
                              (c["passage_id"], c["char_end"], c["char_start"])).fetchone()
        if not existing and not linked:
            new_candidates.append((c["doc_id"], c["passage_id"], c["surface_form"], c["char_start"], c["char_end"], c["suggested_category_id"], c["confidence_score"], c["recognition_method"], c["contextual_evidence"], c["created_at"]))
    if new_candidates:
        conn.executemany("INSERT INTO entity_candidates (doc_id, passage_id, surface_form, char_start, char_end, suggested_category_id, confidence_score, recognition_method, contextual_evidence, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", new_candidates)
    return len(new_candidates)

def _fts_phrase(query: str) -> str:
    """Quote user text as one FTS5 phrase. Embedded double quotes are doubled."""
    return '"' + query.replace('"', '""') + '"'

def search_passages_fts(conn, query, doc_id=None):
    """Phrase search over passages of ACTIVE (not soft-deleted) documents."""
    if not query or not query.strip():
        return []
    sql = ("SELECT p.passage_id, p.doc_id, p.passage_type, p.plain_text, p.sequence, p.heading_path "
           "FROM passage_search f JOIN passages p ON f.passage_id = p.passage_id "
           "JOIN documents d ON d.doc_id = p.doc_id "
           "WHERE passage_search MATCH ? AND d.deleted_at IS NULL")
    params = [_fts_phrase(search_form(query.strip()))]
    if doc_id:
        sql += " AND p.doc_id = ?"; params.append(doc_id)
    return conn.execute(sql + " ORDER BY rank", params).fetchall()

# =====================================================================
# PHASE 4 — Projects, Corpora, Profiles, Geometry, Relationship scope
# =====================================================================
def update_project(conn, project_id, name, description):
    if not name.strip(): raise ValueError("Project name cannot be empty.")
    conn.execute("UPDATE projects SET name=?, description=?, updated_at=? WHERE project_id=?", (name.strip(), description.strip() or None, utc_now(), project_id))
    log_audit(conn, "projects", str(project_id), "updated", new_value=name.strip())

def duplicate_project(conn, project_id, new_name):
    src = conn.execute("SELECT * FROM projects WHERE project_id=?", (project_id,)).fetchone()
    if not src: raise ValueError("Source project not found.")
    new_id = create_project(conn, new_name.strip(), src["description"] or "")
    for c in conn.execute("SELECT name, description FROM corpora WHERE project_id=? AND deleted_at IS NULL", (project_id,)).fetchall():
        conn.execute("INSERT INTO corpora (project_id, name, description, created_at) VALUES (?, ?, ?, ?)", (new_id, c["name"], c["description"], utc_now()))
    log_audit(conn, "projects", str(new_id), "created", new_value=f"duplicate of {project_id}")
    return new_id

def soft_delete_project(conn, project_id):
    conn.execute("UPDATE projects SET deleted_at=? WHERE project_id=?", (utc_now(), project_id))
    log_audit(conn, "projects", str(project_id), "soft_deleted")
def restore_project(conn, project_id):
    conn.execute("UPDATE projects SET deleted_at=NULL WHERE project_id=?", (project_id,))
    log_audit(conn, "projects", str(project_id), "restored")
def hard_delete_project(conn, project_id):
    corpus_ids = [r["corpus_id"] for r in conn.execute("SELECT corpus_id FROM corpora WHERE project_id=?", (project_id,)).fetchall()]
    doc_ids = []
    for cid in corpus_ids:
        doc_ids += [r["doc_id"] for r in conn.execute("SELECT doc_id FROM documents WHERE corpus_id=?", (cid,)).fetchall()]
    totals = {"passages": 0, "mentions": 0, "relationships": 0}
    for d in doc_ids:
        for k, v in _purge_document(conn, d).items():
            totals[k] += v
    conn.execute("DELETE FROM corpora WHERE project_id=?", (project_id,))
    conn.execute("DELETE FROM projects WHERE project_id=?", (project_id,))
    log_audit(conn, "projects", str(project_id), "hard_deleted", new_value=f"{len(corpus_ids)} corpora, {len(doc_ids)} docs, {totals}")
def list_projects(conn, include_deleted=False):
    q = "SELECT * FROM projects" + ("" if include_deleted else " WHERE deleted_at IS NULL") + " ORDER BY project_id"
    return conn.execute(q).fetchall()

def update_corpus(conn, corpus_id, name, description):
    if not name.strip(): raise ValueError("Corpus name cannot be empty.")
    conn.execute("UPDATE corpora SET name=?, description=? WHERE corpus_id=?", (name.strip(), description.strip() or None, corpus_id))
def soft_delete_corpus(conn, corpus_id): conn.execute("UPDATE corpora SET deleted_at=? WHERE corpus_id=?", (utc_now(), corpus_id))
def restore_corpus(conn, corpus_id): conn.execute("UPDATE corpora SET deleted_at=NULL WHERE corpus_id=?", (corpus_id,))
def hard_delete_corpus(conn, corpus_id):
    doc_ids = [r["doc_id"] for r in conn.execute("SELECT doc_id FROM documents WHERE corpus_id=?", (corpus_id,)).fetchall()]
    totals = {"passages": 0, "mentions": 0, "relationships": 0}
    for d in doc_ids:
        for k, v in _purge_document(conn, d).items():
            totals[k] += v
    conn.execute("DELETE FROM corpora WHERE corpus_id=?", (corpus_id,))
    log_audit(conn, "corpora", str(corpus_id), "hard_deleted", new_value=f"{len(doc_ids)} docs, {totals}")
def move_document_to_corpus(conn, doc_id, target_corpus_id):
    if not conn.execute("SELECT 1 FROM documents WHERE doc_id=? AND deleted_at IS NULL", (doc_id,)).fetchone():
        raise ValueError("Active document not found.")
    if not conn.execute("SELECT 1 FROM corpora WHERE corpus_id=? AND deleted_at IS NULL", (target_corpus_id,)).fetchone():
        raise ValueError("Target corpus not found.")
    conn.execute("UPDATE documents SET corpus_id=? WHERE doc_id=?", (target_corpus_id, doc_id))
    log_audit(conn, "documents", doc_id, "moved", new_value=f"corpus={target_corpus_id}")

def list_profiles(conn, include_deleted=False):
    q = "SELECT * FROM taxonomy_profiles" + ("" if include_deleted else " WHERE deleted_at IS NULL") + " ORDER BY profile_id"
    return conn.execute(q).fetchall()
def update_profile(conn, profile_id, name, description, is_active):
    if not name.strip(): raise ValueError("Profile name cannot be empty.")
    conn.execute("UPDATE taxonomy_profiles SET name=?, description=?, is_active=? WHERE profile_id=?", (name.strip(), description.strip() or None, int(is_active), profile_id))
    log_audit(conn, "taxonomy_profiles", str(profile_id), "updated", new_value=name.strip())
def soft_delete_profile(conn, profile_id):
    conn.execute("UPDATE taxonomy_profiles SET deleted_at=?, is_active=0 WHERE profile_id=?", (utc_now(), profile_id))
    log_audit(conn, "taxonomy_profiles", str(profile_id), "soft_deleted")
def restore_profile(conn, profile_id): conn.execute("UPDATE taxonomy_profiles SET deleted_at=NULL WHERE profile_id=?", (profile_id,))
def hard_delete_profile(conn, profile_id):
    if conn.execute("SELECT COUNT(*) FROM entities WHERE profile_id=?", (profile_id,)).fetchone()[0] > 0:
        raise ValueError("Cannot permanently delete a profile that still has entities. Soft-delete it instead.")
    conn.execute("DELETE FROM entity_categories WHERE profile_id=?", (profile_id,))
    conn.execute("DELETE FROM relationship_types WHERE profile_id=?", (profile_id,))
    conn.execute("DELETE FROM attribute_definitions WHERE profile_id=?", (profile_id,))
    conn.execute("DELETE FROM taxonomy_profiles WHERE profile_id=?", (profile_id,))
    log_audit(conn, "taxonomy_profiles", str(profile_id), "hard_deleted")

def set_entity_geometry(conn, entity_id, geometry_type, geometry_json, latitude, longitude):
    conn.execute("UPDATE entities SET geometry_type=?, geometry_json=?, latitude=?, longitude=? WHERE entity_id=?", (geometry_type, geometry_json, latitude, longitude, entity_id))
    log_audit(conn, "entities", entity_id, "geometry_updated", new_value=geometry_type)

def list_relationships(conn, *, scope="doc", doc_id=None):
    base = """
        SELECT r.relationship_id, r.source_entity_id, r.target_entity_id,
               s.canonical_name AS source_name, t.canonical_name AS target_name,
               rt.name AS type_name, r.description, r.doc_id, r.confidence,
               r.research_assessment, r.note, r.created_at,
               (SELECT COUNT(*) FROM evidence_bundles e WHERE e.relationship_id = r.relationship_id AND e.deleted_at IS NULL) AS evidence_count
        FROM relationships r
        JOIN entities s ON s.entity_id = r.source_entity_id
        JOIN entities t ON t.entity_id = r.target_entity_id
        JOIN relationship_types rt ON rt.type_id = r.type_id
        WHERE r.deleted_at IS NULL
    """
    params = []
    if scope == "doc" and doc_id:
        base += " AND r.doc_id = ?"; params.append(doc_id)
    elif scope == "unassigned":
        base += " AND r.doc_id IS NULL"
    base += " ORDER BY r.created_at DESC"
    return conn.execute(base, params).fetchall()

def get_relationships(conn, *, doc_id=None, unscoped_only=False):
    """Active relationships whose two entities are both active (for graphs and exports)."""
    rows = list_relationships(conn, scope="unassigned" if unscoped_only else ("doc" if doc_id else "all"), doc_id=doc_id)
    active = {r["entity_id"] for r in conn.execute("SELECT entity_id FROM entities WHERE deleted_at IS NULL")}
    return [r for r in rows if r["source_entity_id"] in active and r["target_entity_id"] in active]

def save_relationship(conn, source_id, target_id, type_id, description, doc_id=None, confidence=None, research_assessment="unassessed"):
    if source_id == target_id: raise ValueError("A relationship must connect two different entities.")
    rel_id = next_relationship_id(conn)
    if confidence not in {"low", "medium", "high", None}:
        confidence = None
    conn.execute("INSERT INTO relationships (relationship_id, source_entity_id, target_entity_id, type_id, description, doc_id, confidence, research_assessment, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (rel_id, source_id, target_id, type_id, description, doc_id, confidence, research_assessment, utc_now()))
    log_audit(conn, "relationships", rel_id, "created", new_value=f"{source_id}->{target_id} [{research_assessment}]")
    return rel_id
def update_relationship(conn, rel_id, source_id, target_id, type_id, description, doc_id=None, confidence=None, research_assessment="unassessed"):
    if source_id == target_id: raise ValueError("A relationship must connect two different entities.")
    if confidence not in {"low", "medium", "high", None}: confidence = None
    cur = conn.execute("UPDATE relationships SET source_entity_id=?, target_entity_id=?, type_id=?, description=?, doc_id=?, confidence=?, research_assessment=? WHERE relationship_id=? AND deleted_at IS NULL",
                       (source_id, target_id, type_id, description, doc_id, confidence, research_assessment, rel_id))
    if cur.rowcount != 1: raise ValueError(f"Active relationship not found: {rel_id}")
    log_audit(conn, "relationships", rel_id, "updated", new_value=f"doc_id={doc_id}, assessment={research_assessment}")
def soft_delete_relationship(conn, rel_id):
    cur = conn.execute("UPDATE relationships SET deleted_at=? WHERE relationship_id=? AND deleted_at IS NULL", (utc_now(), rel_id))
    if cur.rowcount != 1: raise ValueError(f"Active relationship not found: {rel_id}")
    log_audit(conn, "relationships", rel_id, "soft_deleted")
def restore_relationship(conn, rel_id):
    cur = conn.execute("UPDATE relationships SET deleted_at=NULL WHERE relationship_id=? AND deleted_at IS NOT NULL", (rel_id,))
    if cur.rowcount != 1: raise ValueError(f"Deleted relationship not found: {rel_id}")
    log_audit(conn, "relationships", rel_id, "restored")
def delete_relationship(conn, rel_id): conn.execute("DELETE FROM relationships WHERE relationship_id = ?", (rel_id,))

def permanent_delete_entity(conn, entity_id) -> dict:
    """Remove an entity that is already in the trash, with everything attached to it. Irreversible:
    the caller takes a backup first. Map features and texts are kept; only their link is cleared."""
    row = conn.execute("SELECT * FROM entities WHERE entity_id=? AND deleted_at IS NOT NULL", (entity_id,)).fetchone()
    if row is None:
        raise ValueError(f"Entity is not in the trash: {entity_id}")
    rels = "SELECT relationship_id FROM relationships WHERE source_entity_id=? OR target_entity_id=?"
    counts = {"mentions": conn.execute("SELECT COUNT(*) FROM mentions WHERE entity_id=?", (entity_id,)).fetchone()[0],
              "relationships": conn.execute(f"SELECT COUNT(*) FROM ({rels})", (entity_id, entity_id)).fetchone()[0]}
    conn.execute(f"DELETE FROM evidence_bundles WHERE relationship_id IN ({rels})", (entity_id, entity_id))
    conn.execute("DELETE FROM relationships WHERE source_entity_id=? OR target_entity_id=?", (entity_id, entity_id))
    conn.execute("DELETE FROM mentions WHERE entity_id=?", (entity_id,))
    if _existing_columns(conn, "entity_external_data"):
        conn.execute("DELETE FROM entity_external_data WHERE entity_id=?", (entity_id,))
    conn.execute("DELETE FROM entities WHERE entity_id=?", (entity_id,))
    log_audit(conn, "entities", entity_id, "permanently_deleted", old_value=json.dumps(dict(row), ensure_ascii=False), new_value=str(counts))
    return counts

def permanent_delete_relationship(conn, rel_id):
    """Remove a relationship that is already in the trash, with its evidence. Irreversible."""
    row = conn.execute("SELECT relationship_id, source_entity_id, target_entity_id, type_id, doc_id FROM relationships "
                       "WHERE relationship_id=? AND deleted_at IS NOT NULL", (rel_id,)).fetchone()
    if row is None:
        raise ValueError(f"Relationship is not in the trash: {rel_id}")
    conn.execute("DELETE FROM evidence_bundles WHERE relationship_id=?", (rel_id,))
    conn.execute("DELETE FROM relationships WHERE relationship_id=?", (rel_id,))
    log_audit(conn, "relationships", rel_id, "permanently_deleted", old_value=json.dumps(dict(row), ensure_ascii=False))

def get_evidence_for_relationship(conn, rel_id):
    return conn.execute("SELECT * FROM evidence_bundles WHERE relationship_id=? AND deleted_at IS NULL ORDER BY evidence_id", (rel_id,)).fetchall()
def add_evidence_bundle(conn, rel_id, domain, source_text, context="", *, source_type=None, source_identifier=None, author=None, source_title=None, publisher=None, publication_year=None, page_reference=None, url=None, access_date=None, verification_status="unverified", researcher_note=None):
    if not source_text or not source_text.strip(): raise ValueError("Evidence source text cannot be empty.")
    if verification_status not in {"unverified", "checked", "corroborated", "contested", "rejected"}:
        raise ValueError(f"Invalid verification status: {verification_status}")
    if publication_year is not None:
        publication_year = str(publication_year).strip() or None  # TEXT column: allows "c. 1998", "1998-99"
    conn.execute("INSERT INTO evidence_bundles (relationship_id, evidence_domain, source_text, context, created_at, source_type, source_identifier, author, source_title, publisher, publication_year, page_reference, url, access_date, verification_status, researcher_note) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (rel_id, domain, source_text.strip(), context, utc_now(), source_type, source_identifier, author, source_title, publisher, publication_year, page_reference, url, access_date, verification_status, researcher_note))
    ev_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    log_audit(conn, "evidence_bundles", str(ev_id), "created", new_value=f"rel={rel_id}")
    return ev_id
def update_evidence_bundle(conn, evidence_id, **kwargs):
    allowed = {"evidence_domain", "source_text", "context", "source_type", "source_identifier", "author", "source_title", "publisher", "publication_year", "page_reference", "url", "access_date", "verification_status", "researcher_note"}
    updates = {k: v for k, v in kwargs.items() if k in allowed}
    if not updates: return
    sets = ", ".join(f"{k}=?" for k in updates)
    conn.execute(f"UPDATE evidence_bundles SET {sets} WHERE evidence_id=? AND deleted_at IS NULL", list(updates.values()) + [evidence_id])
    log_audit(conn, "evidence_bundles", str(evidence_id), "updated", new_value=str(updates))
def soft_delete_evidence(conn, evidence_id):
    conn.execute("UPDATE evidence_bundles SET deleted_at=? WHERE evidence_id=? AND deleted_at IS NULL", (utc_now(), evidence_id))
    log_audit(conn, "evidence_bundles", str(evidence_id), "soft_deleted")
def delete_evidence_bundle(conn, evidence_id): conn.execute("DELETE FROM evidence_bundles WHERE evidence_id = ?", (evidence_id,))

def save_category(conn, *, profile_id, name, description, parent_id=None):
    conn.execute("INSERT INTO entity_categories (profile_id, parent_id, name, description) VALUES (?, ?, ?, ?)", (profile_id, parent_id, name, description))
    return conn.execute("SELECT last_insert_rowid()").fetchone()[0]
def save_relationship_type(conn, *, profile_id, group_name, name, description, directed):
    conn.execute("INSERT INTO relationship_types (profile_id, group_name, name, description, directed) VALUES (?, ?, ?, ?, ?)", (profile_id, group_name, name, description, directed))
    return conn.execute("SELECT last_insert_rowid()").fetchone()[0]
def save_attribute_definition(conn, *, profile_id, target_table, category_id, name, data_type, description):
    conn.execute("INSERT INTO attribute_definitions (profile_id, target_table, category_id, name, data_type, description) VALUES (?, ?, ?, ?, ?, ?)", (profile_id, target_table, category_id, name, data_type, description))
    return conn.execute("SELECT last_insert_rowid()").fetchone()[0]
def get_attribute_definitions(conn, profile_id): return conn.execute("SELECT * FROM attribute_definitions WHERE profile_id = ?", (profile_id,)).fetchall()

# =====================================================================
# PHASE 4 — Linked Data / External Authority Reconciliation
# =====================================================================
def init_external_authorities(conn):
    if conn.execute("SELECT COUNT(*) FROM external_authorities").fetchone()[0] == 0:
        now = utc_now()
        conn.execute("INSERT INTO external_authorities (provider_name, namespace, base_uri, enabled, attribution, created_at) VALUES (?, ?, ?, ?, ?, ?), (?, ?, ?, ?, ?, ?)",
                     ("Wikidata", "wikidata", "http://www.wikidata.org/entity/", 1, "Wikidata is a free and open knowledge base.", now,
                      "GeoNames", "geonames", "http://sws.geonames.org/", 1, "GeoNames is a geographical database.", now))
def get_enabled_authorities(conn): return conn.execute("SELECT * FROM external_authorities WHERE enabled = 1").fetchall()
def add_entity_identifier(conn, entity_id, authority_id, external_identifier, external_uri, external_label, match_status="accepted", researcher_note=""):
    existing = conn.execute("SELECT identifier_id FROM entity_identifiers WHERE entity_id=? AND authority_id=? AND external_identifier=?", (entity_id, authority_id, external_identifier)).fetchone()
    if existing: return existing["identifier_id"]
    conn.execute("INSERT INTO entity_identifiers (entity_id, authority_id, external_identifier, external_uri, external_label, match_status, researcher_note, accepted_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                 (entity_id, authority_id, external_identifier, external_uri, external_label, match_status, researcher_note, utc_now()))
    return conn.execute("SELECT last_insert_rowid()").fetchone()[0]
def remove_entity_identifier(conn, identifier_id): conn.execute("DELETE FROM entity_identifiers WHERE identifier_id = ?", (identifier_id,))
def get_external_identifiers(conn, entity_id):
    return conn.execute("SELECT ei.*, ea.provider_name, ea.namespace FROM entity_identifiers ei JOIN external_authorities ea ON ei.authority_id = ea.authority_id WHERE ei.entity_id = ?", (entity_id,)).fetchall()
def save_reconciliation_candidates(conn, entity_id, authority_id, candidates, search_query):
    count = 0
    for c in candidates:
        existing = conn.execute("SELECT candidate_id FROM reconciliation_candidates WHERE entity_id=? AND external_identifier=? AND review_status='suggested'", (entity_id, c["external_identifier"])).fetchone()
        if not existing:
            conn.execute("INSERT INTO reconciliation_candidates (entity_id, authority_id, external_identifier, external_uri, external_label, external_description, alternative_names, search_query, review_status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'suggested', ?)",
                         (entity_id, authority_id, c["external_identifier"], c["external_uri"], c["external_label"], c.get("external_description", ""), c.get("alternative_names", ""), search_query, utc_now()))
            count += 1
    return count
def get_candidates_for_entity(conn, entity_id, review_status="suggested"):
    return conn.execute("SELECT rc.*, ea.provider_name FROM reconciliation_candidates rc JOIN external_authorities ea ON rc.authority_id = ea.authority_id WHERE rc.entity_id = ? AND rc.review_status = ? ORDER BY rc.created_at DESC", (entity_id, review_status)).fetchall()
def update_reconciliation_candidate_status(conn, candidate_id, status):
    allowed = {"accepted", "rejected", "deferred", "superseded"}
    if status not in allowed: raise ValueError(f"Invalid status: {status}")
    conn.execute("UPDATE reconciliation_candidates SET review_status = ? WHERE candidate_id = ?", (status, candidate_id))