# ANVAYA 1.2.0
# Regression & Release Verification Report

**Project:** ANVAYA | অন্বয়  
**Version:** 1.2.0  
**Report date:** 13 December 2026  
**Branch:** `main`  
**Audited revision:** `6220c13a049976a20c25cc9421a74c10b21d8b32`  
**License:** MIT

---

## 1. Executive Summary

ANVAYA 1.2.0 introduces substantial improvements to scholarly text correction, annotation management, taxonomy operations, relationship management, spatial data processing, raster visualisation and GIS interoperability.

This report documents the available regression-testing evidence and evaluates the verification status of the 1.2.0 release.

The assessment distinguishes between:

1. Historical automated test results.
2. Tests available in the current repository.
3. Previously documented manual and interoperability checks.
4. Current-release verification activities.
5. Outstanding defects, limitations and release risks.

### Verification status

**INCOMPLETE: Current-release verification has not yet been established.**

The previous regression report records 542 passing automated tests across the spatial development stages 7a–7c. An earlier application-wide test run recorded 495 passing tests.

These results provide historical evidence of the application's testing process. They do not establish that the complete test suite passes against the current 1.2.0 revision.

No fresh ANVAYA 1.2.0 test execution or successful CI run has been established for the audited commit.

Consequently, this report does not certify ANVAYA 1.2.0 as fully regression-tested.

---

## 2. Release Scope

The 1.2.0 release covers four major functional areas.

### 2.1 Scholarly Text Correction and Annotation

- Word-level, phrase-level and paragraph-level corrections.
- Correction categories and mandatory reasons.
- Individual and bulk text replacement.
- Undo and redo operations.
- Correction history and CSV export.
- Scholarly commentary associated with text passages.
- Preservation of the original imported source text.
- Adjustment of annotation, candidate and comment offsets following text modifications.

### 2.2 Taxonomy Management

- Entity-category renaming.
- Category merging.
- Preservation of associated entities and annotations.
- Migration of dependent taxonomy records.
- Improved category-management interface.

### 2.3 Relationship Management

- Relationship-type editing and renaming.
- Relationship grouping and descriptions.
- Directed and undirected relationship configuration.
- Relationship-type merging.
- Removal of unused relationship types.
- Preservation of existing relationships during taxonomy operations.

### 2.4 Spatial and GIS Improvements

- GeoTIFF and scanned-map support.
- Raster visualisation and multispectral composites.
- Normalised-difference indices.
- 2D, 2.5D, 3D terrain and globe visualisations.
- GeoPackage, Shapefile, KML, GPX, GML and TopoJSON interoperability.
- Multiple geometries and historical location information.
- Improved location-candidate review and namesake separation.
- Spatial SQL and map-printing capabilities.

---

## 3. Verification Methodology

The regression assessment is organised into five verification layers.

| Layer | Verification objective |
|---|---|
| Automated testing | Unit, integration, database, export and application tests |
| Database integrity | Preservation of records, relationships, annotations and evidence |
| Interface verification | Application rendering, interaction and bilingual functionality |
| Interoperability | Importing, exporting and independently reading supported formats |
| Operational verification | Installation, startup, external services and error recovery |

A functionality is considered verified only when an actual test execution or documented manual verification supports that conclusion.

The existence of a test function, source-code implementation or feature description is not sufficient evidence of successful operation.

---

## 4. Automated Regression Testing

### 4.1 Historical test results

The previous regression report records the following automated test executions.

| Development stage | Passed | Failed | Date |
|---|---:|---:|---|
| Earlier application-wide test suite | 495 | 0 | 12 December 2026 |
| Spatial stages 7a–7c | 542 | 0 | 12 December 2026 |

The previously documented test environment included:

- Operating system: Linux
- Python: 3.13.18
- Streamlit: 1.67.0
- matplotlib: 3.11.2
- Spatial dependencies including tifffile, imagecodecs and pyproj

These figures are historical results, not current 1.2.0 execution results.

### 4.2 Current release test status

| Verification item | Status |
|---|---|
| Historical full-suite execution | Documented |
| Historical spatial regression execution | Documented |
| Current 1.2.0 full-suite execution | Not established |
| Current total test count | Not established |
| Current passed count | Not established |
| Current failed count | Not established |
| Current skipped count | Not established |
| Current CI status | No status checks returned for the audited commit |
| Push-triggered workflow execution | No workflow run returned for the audited commit |
| Clean installation test | Pending |

The absence of returned CI results does not establish that no local testing occurred. It means that no corresponding successful CI evidence was available in the audited repository information.

### 4.3 Relevant test modules

The repository contains dedicated tests covering the following functional areas.

| Test module | Coverage area |
|---|---|
| `test_corrections.py` | Text correction, annotation offsets, undo/redo and taxonomy operations |
| `test_locations.py` | Location management and geometry |
| `test_geo_formats.py` | GIS import and export |
| `test_rasters_views.py` | Raster processing and visualisation |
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

The presence of these modules demonstrates an established testing structure. Their current execution results must be recorded separately.

### 4.4 Identified test-quality issue

A test-quality weakness was identified in:

`tests/test_corrections.py`

Test:

`test_merge_relationship_types_keeps_relationships`

The existing test conditionally creates a relationship using a method-availability check. If the expected method is unavailable, the relationship-preservation assertion can be bypassed.

This creates a false-positive risk: the test may pass without actually verifying that a relationship survives a relationship-type merge.

**Required correction:**

1. Use the actual supported database interface to create a relationship.
2. Merge its original relationship type into a target relationship type.
3. Confirm that the original relationship still exists.
4. Confirm that its type identifier now points to the target type.
5. Confirm that the source relationship type has been removed.
6. Confirm that unrelated relationships remain unchanged.

The revised test must exercise the real operation and fail when relationship preservation is unsuccessful.

This finding identifies inadequate test coverage. It does not, by itself, establish that the application implementation is defective.

---

## 5. Database Integrity and Data Preservation

ANVAYA manages scholarly text, annotations, entities, relationships and spatial evidence. Preservation of research data is therefore a critical regression requirement.

The following operations require verification.

| Operation | Required verification |
|---|---|
| Text correction | Original imported text remains recoverable |
| Bulk correction | All intended passages are modified |
| Undo | Original text and offsets are restored |
| Redo | Corrected text and offsets are restored |
| Annotation movement | Mention spans identify the correct text |
| Comment movement | Commentary remains associated with its intended passage |
| Category merge | Entities and dependent records remain intact |
| Relationship-type merge | Relationships retain their identifiers and evidence |
| Category removal | Dependent records are not silently lost |
| Database migration | Existing databases remain readable |
| Backup and recovery | A backup can be restored successfully |

**Status:** Existing tests cover several of these operations. Complete current-release verification remains outstanding.

---

## 6. Interface and Bilingual Verification

ANVAYA supports English and Bengali interfaces.

The earlier regression report documents page-level checks using Streamlit AppTest, including opening application pages in both languages against a sample database.

Previously documented checks included:

- Page rendering.
- Bengali interface terminology.
- Bengali text shaping in charts and exported images.
- Navigation between Reader and spatial views.
- Network visualisation and label readability.
- Interface behaviour using a sample research database.

One previously documented limitation concerns English text generated internally by Streamlit's file-upload component.

### 6.1 Required 1.2.0 manual checks

| Interface area | Verification requirement |
|---|---|
| Reader | Text selection and annotation |
| Corrections | Editing, commentary and correction history |
| Taxonomy | Category editing and merging |
| Relationships | Relationship creation, editing and merging |
| Candidate Review | Bulk decisions and review operations |
| Entity Catalogue | Editing and category assignment |
| Spatial Analysis | Layer controls and spatial operations |
| Locations | Multiple geometries and historical periods |
| Raster Views | Raster display and band selection |
| Map Views | 2D, 2.5D, 3D and globe |
| Settings | Language, theme and configuration |
| Export | File generation and download |

**Status:** Earlier interface checks are documented. A complete manual regression pass of the new 1.2.0 functionality has not been recorded.

---

## 7. GIS and Spatial Interoperability

The previous regression report documents testing of several spatial capabilities.

### 7.1 Previously documented checks

- GeoPackage export and read-back.
- Shapefile, KML, GPX, GML, TopoJSON, GeoJSON and CSV interoperability.
- Independent format inspection using GDAL through pyogrio.
- GeoTIFF placement and raster display.
- Map layers and spatial visualisation.
- TIN generation from sample points.
- Spatial SQL execution and safeguards.
- Map-printing and PDF/SVG output.

### 7.2 Outstanding verification

The earlier testing environment did not fully establish:

- Live map tiles from Esri, OpenTopoMap and AWS.
- Terrain-height retrieval over a real network connection.
- Performance with large raster files.
- Processing of hyperspectral files containing hundreds of bands.

These capabilities require separate verification before being described as fully tested.

---

## 8. External Services and Network Behaviour

ANVAYA uses external services for selected research operations.

The earlier regression report records the following verification status.

| Service | Previously documented status |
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

Network-dependent functionality should handle unavailable services safely and communicate failures clearly.

### Privacy consideration

The existing documentation notes that opening a map with an online background can reveal the viewed geographical area and the user's IP address to the map-tile provider.

This behaviour should remain documented as part of ANVAYA's privacy and deployment guidance.

---

## 9. Installation and Compatibility

The documented installation process requires:

- Python 3.11 or later.
- Application dependencies installed through `requirements.txt`.
- Development dependencies installed through `requirements-dev.txt`.
- Application startup through Streamlit.

### 9.1 Required release checks

1. Create a clean Python virtual environment.
2. Install application dependencies.
3. Install development dependencies.
4. Initialise a new database.
5. Launch the application.
6. Confirm that startup completes without errors.
7. Import a sample Bengali document.
8. Complete a basic annotation and export workflow.
9. Test an existing database from an earlier version.
10. Verify migration, backup and recovery operations.

**Status:** Installation instructions are documented. A fresh installation test against the current release revision has not been established.

---

## 10. Known Limitations

The following limitations are documented in the existing technical documentation and should remain visible to users.

### 10.1 Text and Recognition

- Documents are imported as Markdown or plain text.
- Recognition is rule-based and lexicon-based.
- Recognition proposes candidates; researchers make the final decisions.
- A machine-learning recognition model is not currently included.

### 10.2 TEI Interoperability

- TEI exports are checked for XML well-formedness.
- Validation against the TEI P5 schema or a project-specific ODD has not been established.

### 10.3 Spatial Functionality

- Natural Earth data is relatively coarse and is not suitable for village-level boundary accuracy.
- Natural Earth and geoBoundaries data should not be treated as official Survey of India boundaries.
- Large spatial layers can affect performance.
- The documented maximum layer size is 20,000 features.
- Very large and hyperspectral raster datasets have not been fully tested.

### 10.4 Privacy and Deployment

- The World Historical Gazetteer token is documented as being stored in plain text in `anvaya_settings.json`.
- Online map backgrounds make requests to external providers.
- The application is designed for one researcher on one computer.
- SQLite is not intended as a shared multi-user database.

These are documented technical limitations. They should not automatically be interpreted as defects introduced by version 1.2.0.

---

## 11. Release Verification Action Plan

The following actions are required to complete the 1.2.0 regression assessment.

| Priority | Action | Completion condition |
|---|---|---|
| Critical | Execute the complete pytest suite | Actual results recorded against the release commit |
| Critical | Correct relationship-type merge test | A real relationship is created and verified after merging |
| Critical | Verify database integrity | No unintended data loss or corruption |
| High | Test scholarly corrections | Correction, undo and redo verified |
| High | Test taxonomy operations | Merging preserves dependent records |
| High | Test GIS and raster workflows | Import, display and export verified |
| High | Test application startup | Clean installation succeeds |
| High | Test English and Bengali interfaces | No new rendering or interaction failures |
| Medium | Verify external integrations | Failures are handled safely and clearly |
| Medium | Update release documentation | Actual results and limitations recorded |

### 11.1 Recommended automated test execution

Run from the ANVAYA repository root:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

The execution must take place in the ANVAYA repository, not another project directory.

### 11.2 Required test record

Record the following information from the actual execution:

| Field | Required record |
|---|---|
| Execution date | Actual date and time |
| Git revision | Exact commit SHA |
| Operating system | OS and version |
| Python | Exact interpreter version |
| Dependencies | Relevant package versions |
| Collected tests | Actual count |
| Passed | Actual count |
| Failed | Actual count |
| Skipped | Actual count |
| Warnings | Actual count and relevant details |
| Duration | Actual execution time |

The previous 495-pass and 542-pass results must remain historical records. They must not be substituted for the current release's test results.

---

## 12. Final Assessment

ANVAYA 1.2.0 represents a substantial expansion of the application's scholarly, analytical and spatial research capabilities.

The earlier development stages have documented automated testing, interface verification, GIS interoperability and spatial workflows. The repository also contains dedicated tests for correction management, taxonomy operations, spatial functionality, migration and application compatibility.

Nevertheless, the current release requires:

- A fresh complete automated test execution.
- Correction of the relationship-type merge test weakness.
- Verification of database integrity.
- Manual testing of the newly introduced workflows.
- Clean-installation and compatibility checks.

### Release verification decision

**Status: VERIFICATION PENDING**

The available evidence supports the existence of an established testing process and successful historical test runs. It does not yet establish that all ANVAYA 1.2.0 functionality has passed regression testing.

This report must be updated after automated and manual verification have been completed against the final release revision.

---

**Prepared for:** ANVAYA | অন্বয়  
**Document:** Regression & Release Verification Report  
**Version:** 1.2.0  
**Audited revision:** `6220c13a049976a20c25cc9421a74c10b21d8b32`

**Verification principle:** Report only what has actually been tested. Maintain a clear distinction between current verification, historical evidence and outstanding work.
