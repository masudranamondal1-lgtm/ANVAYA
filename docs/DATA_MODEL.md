# ANVAYA data model (schema version 9)

The database is one SQLite file, `textencode.db`. `PRAGMA user_version` holds the schema version. When the app starts on an
older database it first makes a verified backup (`textencode.backup-v{old}-{time}.db`) and then adds the missing tables and
columns; it never drops data.

Identifiers are readable strings: `DOC-001`, `ENT-000123`, `MEN-…`, `REL-…`. Deleting anything that can be deleted sets
`deleted_at` (Trash); permanent deletion is a separate, confirmed step that backs up first.

## Texts

| Table | Holds | Key columns |
|---|---|---|
| `projects` | Research projects | `project_id`, `name`, `description` |
| `corpora` | Corpora within a project | `corpus_id`, `project_id` |
| `documents` | Imported texts, with the original source text | `doc_id`, `corpus_id`, `title`, `file_hash`, `language`, `author`, `publication_info`, `source_text` |
| `passages` | Paragraphs and headings of a document, in order | `passage_id`, `doc_id`, `sequence`, `heading_path`, `text`, `plain_text`, `char_start`, `char_end`, `content_hash` |
| `passage_search` (FTS5) | Full-text index over passages | `passage_id`, `doc_id`, `plain_text` |

## Entities and annotation

| Table | Holds | Key columns |
|---|---|---|
| `taxonomy_profiles` | Sets of categories and relationship types | `profile_id`, `is_active` |
| `entity_categories` | Categories (hierarchical), with colour | `category_id`, `parent_id`, `name`, `color` |
| `relationship_types` | Relationship types, grouped, directed or not | `type_id`, `group_name`, `name`, `directed` |
| `attribute_definitions` | Extra metadata fields per category | `target_table`, `category_id`, `name`, `data_type` |
| `entity_candidates` | Words recognition proposed, awaiting review | `surface_form`, `char_start`, `char_end`, `suggested_category_id`, `confidence_score`, `recognition_method`, `contextual_evidence`, `review_status` |
| `entities` | Accepted entities | `canonical_name`, `category_id`, `alt_names`, `transliteration`, `description`, `notes`, `auto_suggest` |
| `mentions` | Each occurrence of an entity in a passage | `entity_id`, `doc_id`, `passage_id`, `surface_form`, `char_start`, `char_end`, `status` |
| `relationships` | Typed links between two entities | `source_entity_id`, `target_entity_id`, `type_id`, `evidence_passage_id`, `confidence`, `research_assessment` |
| `evidence_bundles` | Evidence for a relationship: passage or outside source | `relationship_id`, `source_type`, `source_title`, `page_reference`, `url`, `verification_status` |

Offsets (`char_start`, `char_end`) count Unicode code points within the passage text, so Bengali conjuncts are never split.

### Location of an entity

| Column | Meaning |
|---|---|
| `latitude`, `longitude` | The point used for the map and for exports |
| `geometry_type` | GeoJSON type: `Point`, `LineString`, `Polygon` (or their `Multi…` forms) |
| `geometry_json` | GeoJSON geometry when the place is a line or an area |
| `coordinate_source` | Where the location came from (Wikidata, OpenStreetMap, WHG, by hand, …) |
| `location_status` | `Certain`, `Authority` (from Wikidata or another authority), `Approximate`, `Historical` (from WHG) or `Uncertain`; the last three are drawn with rings or dashes, and map to Linked Places certainty (`certain`, `less-certain`, `uncertain`) |

## Authorities

| Table | Holds | Key columns |
|---|---|---|
| `external_authorities` | Wikidata, GeoNames, VIAF, WHG, OpenStreetMap, Who's On First, Getty TGN, … | `authority_id`, `namespace`, `base_uri`, `attribution` |
| `entity_identifiers` | Accepted links from an entity to an authority record | `entity_id`, `authority_id`, `external_identifier`, `external_uri`, `match_status`, `researcher_note` |
| `reconciliation_candidates` | Proposed matches awaiting a decision | `entity_id`, `authority_id`, `external_identifier`, `external_label`, `review_status` |

An entity keeps at most one identifier per namespace.

## Deep map (added in schema 7)

| Table | Holds | Key columns |
|---|---|---|
| `map_layers` | A layer: imported file, fetched context, or the notes layer. A layer with a period is historical; one without is present-day | `layer_id`, `name`, `kind` (`vector`, `notes`, `image`), `source`, `source_detail`, `licence`, `attribution`, `period_start`, `period_end`, `style_json`, `sort_order`, `deleted_at` |
| `layer_features` | Features of a layer | `feature_id`, `layer_id`, `name`, `geometry_json`, `properties_json`, `entity_id` (link to a place, optional), `valid_from`, `valid_to`, `certainty` |

A raster is a layer of kind `image` with no features: its style holds the coordinate system, size, bands, bounds, display
style (mode, bands, colour ramp, classes) and legend. The original file and its resampled grids are kept in
`anvaya_media/rasters/`; the display image the map loads is written to `static/anvaya_rasters/` and re-created when missing.

Notes and testimonies are features of the notes layer; their kind, text, source and image file name sit in
`properties_json`; images are stored in `anvaya_media/`.

## Locations (added in schema 8)

| Table | Holds | Key columns |
|---|---|---|
| `location_candidates` | Locations found online or in a file, waiting for a decision | `entity_id`, `source` (`wikidata`, `osm`, `whg`, `layer`, `manual`, `import`), `source_id`, `label`, `place_type`, `admin`, `country`, `geometry_type`, `geometry_json`, `score`, `status` (`pending`, `approved`, `rejected`), `geometry_id` |
| `entity_geometries` | The approved shapes of a place | `entity_id`, `role` (`settlement`, `administrative`, `water`, `landscape`, `route`, `site`, `historical`, `other`), `geometry_type`, `geometry_json`, `latitude`, `longitude` (a representative point), `source`, `source_id`, `certainty`, `valid_from`, `valid_to`, `is_primary` |

The primary shape is mirrored into the entity's own location columns (above), so maps and exports read one place. A rejected
candidate is not offered again for the same place.

## Analysis and argument (added in schema 9)

| Table | Holds | Key columns |
|---|---|---|
| `analysis_units` | A stretch of text at one level. Paragraphs and sections stand for a whole passage; a text has no passage | `unit_id`, `doc_id`, `passage_id`, `level`, `char_start`, `char_end`, `surface_form`, `context_before`, `context_after` |
| `analysis_features` | What is said about a unit. Who produced it and what you decided are separate | `unit_id`, `method_id`, `method_version`, `category`, `value`, `produced_by` (you, rule, count, model), `tool`, `reason`, `decision`, `decided_at` |
| `analysis_methods` | The exact method each mark was made with | `method_id`, `version`, `content_hash`, `method_json` |
| `analysis_links` | Typed links between units (no screen yet) | `source_unit_id`, `target_unit_id`, `relation` |
| `analysis_patterns`, `analysis_samples` | Kept counts; random samples with their seed | `spec_json`, `result_count`; `seed`, `population`, `items_json` |
| `claims`, `claim_evidence`, `claim_links` | Claims, their evidence for and against, and how they rest on each other | `kind`, `voice`, `against_if`, `decision`; `stance`, `unit_id` or `pattern_id`, `count_then`; `relation` |

Schema 9 also adds indexes, allows two taxonomy profiles to use the same category name in databases that began before profiles
existed, rebuilds the search index in one form for all spellings of the same letters, and restores `passages.char_start` and
`char_end`, which text corrections used to move although they point into the unchanged `source_text`.

New mentions and relationships have 16-character IDs. Older 8-character IDs stay as they are.

## Audit

`audit_log` records every change made through the interface: `record_type`, `record_id`, `operation`, `old_value`,
`new_value`, `timestamp`, `origin`.
