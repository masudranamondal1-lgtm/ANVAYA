# Changelog

## Hardening release (post-audit)

### Data safety
- `init_db` now backs up an existing database (SQLite online-backup API, integrity-checked) **before** any upgrade and refuses to upgrade if the backup fails; the upgrade runs in one transaction (all or nothing).
- Legacy databases (v0.1, v0.2, v0.3, v0.3.1) upgrade correctly: every column added since v1 is applied with `ALTER TABLE` (`_ADDED_COLUMNS`), existing categories/relationship types are adopted into the default taxonomy profile, orphan documents are attached to a corpus, the full-text index is rebuilt.
- Permanent deletion of a document, corpus or project is complete (mentions, candidates, relationships and their evidence, search rows), keeps entities, clears dangling pointers, writes an audit-log entry, and the app takes a backup first.
- Soft-deleted documents no longer appear in full-text search or in passage counts.

### Correctness
- Bengali words are single tokens in full-text search (`ইছা` no longer matches `ইছামতী`); search text with quotes no longer crashes.
- The same entity cannot be linked to the same span twice (`DuplicateMentionError`).
- `db.get_relationships` was called by `ui/network_page.py` (currently not wired into `app.py`, which has its own Network page) but did not exist; added, scoped and hiding relationships with deleted endpoints.
- GeoJSON export crashed on every database (`entities.coordinate_source` did not exist); fixed.
- Gephi export: one edge per relationship (was one per mention), no soft-deleted nodes.
- JSON export: self-describing (`export_meta` with offset spaces), includes taxonomy, excludes records of deleted documents/entities.
- TEI export rewritten: valid placement of entity lists in `<standOff>`, mentions encoded inline as `<rs ref>`, relationships as `<listRelation>`, headings as `<head>`, only active records.
- `publication_year` is consistently stored as text (allows "c. 1890-95").

### Repository
- Removed committed one-off scripts and `.bak` files (still in Git history); moved duplicate root modules to `legacy/`.
- `modules/bengali_nlp.py` (shadowed by the `modules/bengali_nlp/` package, so it could never be imported) renamed to `modules/bengali_rules.py`.
- All tests are collected by `pytest` (three extension-less test files renamed to `.py`; root-level scripts moved into `tests/` and fixed).
- `requests` added to `requirements.txt` (used by the authority adapters); test tooling moved to `requirements-dev.txt`; BOMs removed.
- Backups (`*.backup-*`) are git-ignored.
