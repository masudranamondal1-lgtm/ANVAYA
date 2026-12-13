# ANVAYA 1.2.0
## Regression & Release Verification Report

**Project:** ANVAYA | অন্বয়  
**Release:** 1.2.0  
**Report date:** 13 December 2026  
**Branch:** `main`  
**Audited revision:** `6220c13a049976a20c25cc9421a74c10b21d8b32`  
**Previous release:** 1.0.0  
**License:** MIT  

---

## 1. Executive Summary

ANVAYA 1.2.0 introduces substantial improvements to scholarly text correction, taxonomy management, relationship management, geographical data handling, raster processing, spatial analysis and GIS interoperability.

This report consolidates the available regression-testing evidence, previously documented manual verification, current repository inspection and outstanding release-verification requirements.

The report distinguishes between:

- Tests previously executed and documented.
- Test cases present in the current repository.
- Manual checks documented for earlier development stages.
- Checks that remain unverified for the 1.2.0 release.

**Current verification status: Incomplete.**

The previous regression report records 542 passing automated tests for the spatial development stages. However, that result does not establish that the complete test suite passes against the current 1.2.0 revision.

No fresh test execution or successful CI run for the audited revision has been established in this audit.

This report must therefore not be interpreted as a certification that all 1.2.0 functionality has passed regression testing.

## 2. Release Scope

The 1.2.0 release includes the following functional areas.

### 2.1 Scholarly Text Corrections

- Word-level, phrase-level and paragraph-level corrections.
- Correction categories and mandatory reasons.
- Individual and bulk text replacement.
- Undo and redo operations.
- Correction history and CSV export.
- Scholarly commentary associated with text passages.
- Preservation of the original imported source text.
- Adjustment of annotation, candidate and comment offsets following text changes.

### 2.2 Taxonomy Management

- Entity-category renaming.
- Category merging.
- Preservation of associated entities and annotations.
- Preservation and migration of relationships and associated taxonomy data.
- Improved category-editor interface.

### 2.3 Relationship-Type Management

- Relationship-type editing and renaming.
- Relationship grouping and description.
- Directed or undirected relationship configuration.
- Relationship-type merging.
- Removal of unused relationship types.
- Preservation of relationships during taxonomy changes.

### 2.4 Spatial and GIS Improvements

- GeoTIFF and scanned-map support.
- Raster visualisation and multispectral composites.
- Normalised-difference indices.
- Two-dimensional, 2.5D, three-dimensional terrain and globe views.
- Expanded vector-format interoperability.
- GeoPackage, Shapefile, KML, GPX, GML and TopoJSON support.
- Multiple geometries and historical location information.
- Improved location-candidate review and namesake separation.
- Spatial SQL and map-printing capabilities.

## 3. Verification Methodology

The regression assessment considers five verification layers:

1. **Automated testing:** unit, integration, database, export and application tests.
2. **Database integrity:** preservation of records, relationships, annotations, offsets and audit history.
3. **Interface verification:** application rendering, interaction and bilingual functionality.
4. **Interoperability testing:** importing, exporting and independently reading supported data formats.
5. **Operational verification:** installation, application startup, external service behaviour and recovery from errors.

A test is considered passed only when an execution result is available. The existence of a test file or test function is not sufficient evidence of a passing test.

## 4. Automated Test Results

### 4.1 Historical baseline

The previous regression report records the following results:

| Development stage | Recorded result | Date |
|---|---:|---|
| Earlier full application suite | 495 passed, 0 failed | 12 December 2026 |
| Spatial stages 7a–7c | 542 passed, 0 failed | 12 December 2026 |

The earlier test environment was documented as:

- Operating system: Linux
- Python: 3.13.18
- Streamlit: 1.67.0
- matplotlib: 3.11.2
- Additional spatial dependencies: tifffile, imagecodecs and pyproj

These are historical results. They must not be represented as a fresh execution against the current 1.2.0 revision.

### 4.2 Current 1.2.0 verification

| Verification item | Result |
|---|---|
| Current full pytest suite | Not verified |
| Current test count | Not established |
| Current passed count | Not established |
| Current failed count | Not established |
| Current skipped count | Not established |
| Current CI status | No status checks reported |
| Push-triggered workflow run | No run returned |
| Fresh installation test | Not verified |

### 4.3 Relevant test modules

The current repository contains tests covering several important areas.

| Test module | Area |
|---|---|
| `test_corrections.py` | Text correction, annotation offsets, undo/redo and taxonomy operations |
| `test_locations.py` | Location management and geometry |
| `test_geo_formats.py` | GIS import and export |
| `test_rasters_views.py` | Raster processing and map views |
| `test_spatial.py` | Spatial analysis |
| `test_deepmap.py` | Deep mapping |
| `test_gazetteers.py` | Gazetteer integration |
| `test_network_export.py` | Network export |
| `test_migration.py` | Database migration |
| `test_reader.py` | Reading and annotation interface |
| `test_review_table.py` | Candidate review |
| `test_app_smoke.py` | Application smoke testing |
| `test_i18n.py` | Internationalisation |
| `test_repository_compatibility.py` | Repository and database compatibility |

The presence of these tests indicates an existing testing structure. Their current execution status remains unverified.

### 4.4 Test-quality finding

A test-quality issue was identified in `tests/test_corrections.py`, specifically in `test_merge_relationship_types_keeps_relationships`.

The test conditionally creates a relationship using:

`hasattr(db, "save_relationship")`

If the method is unavailable, the relationship-preservation assertion is skipped.

**Required correction:**

- Create a relationship using the actual supported database interface.
- Merge the source relationship type into the target type.
- Confirm that the original relationship still exists.
- Confirm that its type identifier points to the target type.
- Confirm that the source type has been removed.
- Verify that unrelated relationships remain unchanged.

The test must fail if the relationship is not preserved. It must not silently pass without exercising the operation.

## 5. Database Integrity and Data Preservation

Database integrity is particularly important because ANVAYA is designed for research workflows in which annotations, textual evidence and spatial information may represent substantial scholarly work.

The following operations require regression verification.

| Operation | Required verification |
|---|---|
| Text correction | Original imported text remains recoverable |
| Bulk correction | All intended passages are changed |
| Undo | Original passage text and offsets are restored |
| Redo | Corrected text and offsets are restored |
| Annotation movement | Mention spans continue to identify the correct text |
| Comment movement | Commentary remains associated with its intended passage |
| Category merge | Entities and their associated records remain intact |
| Relationship-type merge | Relationships retain their identifiers and evidence |
| Category removal | Dependent records are not silently lost |
| Database migration | Existing databases remain readable |
| Backup and recovery | A verified backup can be restored |

**Verification status:** Existing tests cover several of these operations, but the complete current-release execution has not been established.

## 6. Interface and Bilingual Verification

ANVAYA supports English and Bengali interfaces.

The earlier regression report records page-level checks using Streamlit AppTest, including opening application pages in both languages against a sample database.

Previously documented checks included:

- Page rendering.
- Bengali interface terminology.
- Bengali text shaping in charts and exported images.
- Navigation between the Reader and spatial views.
- Network visualisation and label readability.
- Interface behaviour on a sample research database.

Known interface limitations include English text generated internally by Streamlit's file-upload component.

### 1.2.0 manual verification requirements

The following must be checked again:

| Interface area | Required check |
|---|---|
| Reader | Text selection and annotation |
| Corrections | Editing, commentary and correction history |
| Taxonomy | Category editing and merging |
| Relationships | Relationship-type editing and merging |
| Candidate Review | Bulk decisions and review operations |
| Entity Catalogue | Editing and category assignment |
| Spatial Analysis | Layer controls and spatial operations |
| Locations | Multiple geometries and historical periods |
| Raster views | Raster display and band selection |
| Map views | 2D, 2.5D, 3D and globe |
| Settings | Language, theme and configuration |
| Export | File generation and download |

**Verification status:** Earlier interface checks are documented. A complete manual regression pass of the new 1.2.0 functionality is not yet recorded.

## 7. GIS and Spatial Interoperability

The previous report documents substantial testing of spatial functionality.

### 7.1 Previously documented checks

- GeoPackage export and read-back.
- Shapefile, KML, GPX, GML, TopoJSON, GeoJSON and CSV interoperability.
- Independent format inspection using GDAL through pyogrio.
- GeoTIFF placement and raster display.
- Map layers and spatial visualisation.
- TIN generation from sample points.
- Spatial SQL execution and safeguards.
- Map-printing and PDF/SVG output.

### 7.2 Previously documented limitations

The earlier testing environment could not fully verify:

- Live map tiles from Esri, OpenTopoMap and AWS.
- Terrain-height retrieval over a real network connection.
- Large raster files.
- Hyperspectral files containing hundreds of bands.

These limitations remain relevant until separately verified.

## 8. External Services and Network Behaviour

ANVAYA uses external services for selected research operations.

Previously documented services include:

| Service | Earlier verification |
|---|---|
| World Historical Gazetteer | Live requests tested |
| Natural Earth | Live requests tested |
| Wikidata | Not tested live in the previous round |
| OpenStreetMap Overpass | Not tested live in the previous round |
| Nominatim | Not tested live in the previous round |
| geoBoundaries | Not tested live in the previous round |
| CARTO | Not fully verified |
| Esri World Imagery | Not fully verified |
| OpenTopoMap | Not fully verified |
| AWS Terrain Tiles | Not fully verified |

Network-dependent functionality should fail clearly and safely when a service is unavailable.

ANVAYA's privacy documentation also identifies that opening a map with an online background can reveal the viewed geographical area and the user's IP address to the map-tile provider.

## 9. Installation and Compatibility

The documented installation process requires:

- Python 3.11 or later.
- Installation of dependencies from `requirements.txt`.
- Application startup through Streamlit.

Development dependencies are provided through `requirements-dev.txt`, which includes pytest.

The following release checks remain necessary:

1. Create a clean Python environment.
2. Install the application dependencies.
3. Install development dependencies.
4. Initialise a new database.
5. Launch the application.
6. Confirm that the application starts without errors.
7. Import a sample Bengali document.
8. Complete a basic annotation and export workflow.
9. Test the application using an existing database from an earlier version.
10. Verify that database migration and backup operations behave correctly.

**Verification status:** Installation instructions are documented. A fresh installation test against the current release revision has not been established.

## 10. Known Limitations

The following limitations are documented in the existing technical documentation and should remain visible to users.

### 10.1 Text and recognition

- Documents are imported as Markdown or plain text.
- Recognition is rule-based and lexicon-based.
- Recognition proposes candidates; researchers make the final decisions.
- No machine-learning recognition model is currently included.

### 10.2 TEI interoperability

- TEI exports are checked for XML well-formedness.
- Validation against the TEI P5 schema or a project-specific ODD is not currently established.

### 10.3 Spatial functionality

- Natural Earth data is relatively coarse and is not suitable for village-level boundary accuracy.
- Natural Earth and geoBoundaries data should not be treated as official Survey of India boundaries.
- Large spatial layers can affect performance.
- The documented maximum layer size is 20,000 features.
- Very large and hyperspectral raster datasets have not been fully tested.

### 10.4 Privacy and deployment

- The World Historical Gazetteer token is documented as being stored in plain text in `anvaya_settings.json`.
- Online map backgrounds make requests to external providers.
- The application is designed for one researcher on one computer.
- SQLite is not intended as a shared multi-user database.

These are documented limitations, not necessarily defects introduced by version 1.2.0.

## 11. Release Verification Action Plan

The following work is required before the report can be marked complete.

| Priority | Required action | Completion condition |
|---|---|---|
| Critical | Run full pytest suite | Actual test results recorded |
| Critical | Fix relationship-type merge test | Test exercises a real relationship |
| Critical | Verify database integrity | No unintended record loss or corruption |
| High | Test scholarly corrections | Correction, undo and redo verified |
| High | Test taxonomy operations | Merging preserves dependent records |
| High | Test GIS and raster workflows | Import, display and export verified |
| High | Test application startup | Clean installation succeeds |
| High | Test English and Bengali interfaces | No new rendering or interaction failures |
| Medium | Verify external integrations | Errors handled safely and clearly |
| Medium | Update documentation | Actual results and limitations recorded |

### Recommended test execution

Run from the repository root in a clean development environment:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Record the following information from the actual execution:

- Date and time.
- Git commit SHA.
- Operating system.
- Python version.
- Dependency versions.
- Total collected tests.
- Passed tests.
- Failed tests.
- Skipped tests.
- Warnings.
- Execution duration.

Do not copy the previous 542-test result into the current-release result field.

## 12. Final Assessment

ANVAYA 1.2.0 represents a substantial expansion of the application's research capabilities.

The earlier development stages have documented automated testing, browser verification, GIS interoperability and spatial workflows. The repository also contains dedicated tests for several of the newer correction and taxonomy features.

However, the current release still requires a fresh full-suite execution, stronger verification of relationship-type merging, and manual regression testing of the new workflows.

### Release verification decision

**Status: Verification pending.**

This report is a release-audit document, not a statement that all tests have passed.

The report should be updated after the complete test suite and manual verification have been performed against the final release commit.

---

**Prepared for:** ANVAYA | অন্বয়  
**Report:** Regression & Release Verification Report  
**Version:** 1.2.0  
**Audited revision:** `6220c13a049976a20c25cc9421a74c10b21d8b32`

**Principle:** Report only what has been tested. Preserve the distinction between verified functionality, historical test evidence, and outstanding work.
