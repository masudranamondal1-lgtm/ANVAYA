# Regression report — ANVAYA 1.0.0 and the spatial stages 7a–7c

Date: 12 December 2026 · branch `anvaya-1.0` · schema version 7

This report lists only checks that were actually run. Where something could not be checked, it says so.

## 1. Automated tests

Environment: Linux, Python 3.13.18, Streamlit 1.67.0, matplotlib 3.11.2.

**Result: 495 passed, 0 failed** (full suite, about 31 seconds).

| Area | Test files (number of tests) |
|---|---|
| Interface, themes, language | test_design_tokens (52), test_i18n (24), test_app_smoke (17), test_phrasebook (3), test_app_settings (4), test_page_audit_fixes (5) |
| Bengali text and recognition | test_candidate_cleaning (45), test_karaka_discovery (11), test_processor (10), test_bengali_text (7), test_bengali_engine (6), test_bengali_rules (2), test_lexicon (11) |
| Database, migration, safety | test_migration (38), test_hardening (20), test_review_safety_and_repair (15), test_db (9), test_repository_compatibility (7), test_relationship_repair (5), test_safe_backup (4), test_relationship_purge (3), test_database_pipeline (2) |
| Parsing, reading, review | test_parser (11), test_reader (6), test_review_table (4), test_review_fixes (3), test_catalogue (6), test_categories_and_packs (8) |
| Entities, relationships, evidence | test_entities_and_relationships (16), test_evidence_metadata (4) |
| Analysis and export | test_textencode_analysis (9), test_network_export (13), test_exporter_external (4) |
| Charts and images | test_figures (25) |
| Spatial, deep map, gazetteers | test_spatial (24), test_deepmap (21), test_gazetteers (21), test_place_data (8), test_wikidata_lookup (12) |

The page tests (Streamlit AppTest) open every page in English and in Bengali on a sample database and fail on any
exception. No test uses the network: online services are tested with recorded or constructed responses. The WHG tests
use real responses trimmed to a few records, saved without the token.

### Mutation checks

To confirm that tests would catch real faults, faults were introduced deliberately in a copy of the code and the tests
were run; each was caught:

- the narrative path keeping repeated places;
- the geometry range check accepting out-of-range coordinates;
- saving a WHG match overwriting a place's existing location;
- the OpenStreetMap area limit being skipped;
- the TEI export not reporting mentions it could not encode.

## 2. Installers

Each stage was delivered as a PowerShell installer. For each one: the script was parsed with PowerShell 7 (0 errors), and
it was applied to a fresh clone of the previous stage's branch, where the full suite was run.

| Stage | Branch | Tests after applying |
|---|---|---|
| 5c Charts and images | anvaya-visuals | 449 passed |
| 6a Deep map | anvaya-deepmap | 470 passed |
| 6b Gazetteers | anvaya-gazetteers | 492 passed |
| 6c Bilingual pages and documentation | anvaya-1.0 | 495 passed |

On the researcher's Windows computer each installer runs the suite itself after applying the change on its new branch, and
stops with a message if any test fails; `main` and the earlier branches are untouched either way.

## 3. Checks in a browser

Run against a copy of the research database (read-only), in Chrome:

- **Deep map:** narrative path, a layer and a note drawn; Reader → map → Reader round trip (যশোর → passage 504, page 21);
  KML import, a suggested link, applied and written to the audit log; map image with layers saved and inspected.
- **Charts:** every chart's PNG and JPEG inspected for Bengali shaping (vowel signs, conjuncts, spaces between words),
  overlapping titles and legends, and integer axes.
- **Network:** names on the network image do not overlap; the number of hidden names is stated.
- **Bengali interface:** every page and every tab scanned for English text. What remains is: page names shown in English
  beneath the Bengali title (by design, when “show the other language's term” is on), data (names, document titles,
  relationship types as entered), icon names read by the scanner, abbreviations (CSV, JSON, TEI, WHG, PNG) and the file-upload
  box's own text (see limitations).

## 4. Live network checks

| Service | Checked | How |
|---|---|---|
| World Historical Gazetteer | Yes | From the researcher's browser: reconciliation request answered 200 with candidates; the place API returned a Linked Places record. The token was read by the page script and never shown. |
| Natural Earth (GitHub) | Yes | Rivers fetched for the Ganges area; India's point-of-view countries layer fetched. |
| Settings → WHG token | Yes | Saved in Settings; a deliberately failing request showed its error plainly. |
| OpenStreetMap Overpass, Nominatim | No | Not reachable from the test environment; covered by recorded responses only. |
| geoBoundaries | No | As above. |
| Wikidata | No (this round) | As above; unchanged since earlier stages except the User-Agent text. |
| CARTO base map | No | Tiles are loaded by the browser; behaviour with no internet (blank background) follows from pydeck. |

## 5. Known limitations

- **Online sources not tested live** (Overpass, Nominatim, geoBoundaries, Wikidata in this round): a change in a service's
  answer would show as an error message, not wrong data, because answers are parsed strictly; but it has not been seen.
- **Natural Earth is coarse** (1:10 million): good for context, not for village-level work.
- **Boundaries:** neither Natural Earth's India view nor geoBoundaries is the Survey of India boundary. Maps for
  publication in India should use an imported official boundary.
- **The file-upload box** shows Streamlit's own text (“Drag and drop file here”, the size limit per file) in English;
  Streamlit does not allow it to be translated.
- **Documents:** only Markdown and plain-text files are imported.
- **TEI:** exports are checked for well-formedness, not validated against TEI P5 or an ODD.
- **Recognition** is rule- and list-based; it proposes, and the researcher decides. There is no machine-learning model.
- **WHG token** is stored as plain text in `anvaya_settings.json`.
- **Very large layers:** a layer holds at most 20,000 features, and layers with many thousands of features slow the map.
- **One user at a time:** the app is meant to run on one computer for one researcher; SQLite is not shared.

## 6. Stages 7a–7c (locations, GIS formats, rasters and views)

Run on 12 December 2026, Linux, Python 3.13, Streamlit 1.67, tifffile 2026.9, imagecodecs 2026.11, pyproj 3.8.

**Automated tests: 542 passed, 0 failed** (new: `test_locations.py` 14, `test_geo_formats.py` 18, `test_rasters_views.py` 15).
Each installer was applied to a fresh clone of the previous stage (7a on GitHub `main`) and the full suite run there.

Checked in a browser, on a copy of the research database:

- Review locations: namesake candidates numbered on the map, a decision applied from the table (approve as main); the
  location editor; the Places and shapes table with shape and waiting counts.
- Layers: a point layer coloured by value; a TIN made from 40 points and drawn with its value colours; download formats.
- Export: GeoPackage prepared and downloaded; its tables read back.
- Every export format read back by ANVAYA's own importer, and independently by GDAL (pyogrio, used for this check only):
  GeoPackage, Shapefile, KML, GPX, GML, TopoJSON, GeoJSON, CSV.
- Rasters: a compressed UTM (EPSG:32645) GeoTIFF uploaded in the browser, placed at the expected longitude and latitude and
  drawn on the map; its display image served by the app.
- Views: 2D, 2.5D (columns), globe and 3D terrain rendered without errors. Satellite, Hybrid and Topographic backgrounds and
  the terrain tiles were **requested** from Esri, OpenTopoMap and AWS as expected, but the test environment blocks those
  hosts, so the tiles themselves were not seen; on the researcher's computer they should load.
- Print layout: preview drawn; an A4 landscape PDF saved (1 page, A4). Bengali in PDF and SVG output checked visually at
  high resolution (conjuncts and vowel signs shaped).
- Spatial SQL: an example query run, results on a map; writes and runaway queries refused.

Not checked: the background tiles and terrain heights over a real connection (see above); rasters larger than a few
megabytes; hyperspectral files with hundreds of bands (handled by reducing the display grid, not tested with a real file).
