# ANVAYA 1.2.0
# Regression & Release Verification Report

**Project:** ANVAYA | অন্বয়  
**Version:** 1.2.0  
**Report date:** 13 December 2026  
**Branch:** `main`  
**Audited revision:** `8f074bb0a0b4eddbf3bd5f1d58030a3737295da4`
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

## 4. Automated Regression Verification

### 4.1 Current release test execution

**Status: PASS**

The complete automated test suite was executed locally against the verified ANVAYA repository revision.

| Verification item | Result |
|---|---|
| Repository | `masudranamondal1-lgtm/ANVAYA` |
| Tested commit | `8f074bb0a0b4eddbf3bd5f1d58030a3737295da4` |
| Branch tested | `main` |
| Local HEAD and `origin/main` | Identical at verification |
| Operating environment | Windows, PowerShell |
| Python | 3.14.7 |
| Pytest | 9.2.0 |
| Full test suite | 551 passed |
| Failed tests | 0 |
| Execution time | 121.94 seconds |
| Focused correction tests | 9 passed |

The full-suite execution completed successfully:

```text
551 passed in 121.94s (0:02:01)
```

The focused correction test module was also executed after strengthening the relationship-type merge regression test:

```text
9 passed in 1.70s
```

The full-suite run was performed after the relationship-test improvement had been committed and pushed. Therefore, the 551 passing result applies to the tested revision rather than only to an earlier development state.

### 4.2 Relationship-type merge regression test

A test-quality weakness was identified and corrected in:

`tests/test_corrections.py`

Test:

`test_merge_relationship_types_keeps_relationships`

The earlier test used a conditional method-availability check when creating a relationship. This could allow the test to pass without exercising the actual relationship-preservation operation.

The revised test now exercises the real database interface and verifies:

1. Dedicated source and target relationship types are created.
2. Relationships using the source types are actually created.
3. The merge operation reports the expected number of moved relationships.
4. Relationship identifiers remain unchanged.
5. Source and target entity identifiers remain unchanged.
6. Relationship descriptions and associated metadata are preserved.
7. Unrelated relationships remain unchanged.
8. Source relationship types are removed.
9. The target and unrelated relationship types remain available.
10. A no-op merge does not modify existing relationships.

The focused correction tests passed, and the revised test was included in the subsequent successful full-suite execution.

### 4.3 Historical test results

Earlier development-stage results remain useful as historical evidence.

| Development stage | Passed | Failed | Date |
|---|---:|---:|---|
| Earlier application-wide test suite | 495 | 0 | 12 December 2026 |
| Spatial stages 7a–7c | 542 | 0 | 12 December 2026 |
| Current verified full suite | 551 | 0 | 13 December 2026 |

The historical results are retained for development traceability. They are not substituted for the current execution result.

### 4.4 Relevant test modules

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

### 4.5 CI and verification limitations

The local full-suite execution is verified. No corresponding push-triggered GitHub Actions workflow run was returned for the tested commit in the earlier workflow inspection.

This does not invalidate the successful local test execution. It means that a successful remote CI run has not been established by the available evidence.

The automated test result also does not independently certify:

- Clean installation on a separate machine.
- Complete manual interface testing.
- All external network integrations.
- Performance with very large spatial and raster datasets.
- Every GIS interoperability workflow.
- Production deployment readiness.

**Automated regression conclusion: PASS.**

The complete local automated test suite passed against the verified revision. Manual and operational verification remains a separate release requirement.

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

The automated regression gate has passed against the verified revision. The remaining work concerns manual, operational and interoperability verification.

| Priority | Action | Status / completion condition |
|---|---|---|
| Critical | Execute the complete pytest suite | **Complete:** 551 passed, 0 failed |
| Critical | Correct relationship-type merge test | **Complete:** strengthened test; 9 focused tests passed |
| Critical | Verify automated database-related regression coverage | **Complete within the scope of the passing automated suite** |
| High | Verify database integrity on representative existing research databases | Pending manual verification |
| High | Test scholarly correction workflows in the interface | Pending manual verification |
| High | Test taxonomy and relationship operations in the interface | Pending manual verification |
| High | Test GIS and raster workflows with representative research data | Pending manual verification |
| High | Test application startup from a clean installation | Pending |
| High | Test English and Bengali interfaces | Pending complete manual regression pass |
| Medium | Verify external integrations | Pending service-by-service verification |
| Medium | Verify large-document and large-raster performance | Pending |
| Medium | Complete release documentation | Update with actual verification evidence |

### 11.1 Automated test execution record

Run from the ANVAYA repository root:

```bash
python -m pytest -q
```

The verified execution record is:

| Field | Recorded result |
|---|---|
| Execution date | 13 December 2026 |
| Git revision | `8f074bb0a0b4eddbf3bd5f1d58030a3737295da4` |
| Repository | `masudranamondal1-lgtm/ANVAYA` |
| Environment | Windows, PowerShell |
| Python | 3.14.7 |
| Pytest | 9.2.0 |
| Collected/executed test result | 551 passed |
| Failed | 0 |
| Duration | 121.94 seconds |
| Focused correction tests | 9 passed |

The previous 495-pass and 542-pass results remain historical records. The current 551-pass result is the release-revision execution result.

### 11.2 Remaining release evidence

The following should be documented separately when completed:

- Clean virtual-environment installation.
- Existing-database migration and recovery.
- Manual bilingual interface testing.
- Representative GIS import/export read-back.
- External-service availability and failure handling.
- Large-document and raster performance.
- User-facing release documentation.

The automated regression result must not be used as a substitute for these separate checks.

## 12. Final Assessment

ANVAYA 1.2.0 represents a substantial expansion of the application's scholarly, analytical and spatial research capabilities.

The current verified revision has passed the complete local automated regression suite:

- 551 automated tests passed.
- No test failures were reported.
- The strengthened relationship-type merge test passed.
- The focused correction test module passed all 9 tests.
- The tested local revision matched `origin/main` at the time of verification.

### Automated regression decision

**Status: PASS**

The automated regression gate is passed for commit:

`8f074bb0a0b4eddbf3bd5f1d58030a3737295da4`

### Overall release verification decision

**Status: PARTIALLY VERIFIED**

The automated regression suite has passed. However, complete release certification requires additional evidence for clean installation, manual interface workflows, representative database preservation, GIS interoperability, external integrations and operational performance.

These remaining checks must not be represented as completed until they have actually been performed and recorded.

### Final conclusion

The available evidence establishes that the complete automated test suite passed against the verified ANVAYA 1.2.0 revision. It does not establish that every user-facing, operational and network-dependent capability has been manually verified.

The report therefore records a successful automated regression result while retaining a clear distinction between completed automated testing and outstanding release verification.

---

**Prepared for:** ANVAYA | অন্বয়  
**Document:** Regression & Release Verification Report  
**Version:** 1.2.0  
**Audited revision:** `8f074bb0a0b4eddbf3bd5f1d58030a3737295da4`

**Verification principle:** Report only what has actually been tested. Maintain a clear distinction between current verification, historical evidence and outstanding work.
