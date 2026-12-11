# Changelog

## Unreleased - cleaner candidate recognition and span editing

- Recognition: the word before a title (সাহেব, মশাই, দিদি, দাদা, বাবু ...) must now be name-like: interjections, pronouns, verb forms, generic nouns, adjectives and case-inflected words are rejected; a dash, comma or danda between the two words blocks the match.
- Epithet and role titles are kept as phrases ("ছোট সাহেব", "দারোগা মশাই", "ম্যাজিস্ট্রেট সাহেব") with their own methods and lower confidence.
- Known entities are matched as phrases (up to four words) and suggested without their case suffix; compounds ("চরপাড়া মাঠ") lose the head noun's suffix; genitive chains, verbs, postpositions, adjectives and participles are no longer swallowed into compounds; a dangling hasanta is dropped.
- Names ending in -র/-ল (অঘোর, রতিলাল) are no longer rejected as verbs or inflected words.
- Overlapping spans are resolved; surfaces that recur gain confidence; kind-terms such as "ভেটকি মাছ" get lower confidence.
- AI Candidate Review: "Edit before linking" (trim 0-3 words at either end, remove a listed suffix, remove extra characters, drop a dangling hasanta); minimum-confidence slider; strongest first; re-running can replace only unreviewed suggestions; rejected/accepted spans are not re-suggested.
- Kāraka-based name discovery (`modules/bengali_nlp/karaka.py`): one pass over the document tallies the grammatical roles each word plays (agent of speech/cognition/action verbs, before a title, fused with a kin-title such as -দা/-কাকু/-বাবু, objective -কে, possessor of a kin/relational word, hyphen-coordination, address form) against the grammar of common nouns (classifier/plural forms, preceding determiners/adjectives). Words that behave like names are then proposed at every occurrence, in -কে/-র/-ের/-দের forms with the suffix left out of the span (methods `karaka_person`, `karaka_fused_title`). Evidence is written into each candidate.
- Dictionary matching no longer splits function words and verbs (আমরা is not আম+রা, বাড়িয়ে is not বাড়ি+য়ে).
- One-off modifier+noun compounds are capped at 0.6 confidence; adverbs, particles, numerals, verbs and generic nouns are no longer taken as modifiers.
- Learning from review: spans the researcher rejected are never proposed again (`db.get_rejected_surfaces`); a card button rejects all pending suggestions with the same text in the document (`db.reject_pending_by_surface`).
- New modules: `modules/bengali_nlp/span_editor.py`, `morphology/lexicon.py`, `morphology/suffixes.py`; new `db.clear_pending_candidates`; `get_candidates_paginated` and `count_candidates` accept `min_confidence`.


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
