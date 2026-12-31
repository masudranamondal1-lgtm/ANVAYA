# Changelog

## [2.0.0-beta.1] - 2027-01-01

The first desktop version, for testing. The Streamlit version still works as before: `streamlit run app.py`.

### Added
- **A Windows program** with its own installer. Python and everything else it needs are inside. No administrator rights are needed.
- **Rebuilt screens:** Library and import, Reader (mark, analyse, correct and comment beside the text), Search, Names to review,
  Relationships, Workbench, Claims. The other pages open inside the same window as they were.
- **Bring in an earlier database** (Settings). The file is copied, never changed; what was in the app is backed up first.
- Your data has its own folder, apart from the program. Installing a new version or uninstalling leaves it alone.

### Fixed
- Running the rules on a long text is about twenty times faster.

### How it is built
- `service/` serves the core to the window on 127.0.0.1 only, behind a key made at each start. `desktop/` holds the interface
  (Svelte) and the window (Tauri). GitHub builds the installer from the branch `anvaya-desktop`.
- The environment variable `ANVAYA_HOME` chooses the data folder.

## [1.5.0] - 2026-12-30

This version contains the planned releases 1.3, 1.4 (without OCR) and 1.5.

### Added
- **Word and PDF import** with a preview, and warnings for pages without text, old non-Unicode fonts and broken Bengali.
- **Corpus Search**, with a way from each result to its passage.
- **Analysis Workbench**: eight levels, fifteen methods as editable files, rule suggestions, patterns, samples, comparison of versions.
- **Claims and Arguments**: evidence for and against, argument map, project check.
- Line breaks in verse are kept on import. Automatic tests on Windows and Linux (GitHub Actions).

### Fixed
- Numbered IDs failed after DOC-999; 8-character random IDs could repeat in large projects. Existing IDs are kept.
- Search, corrections, bulk import and "same name elsewhere" treat both encodings of য় ড় ঢ় ো ৌ ৎ as the same.
- Deleting a marked word left an empty mark; the mark now goes to the trash and comes back with undo.
- Corrections no longer move offsets into the imported source, and update the content hash.
- Merging entities moves their locations, map features and place data. Two different identifiers from one authority are reported.
  Undoing a merge keeps names added since.
- A relationship from an entity to itself is refused everywhere. Permanent deletion of an entity makes a backup first.
- TEI: headings open divisions, and the export validates against the TEI P5 schema. Gephi files keep undirected relationships undirected.
- Rasters with many bands are no longer turned round. Archives that unpack too large are refused. Labels are escaped.

### Changed
- Schema 9 (a backup is made before the upgrade). `pypdf` is replaced by `pypdfium2`, which reads Bengali far better.

- Bulk import: each import is recorded (in the audit log, no new table); a review panel in Entity Catalogue, Candidate Review and Documents > Bulk import shows how many marks each imported name has, flags names not found, and can mark them again.
- Relationships: new "All relationships" tab (search, counts per type, CSV download).

- Marking a name no longer matches inside other words: আম is found in আমের, আমকে but not in আমি, আমার (applies to bulk import and "same name elsewhere"). New panel "Marks that stop inside a longer word" (Entity Catalogue, Documents) lists existing wrong marks for review and moves the chosen ones to the trash.
- Entity Catalogue table: "Move to trash" column for entities.

- Spatial Analysis: "Places not on the map, and why" (trash, category, no marks in the chosen documents) with a button to show or restore them; "Show only these places" selector above the map.

## Unreleased - Digital Humanities charts and page images
- Text Analysis: four new tabs - word cloud, words through the text (where each word stands and how often it occurs, part by part), entities marked in the same paragraph (heat map) and a style map (principal components of frequent-word use). All download as PNG or JPEG.
- Reader: "Page as PNG / JPEG" draws the current page with the marked names highlighted in their category colours.
- No database changes. Deferred: word trees, Burrows's Delta, sentiment arcs, arc diagrams, stemmata, topic models, timelines.

## Bulk import, and rules + Wikidata together

- Documents → Bulk import: one Excel file (sheets Entities, Relationships, Places) or CSV files with the same columns. A template and your current data can be downloaded in that layout, so a file can go out and come back. Choose a document, a whole corpus or a whole project; the file is checked first (unknown categories, missing names, bad coordinates, duplicates), the preview shows what would be created and where each name stands unmarked in the text, and nothing is saved until you press Import (all or nothing). Names and aliases are then marked in the text, longest first, never over an existing annotation.
- Candidate Review: "Run recognition and Wikidata together" runs the rule-based recognition and the Wikidata lookup in one step. The two now confirm each other: a Wikidata item of the same kind raises a suggestion's confidence by 0.15 and marks it "+ Wikidata", and Wikidata can categorise a word the rules could not. Nothing is accepted automatically. The recognition panel is open by default.
- New dependency: openpyxl (reads and writes .xlsx). Tests: `tests/test_bulk_import.py`.

## [1.2.0] - 2026-12-13

### Added

- **Scholarly text corrections:** correction and commentary tools in the Reader, with correction categories, reasons, bulk corrections, undo and redo, and CSV export. Original imported text remains recoverable.
- **Taxonomy management:** category renaming and merging, with associated entities, annotations, relationships, candidates and other taxonomy data preserved.
- **Relationship-type management:** edit, rename, merge and remove relationship types. Merging preserves the existing relationships.
- **Raster and map support:** GeoTIFF, scanned maps and world-file support, raster visualisation, multispectral composites, normalised-difference indices, 2D, 2.5D, 3D terrain and globe views.
- **GIS interoperability:** expanded vector-format support, including GeoPackage, Shapefile, KML, GPX, GML and TopoJSON.
- **Place and location management:** location candidates, researcher-approved multiple geometries, historical periods, location roles and namesake separation.
- **Spatial analysis:** spatial SQL, map print layouts, street-level views and additional layer-management capabilities.

### Changed

- Improved Bengali annotation and correction workflows, including restoration of previously deleted annotations.
- Expanded Candidate Review with bulk decisions, word-level review and improved handling of Wikidata suggestions.
- Improved the Taxonomy interface by bringing category and relationship-type editors to the top of their respective tabs.
- Expanded Bengali interface translations and terminology.

### Fixed

- Improved annotation consistency following text corrections.
- Improved handling of repeated candidate suggestions and deleted annotations.
- Improved relationship-type merging and preservation of existing relationships.
- Addressed issues identified during the corrections, taxonomy and spatial-analysis development stages.

### Tests

- Added and expanded tests for scholarly text corrections, taxonomy operations, raster and map views, GIS formats and location management.
- Relevant test modules include `tests/test_corrections.py`, `tests/test_rasters_views.py`, `tests/test_geo_formats.py` and `tests/test_locations.py`.
- 
## Stage 8 — Corrections (anvaya-corrections)

- Annotate once: when a name is annotated in the Reader, the same name elsewhere in the document is offered (with a preview, each occurrence can be left out) and marked in one step; case endings after the name are allowed.
- Fix where you read: clicking an annotation in the Reader opens a small editor to change its span, point it at another entity, or delete it (optionally never suggesting the word again). Places keep a "Show on map" button there.
- Categories (Taxonomy → Entity Categories → Rename, merge or remove categories): rename a category, or merge it into another and remove it; entities keep their annotations, relationships and identifiers, and candidates, attributes, sub-categories and lexicon entries follow.
- Wikidata: in Candidate Review, tick "Reject" on any number of suggestions and refuse them for good, for those words or for every word; refused items are removed from the local Wikidata cache; nothing about them is recorded in the database.
- Scholarly text corrections: select text in the Reader → "Correct the text" (a word, a phrase, or the whole paragraph) or "Comment". Every correction needs a kind (OCR error, typographical error, spelling normalised, editorial emendation, restored reading, other) and a stated reason. Corrections can be made only here, everywhere in the document, or everywhere in the corpus (e.g. ইচ্ছামতী → ইছামতী). Documents → Corrections lists them with undo and redo (singly or a whole bulk correction), finds and replaces with a preview, lists comments, and downloads both as CSV. Annotations, candidates and comments move with the text; a change that would cut across an annotation is refused. The imported source text is never altered, so the original reading stays recoverable.
- New tables, created on first use (no existing table is changed): `text_edits`, `text_comments`.
- Fixes after first use: re-annotating a span whose annotation had been deleted restores it instead of failing; the repeated pending suggestions can be shown before removing them; every word found on Wikidata now gets a row (open by default) with Use all / Reject all / Clear all; the review table can fill one decision for every word; Entity Catalogue has "Edit names and categories in a table" (the old spelling is kept as a variant).
- Tests: `tests/test_corrections.py`; the version test now accepts any version number.

## Stage 7c — Rasters and map views (anvaya-rasters-views)

- Rasters (Spatial Analysis → Layers → Add a raster or a scanned map): GeoTIFFs in any EPSG coordinate system (UTM and others are re-projected), single-band or multi-band, continuous or thematic, multispectral and hyperspectral; a zip with an image and its world file (.pgw, .jgw, .tfw, with an optional .prj); or a scanned map (PNG, JPEG, TIFF) placed by the longitude and latitude of its edges. Read locally with tifffile, imagecodecs and pyproj (new requirements); the original file is kept in `anvaya_media/rasters`. Shown as: continuous values with a colour ramp and optional hill-shading; classes with editable names and colours; a colour composite of any three bands; or a normalised-difference index of two bands (the NDVI with near-infrared and red). No-data values are transparent. Each raster records its period, licence and attribution like other layers, is drawn under the vector layers on the map and in printed maps, and can be downloaded as the original file. Limits: 600 MB decoded; display grids of at most 1,600 pixels a side.
- Map views: 2D; 2.5D (tilted, places raised as columns by their mentions); 3D terrain (AWS Terrain Tiles, with a height exaggeration slider, draped with the chosen background); and a globe. Backgrounds: Plain, Detailed and No labels (CARTO), Satellite and Hybrid (Esri World Imagery, with Esri's boundaries and places labels), Topographic (OpenTopoMap), or None. The background's attribution is shown under the map. Each loads only when chosen.
- Street-level view: a place's panel opens Google Street View, Mapillary or OpenStreetMap at its point in the browser.
- Print layout (new tab): the map as a page — title, subtitle, credits line, A4, A3, Letter or 16:9, landscape or portrait, legend, scale bar, north arrow, degree ticks and a locator inset from your layers — previewed, then saved as PDF or SVG (vector, Bengali shaped correctly) or PNG/JPEG at 150–300 dpi. Layers coloured by value keep their colours in print.
- Spatial SQL (new tab): read-only SQL on the database with geometry functions (ST_GeometryType, ST_X, ST_Y, ST_AsText, ST_NumPoints, ST_Length_km, ST_Area_km2, ST_Contains, ST_Distance_km, ST_DWithin_km, ST_InBBox), example queries, results as a table, on a map when they have coordinates, and as CSV. Queries are stopped after 8 seconds and show at most 5,000 rows.
- Tests: `tests/test_rasters_views.py`.

## Stage 7b — Every vector type and the GIS export formats (anvaya-gis-formats)

- Reading: heights (Z) are now kept from WKT, WKB/GeoPackage, KML altitude, GPX elevation and Shapefile Z types; M values (which GeoJSON cannot hold) are kept as the property `m_values`; TIN, Triangle and PolyhedralSurface (WKT and WKB) are read as a MultiPolygon of their faces marked `surface`. EWKT with SRID=4326 is accepted. A zipped Shapefile may now hold several .shp files (points, lines and areas); all are read.
- Layers: colour a layer by a numeric property or by height (light for low values, dark for high); make a surface (TIN, Delaunay triangulation) from a point layer, as a new layer that keeps the source's licence, attribution and period; offer a layer's linked features as candidate locations of their places (Review locations). Download a layer as GeoJSON, GeoPackage, Shapefile (zip), KML, GPX, CSV with WKT, GML 3.2 or TopoJSON.
- Export → Places (GIS formats): the same formats for the places, with every approved shape (role, main or not, certainty, period, source) or the main location only. GeoPackage files are written without GDAL (WGS 84, one geometry type per table, heights kept); Shapefiles come one per kind (points, lines, areas) with .prj and UTF-8 .cpg, outer rings clockwise; field names longer than 10 characters are shortened and listed. GPX holds points and lines only; areas left out are counted.
- Deep map: places whose main shape is several points (MultiPoint) are drawn at each point.
- Tests: `tests/test_geo_formats.py` (every format written and read back; GeoPackage tables, Shapefile ring order, GML ids, TopoJSON arcs).

## Stage 7a — Approving locations, several shapes per place, namesakes (anvaya-locations)

- Database version 8 (approved): two new tables. `location_candidates` holds every location found online or in a file until the researcher decides; `entity_geometries` holds a place's approved shapes, each with a role, certainty, period and source, one of them the main location. Opening an older database makes a verified backup first; locations already stored are taken over as approved shapes the first time a place is opened.
- Nothing becomes a location on its own any more. "Find locations" (Places and shapes) searches Wikidata (the linked item, or by name) and OpenStreetMap (by the relation Wikidata records, and up to eight matches by name in the countries you choose, or worldwide) and keeps everything as candidates. World Historical Gazetteer points and Wikidata coordinates accepted in Candidate Review become the main location only for a place that has none; otherwise they wait as candidates.
- New tab Spatial Analysis → Review locations: for each place, its candidates on a small map, numbered, beside its approved shapes and the middle of the text's other located places; a table with type, administrative area, country, shape, source, identifier, distance from the text's places and a match score. Decide per row: approve as main location, approve as an additional shape (with a role: settlement, administrative area, river or water body, forest or landscape, road or route, site, historical extent, other), reject (never offered again), or separate a namesake into a new place of the same category and move the mentions that belong to it. Single matches can be approved together after checking the list.
- Places and shapes: "Drawn as" stays as the researcher sets it (found shapes never change it); new columns for the number of approved shapes and of waiting candidates. The new location editor shows a place's shapes on a map; mark the main one, change role, certainty and period (from–to), remove a shape, turn a shape into its centre point or bounding-box area, keep one part of a multi-part shape, edit coordinates as GeoJSON or WKT, or add a location by hand: a point, an approximate area round a point (radius in km), or pasted GeoJSON, WKT or "latitude, longitude".
- Deep map: a place's additional shapes are drawn in a lighter tone (Deep map → Every approved shape of a place).
- Tests: `tests/test_locations.py`; the phrase test now also checks bare `tr()` calls and `*_LABELS` tables.

## Stage 6c — Every page in English and Bengali; documentation for 1.0.0 (anvaya-1.0)

- Bengali interface on every page: Projects, Documents, Manual Annotation, Relationships, Taxonomy, Trash and Recovery, Lexicon, Entity Catalogue, Candidate Review's remaining panels and the place-data tab. Labels, help text, messages, tab names and fixed choices are translated; names, passages and data stay as written. Numbers inside messages use Bengali digits in Bengali.
- Phrasebook: `locales/phrases.bn.json`, read by `i18n.tr("English text", **values)`; English is the fallback. `tests/test_phrasebook.py` checks that every phrase has Bengali with the same placeholders, that no entry is unused and that the forbidden terms (পদার্থ, সত্তা, প্রেরণ) do not appear.
- Terminology: the scope captions now say কর্পাস, and the JSON export note says পাঠপ্রমাণ, as in the glossary. "AI Candidate Review" is now "Candidate Review" everywhere.
- Settings: the note that Bengali covered only some pages is removed.
- Help: what goes online now lists World Historical Gazetteer, the context-layer sources and the map tiles (with how to turn them off), the files kept beside the database, and a seven-step workflow.
- Requests to Wikidata and GeoNames identify themselves as ANVAYA/1.0.
- Documentation: README rewritten for ANVAYA 1.0.0; new `docs/USER_GUIDE.md`, `docs/PRIVACY_AND_NETWORK.md`, `docs/DATA_MODEL.md` (schema 7) and `docs/REGRESSION_REPORT.md`; the earlier TextEncode roadmap, architecture, audit and data-model documents moved to `docs/archive/`.

## Stage 6b — Gazetteers and online layers (anvaya-gazetteers)

- Reader: Previous page / page / Next page under the text, moving the same page as the box at the top; changing page from the bottom returns to the top of the new page.
- Settings: a World Historical Gazetteer API token (from the WHG profile page, after signing in with ORCID), kept in the settings file beside the database and sent only to whgazetteer.org with the researcher's own lookups.
- Spatial Analysis → Gazetteers tab:
  - WHG matching (Reconciliation API): chosen places with countries, an optional circle round each place's current location and an optional period, in batches of 50, one retry after a "too many requests" answer. Candidates are listed with source, country, score and distance from the place's location; "No match" is the default; nothing is saved until Save. Saving fetches the WHG record and stores its identifier, the source's own identifier (Wikidata, GeoNames, OpenStreetMap or TGN; never a second Wikidata ID), a snapshot, the Bengali, English and untagged names if chosen, and its location only for places that have none (marked historical). Parsing was written against real WHG responses.
  - Identifiers listed by Wikidata: GeoNames, OpenStreetMap, Who's On First (P6766) and Getty TGN (P1667) identifiers offered for confirmation; older Wikidata records can be refreshed to read the new ones.
- Spatial Analysis → Layers → Add a layer from an online source, for the area round the located places (adjustable margin):
  - OpenStreetMap through Overpass: rivers, water bodies, settlements, ghats and ferries, markets, places of worship, historic sites, forests, main roads, railways; one request per click; areas over about 165 × 165 km refused; ODbL attribution recorded.
  - geoBoundaries (gbOpen) ADM1–ADM3 for India and neighbouring countries, with the licence and source recorded per layer.
  - Natural Earth (public domain, 1:10 million): rivers, lakes, coastline, countries as India claims them (Natural Earth's India point of view, not the Survey of India boundary), states, populated places. Features are kept when any part meets the area.
- New authorities (data, not schema): WHG, OpenStreetMap, Who's On First, Getty TGN.
- Tests: `tests/test_gazetteers.py` (with trimmed real WHG responses in `tests/fixtures/whg_bangaon.json`), Reader paging test.

## Stage 6a — Deep map (anvaya-deepmap)

- Database version 7 (approved): two new tables, `map_layers` (name, kind, source and query, licence, attribution, historical period, style, order, Trash) and `layer_features` (geometry, properties, period, certainty, researcher-confirmed link to an entity). Opening an older database makes a verified backup first, then upgrades it in one transaction.
- Layers tab: import GeoJSON, CSV (latitude/longitude or WKT), KML/KMZ, GPX, zipped Shapefile (pyshp) or GeoPackage, read locally. Projected files are refused with a message on converting them; external entities in XML are not resolved. Each layer records whether it is historical (with its period) or present-day, its source, licence and attribution; it can be shown or hidden, coloured, made transparent, reordered, edited, downloaded as GeoJSON and moved to Trash (restore or permanent delete there, after a backup).
- Linking layer features to places: chosen in a table, or suggested where names match exactly (aliases, transliteration, nukta forms and case ignored; a name matching two places is never guessed); nothing is linked until applied; every link is audited.
- Deep map on the Map tab: read the map with one document and a story slider (passage range); narrative path in reading order (pale to dark, repeats collapsed; the route is also listed with passage numbers); places mentioned together as arcs; a heat surface of mentions; rings round places whose location is approximate, historical or unverified; the researcher's layers; notes and testimonies.
- Notes pinned to places: note, oral testimony, archival source, field visit or image, with period, citation and an optional image (kept in `anvaya_media/` beside the database).
- Clicking a place shows the passages that name it (each opens the Reader at that passage, marked), its notes, and the historical or present-day records linked to it. Clicking a highlighted place in the Reader opens it on the map.
- Map images now include the researcher's layers beneath the places, the narrative path with arrows, dashed or ringed uncertain locations, and every layer's attribution. A caution about the Survey of India boundary is shown wherever maps are exported.
- Export: Linked Places format (JSON-LD), the format World Historical Gazetteer accepts, with names and languages, category, certainty, authority links and citing documents, plus checks (places without an authority link, base identifier).
- requirements.txt: pyshp>=2.3. Tests: `tests/test_deepmap.py`.

## Stage 5c — Charts, maps and network images (anvaya-visuals)

- Every chart can be downloaded as PNG or JPEG (200 dpi, white background, title, subtitle and source line). Images are drawn only when a button is clicked.
- Images use "ANVAYA Chart", a merge of Inter and Noto Serif Bengali built by `tools/make_chart_font.py` (OFL), and matplotlib 3.11 or later, which shapes Bengali (conjuncts, vowel signs, spaces) correctly. The Vega image converter was tested and rejected: it drops the width of া and ী and the spaces between Bengali words.
- Dashboard: mentions by category; mentions by document and category (when there is more than one annotated document).
- Text Analysis, rebuilt and bilingual: words per document; the most frequent words; the most frequent n-grams (tables kept under each chart); where a searched term occurs in each document; a new tab "Entities through the text" with where the most mentioned entities occur from beginning to end of a document, and categories through the text in equal parts.
- Entity Catalogue: the most mentioned entities chart can be saved; each entity profile shows where the entity appears in each document.
- Spatial Analysis: base map choice (plain, detailed, no labels, none); points sized by mentions; a printable map image with lines, areas, points, names, degree ticks, scale bar, north arrow and legend (no online base map); the most mentioned places.
- Network Analysis: a network image (seeded layout, so the same network gives the same picture; overlapping names are left out and counted in the footer); the most connected entities.
- requirements.txt: matplotlib>=3.11. Without matplotlib the app works and says how to install it where the image buttons would be.
- Tests: `tests/test_figures.py`.

## Stage 5b — Network Analysis and Export (anvaya-network)

- Network Analysis has two networks: "Mentioned together" (entities in the same passage, line thickness = number of shared passages, built from your annotations) and "Recorded relationships" (typed, with direction). With fewer than five recorded relationships the page opens on "Mentioned together".
- Category colours with a legend, node size by mentions, filters for categories, "Mentioned together at least" and "Show at most", and "Focus on an entity" (the entity and its direct links). Clicking an entity shows its links with counts, and "Focus on this".
- Links as a table, with downloads of the current view (GEXF, nodes CSV, links CSV).
- Export is rebuilt in four tabs: whole dataset (JSON), TEI XML, network (GEXF and CSV, either network), places (GeoJSON). Each says what the file contains and shows checks: counts, mentions whose offsets no longer match the text, well-formed XML, how many mentions TEI could encode and which could not (overlapping mentions, listed with context), links pointing nowhere, places without a location, coordinate ranges. TEI is checked for well-formedness only and is not claimed to be valid against the TEI P5 schema.
- GeoJSON features now carry the entity's category. Export file names start with `anvaya_`.
- The analysis-scope picker (Network, Spatial, Text Analysis) is bilingual.
- Tests: `tests/test_network_export.py`.

## Stage 5a — Spatial Analysis (anvaya-spatial)

- Spatial Analysis now lists only places and rivers (and their sub-categories) mentioned in the chosen scope. People and other entities are never drawn.
- Each place is drawn as a point, a line or an area. Rivers, roads and canals default to lines; settlements, regions, forests and lakes to areas; everything else to points. For the plain Place category the ending of the name decides (…নদী, …খাল, …রোড a line; …পাড়া, …পুর, …গ্রাম, …গঞ্জ an area). The researcher can change any of these in the Places and shapes table; the choices are kept in `anvaya_spatial_kinds.json` beside the database (no schema change).
- "Fetch spatial data" (only when the researcher clicks it, for ticked places): points from Wikidata (P625) for places with an accepted Wikidata link; lines and areas from OpenStreetMap via Nominatim, using the OSM relation Wikidata records or else the name, limited to India and Bangladesh, one request a second. Only the identifier or name is sent. Existing coordinates are never overwritten; long shapes are thinned to about 1,500 vertices.
- Map: category colours, toggles for points, lines and areas, a category filter, light or dark base map following the theme, hover names, and a details panel for the clicked place showing what is mentioned in the same passages.
- The manual coordinates form is kept, under "Enter or correct coordinates by hand", and translated.
- All Spatial labels are bilingual. Tests: `tests/test_spatial.py` (network mocked).

## 1.0.0 (in progress) - Candidate Review: table view by default

- New default view, "All words (table)": every pending word in one table with its count, an example in context, what it would link to and any agreeing Wikidata match. Choose a decision (Accept, Reject, Never suggest) for as many words as you like, edit the text to link (for example drop a case ending), the entity name or the category in place, and press Apply once. A name that matches an existing entity or one of its other names links to it; otherwise a new entity is created. Text that is not part of the word is refused and the word stays pending.
- "Word by word" keeps the single word list and moves to the next word by itself after each decision; the Previous, Next and Skip buttons are gone.
- "Each occurrence" and "Decisions and corrections" are unchanged.

## 1.0.0 (in progress) - stage 4b fixes: cleaner review queue, better Wikidata matches

- Recognition never suggests text you have already linked (with or without its case ending). Previously a word linked as নীলকুঠি was suggested again as নীলকুঠির on the next run: on Ichhamati about a quarter of the pending queue (395 of 1,614) repeated linked text.
- Candidate Review shows how many old pending suggestions repeat linked text and removes them with one click (linked mentions, accepted and rejected suggestions untouched; recorded in the audit log).
- Wikidata: books, films, songs and other works that only share the name are no longer offered as matches, and items whose kind is unknown are not shown; this also applies to results already looked up.
- The review card again shows the examples directly under the word, before the Wikidata match and the decision.

## 1.0.0 (in progress) - stage 4c: Entity Catalogue

- Entity Catalogue: the seven tabs are kept with shorter names (Catalogue, Profile, Variants and merge, Place data, Add, By document, Identifiers). The catalogue table shows name, category (in its category colour), mentions, documents, written forms and the suggest switch; internal IDs are no longer shown in the table (they stay available in the side panel and the Profile).
- Selecting one row opens a side panel: name, category, counts, written forms, other names, description, Wikidata and other identifiers, coordinates, two example passages, the internal ID (folded), and "Open full details", which switches to the Profile tab with that entity. Selecting several rows shows the bulk actions (merge, change category, automatic suggestion, move to Trash) in the same place. The frequency chart is in a pop-over.
- Category names are shown in Bengali in the Bengali interface for all 52 built-in and pack categories (ব্যক্তি, স্থান, নদী বা জলাশয় …) in the catalogue, Reader hover cards, Candidate Review, the Dashboard chart and every category picker; categories you create are shown exactly as you named them.
- Bengali labels for the Profile, Variants and merge, Add and By document tabs, and for the Each occurrence view of Candidate Review.

## 1.0.0 (in progress) - stage 4b: Candidate Review with Wikidata

- Candidate Review (`ui/review_queue.py`): one word at a time, with Previous / Next / Skip; the word large, its suggested category as a coloured label, how it was suggested (dictionary-based, grammar-based, rule-based), count and confidence, and a "machine suggestion · review pending" state. Decision and action buttons come before the examples; 2 examples are shown, the rest in a fold-out. Views: One word at a time, Each occurrence, Decisions and corrections. Recognition settings and the confidence filter are folded away.
- Wikidata look-up (`modules/wikidata_lookup.py`): a button looks up the pending words (and their forms without a case ending) in batches; only the words are sent, never passages; results are kept in `anvaya_wikidata_cache.json` beside the database, so no word is looked up twice. Each card shows the matching items with description and type, marks the one whose type agrees with the suggested category (✓), and records its identifier on accept; places also receive Wikidata coordinates if they have none. Disambiguation pages and name-only items are left out.
- "Words where Wikidata agrees with the suggested category": a table of planned actions (link to an existing entity or create one, the case ending left out) to accept together after a confirmation tick.
- Settings → Wikidata, and Run recognition: an optional automatic look-up of new suggestions after each run, off by default.
- When Wikidata cannot be reached, a short message says so and nothing changes.

## 1.0.0 (in progress) - stage 4a: Reader and Dashboard

- Reader (`ui/reader_page.py`, `ui/reader_view.py`): a centred book page with paragraph numbers in the margin (Bengali digits in the Bengali interface) for citation; passage IDs on hover. Select any word or phrase and press Annotate to link it to an existing entity or create one; by default the word is marked without its case ending (নীলকুঠির → নীলকুঠি), with the whole selection or single words as alternatives. The selection is checked against the stored passage before saving (an ambiguous mismatch is refused, never guessed). Copying text works as usual.
- Reader highlights: ochre with a small category-coloured dot; a hover card shows the entity, its category and how often it is mentioned; highlights can be switched off or limited to chosen categories. Reading settings (font size, line spacing, width) in a pop-over, saved between sessions; distraction-free reading hides the sidebar and headers.
- Dashboard (Research Overview, `ui/dashboard_page.py`): five summary figures; recent documents with passages, mentions and suggestions still to review (select a row to open it in the Reader); mentions by category in the category colours; work waiting with a review progress bar and a link to Candidate Review; data health and repair; database backup in a fold-out. The decorative drawing and the database path are gone.
- The sidebar shows the document you just opened (it is now drawn after the page).
- Help and About no longer lists file locations.

## 1.0.0 (in progress) - stage 3: shell and language system

- English / বাংলা switch in Settings (English is the default). All interface text now comes from `locales/en.json` and `locales/bn.json` by stable keys, with the approved glossary in `locales/terminology.json` (Entity = উপাদান, Candidate = সম্ভাব্য উপাদান, Review = পর্যালোচনা, Reject = নাকচ, Export = রপ্তানি …). `utils/i18n.py` gives `t()`, `term()` (the other language in brackets on first use, can be switched off) and `num()` (Bengali digits in Bengali prose). Data is never translated. In this stage Bengali covers the menu, every page heading, Settings, Help and the trash relationship actions; page contents follow in stages 4 and 5.
- New menu names: Projects, Reader, Candidate Review, Taxonomy, Trash and Recovery, Export, and a new Help and About page (what ANVAYA is, where the database and settings live, what goes online, the glossary, credits).
- Page headers: smaller serif title, the title in the other language beneath, one-line description, less empty space above.
- Sidebar shows the current project and the document last opened in the Reader; footer with credit, version (from `VERSION`) and "local-only".
- Trash: deleted relationships can now be permanently deleted, one at a time or all at once, each after a confirmation tick and an automatic database backup; their evidence goes with them and the deletion is written to the audit log (`db.permanent_delete_relationship`).

## 1.0.0 (in progress) - ANVAYA | অন্বয়: design foundation

- New identity in the sidebar and browser tab: the অ seal with ANVAYA / অন্বয় (`static/brand/`, lettering drawn as outlines so it shows the same everywhere).
- Two themes, Warm Ivory (light) and Ink-blue Black (dark), defined once in `ui/tokens.py`. The theme is now set through Streamlit's own theme settings, so buttons, tables, alerts and inputs match the page whatever the computer's light/dark setting (previously the Dashboard table, the green "Data health" box and the filled buttons were dark on a light page and unreadable). Older theme names are mapped (Classic Light, Eye Comfort, High Contrast → Warm Ivory; Dark Research → Ink-blue Black).
- Fonts are served from `static/fonts/` (Tiro Bangla, Noto Serif Bengali, Source Serif 4, Inter, IBM Plex Mono; SIL OFL) instead of Google Fonts: the app no longer needs the internet to display text. Usage statistics to Streamlit are switched off and the Deploy button is hidden (`.streamlit/config.toml`, generated from the tokens).
- Highlights never split a Bengali letter cluster (`ui/bengali_text.py`): a mention that ends before a vowel sign or inside a conjunct is drawn to the end of the cluster (গাছে|র, not গাছ|◌ের). Stored offsets are unchanged. Used by the Reader, Candidate Review and the Entity Catalogue.
- Theme and reading settings are saved between sessions in `anvaya_settings.json` beside the database (not in the database).
- Network graph labels and colours follow the theme (labels were black on the dark theme).
- `VERSION` file (1.0.0); Settings shows it. Requires Streamlit 1.50 or newer.

## Unreleased - expanded categories and relationship types

- Taxonomy Manager → 📦 Add from packs (`database/taxonomy_packs.py`): 40 optional entity categories, hierarchical (Profession, Kinship term, Deity, Fruit/Tree/Flower/Crop under Plant, Bird/Fish/Insect/Mammal under Animal, Settlement/Region/Building under Place, Food/Tool/Vehicle under Material object, Festival, Text/book, Time/season, Natural phenomenon …) and 39 relationship types grouped as Kinship, Social, Work & power, Space, Ecology, Economy, Belief, Interpretation (parent_of, spouse_of, sibling_of, friend_of, works_for, has_profession, lives_in, flows_through, grows_in, catches, worships, compared_to …). Ticked items only; names never duplicated; missing parents created.
- "➕ New category…" (with optional parent) in AI Candidate Review (by word and one by one) and Manual Annotation; categories are shown as "Parent › Child".
- "➕ New relationship type…" while adding a relationship.
- Lexicon: built-in starter word lists (professions, fruits, trees, flowers, crops, birds, fish, insects, mammals, reptiles, boats/vehicles, festivals, money/measures, kinship, months/seasons, natural events) into the matching categories.


## Unreleased - Place data from Wikidata

- Entity Catalogue → 🌍 Place data (`ui/place_data_tab.py`, `modules/place_data.py`): place and river entities (including sub-categories) are matched to Wikidata (Bengali then English search; candidates with coordinates in South Asia first); the researcher confirms each match or types an id.
- Stored per entity, with a dated snapshot (`entity_external_data`): identifier and URI, Bengali/English names and aliases, coordinates (P625, preferred rank, deprecated ignored), type (P31), administrative chain (P131 upwards), country, population, GeoNames id, OpenStreetMap relation, Wikipedia titles. Options: set coordinates (source "Wikidata Q… (P625)"), add names as aliases, fill empty descriptions. Refresh and remove; "fetch data" for entities that already carry a Wikidata id (e.g. from the lexicon).
- Entity profile shows the place record with a small map and links.
- Exports: TEI places get `<country>`, `<region>` (administrative chain) and `<location><geo>`; aliases now reach TEI (they were split on ";" but stored comma-separated); sub-categories of Place/Person are exported as places/persons. JSON export includes `place_data`.


## Unreleased - Lexicon (birds, fish, insects, plants, places ...)

- New Lexicon page (`ui/lexicon_page.py`, `database/lexicon.py`): word lists per category with provenance (source, Wikidata item, date), enable/disable, edit, delete, CSV export.
- One-time Wikidata seed (`modules/lexicon_wikidata.py`): birds, fish, insects, mammals, reptiles, amphibians, arachnids, molluscs, crustaceans, plants, fungi, settlements and rivers/lakes in India and Bangladesh. Item ids are verified against their English names (and corrected by name search) before downloading; results are previewed before saving; the SPARQL can be run manually and the CSV imported. Only the query is sent.
- Proposals from the researcher's texts (`modules/lexicon_text.py`): words before or joined to a kind-word (পাখি, মাছ, গাছ, ফুল, লতা, পোকা, সাপ ...), with counts, share and examples; genitive forms merged; number words excluded.
- Import of TXT/CSV/TSV word lists (including Wikidata Query Service CSV) and manual entry.
- Recognition matches enabled lexicon words in any inflected form, joined forms (আমগাছে, কাশফুলের), variants and spelling variants (method `lexicon`, 0.8); entity names win; lexicon words are not taken as personal names.
- Creating an entity from a lexicon suggestion fills in the scientific name and records the Wikidata identifier.
- Spelling variants keep চন্দ্রবিন্দু (চাঁপা is not চাপা).


## Unreleased - second page-by-page audit

- Bengali spelling variants are one name (চ্ছ/ছ, ী/ি, ূ/ু, ণ/ন, শ/ষ/স, ৎ/ত, চন্দ্রবিন্দু): ইচ্ছামতী/ইছামতী/ইছামতি match the same entity (dictionary match at 0.85, variant suggestions, preselection).
- Text Analysis: word frequency and n-grams can hide function words and verb forms (default on); cached again (an edit had detached the cache; 16 s -> under 3 s).
- Metric cards wrap three per row with thousands separators; labels and numbers no longer break mid-word in narrow windows.
- Network graph: visible edge colour, smaller height so it sits on screen, usage hint.
- Trash & Recovery lists deleted projects with Restore and backed-up permanent delete (they could not be recovered anywhere before).
- Entity Catalogue "Add entity" uses the audited create path and warns when the name (or a spelling variant) already exists.


## Unreleased - data health and repair, page-by-page audit fixes

- Data health check on the Dashboard (`database/repair.py`, also `python -m database.repair textencode.db [--apply]`): restores entities renamed after wrong links (from the audit log), returns mass mis-links (an entity with >= 3 written forms unlike its names) to the review queue, and puts bulk-rejected person/place names back to pending. Backup first; nothing is deleted.
- Fix: deleted projects were counted on the Dashboard and offered as import targets on Documents (`db.get_projects` now excludes them).
- Manual Annotation rebuilt: no preselected entity, link to an existing or a new entity, any occurrence can be chosen (the old form always saved the first), passage search, active profile.
- Relationships: the target list no longer defaults to the source entity.
- AI Candidate Review renders only the chosen view (faster). `সায়েব` and other title variants are titles, not names.
- Catalogue explains an empty list and where entities come from.


## Unreleased - review safety and data repair (audit of 11 Dec)

- Fix (serious): a review card defaulted to "Link to existing entity" with the first entity in the list already selected, so "Apply" silently linked names to that entity (28 mentions were linked to ইছামতী). The decision now defaults to "Create new entity" unless a matching entity exists, and the entity list starts empty.
- Fix: "Reject all with this text" now needs a confirmation. A rejection no longer blocks future suggestions; only "Reject and never suggest this word again" does (`suppressed_forms`, manageable in the app).
- New default review mode "Review by word": one decision per word for all its occurrences, with sample contexts, suffix/word trimming, create/link/reject/never-suggest.
- New "Decisions & corrections" panel: links made per entity with a warning for forms unlike the entity's names and "Return these to review"; rejected words with restore (including one click for words partly rejected and partly accepted/pending); the never-suggest list.
- Entity Catalogue: shows only entities mentioned in the chosen documents by default (scope: all / never mentioned), trash all unmentioned entities, per-entity "suggest automatically" switch (new column `entities.auto_suggest`, migrated with backup), wrong-link warning with return-to-review, edit history with restore, rename to a written form only via an explicit step.
- Engine: clitic forms (মেধাও, সুজাতাই) are no longer proposed as new names when their base is excluded; entities with automatic suggestion off are not dictionary-matched. One-by-one review is paged (20 per page) and uses the active taxonomy profile.


## Unreleased - other entity types, variants, catalogue and relationship management

- Recognition of places, rivers, institutions and events (`modules/bengali_nlp/named_heads.py`): apposition with a head noun (মরালী বিল, তুরাগ নদ), naming clauses (নদীর নাম মরালী), toponymic endings (-পুর, -গঞ্জ, -নগর, -পাড়া, -তলা ...) with locative use, and recurring multi-word institution/event phrases (শ্রীমা মহিলা সমিতি, শিমুলপুর প্রাথমিক বিদ্যালয়). Modifiers that precede many different nouns (ঘন, সবুজ) are rejected; genitive forms are proposed without the suffix. Person/place conflicts are resolved by comparing the two kinds of evidence.
- Fix: compound and discovered candidates were filed under "Other" because the researcher's categories are named "River or hydrological feature", "Place" etc.; categories are now matched by keyword (`modules/bengali_nlp/categories.py`).
- Name variants (`modules/bengali_nlp/variants.py`): base name after removing honorific/kin-title/case ending (দেব/দেবদা/দেববাবু), spelling variants (শিপ্টন্/শিপটন), short forms (দেব/দেবব্রত, only proposed when both occur in a shared document).
- AI Candidate Review: the matching existing entity is preselected (name, alias or base name); "Apply to all N pending suggestions reading X" links every occurrence with the same edit.
- Entity Catalogue rebuilt (`ui/entity_catalogue.py`, `database/entity_ops.py`): frequency table with mentions, documents and each written form's frequency, filters, chart, CSV; bulk merge / change category / move to Trash; entity profile with full editing (name, category, aliases, transliteration, description, notes), "use this written form as the name", per-document counts, paged mentions with move-to-another-entity and unlink; variant suggestions with one-click merge or "not the same"; manual merge; merge history with exact Undo.
- Relationships rebuilt (`ui/relationship_manager.py`): add with category-filtered entity pickers and a passage that mentions both as evidence; duplicate prevention; co-occurrence suggestions (entities in the same passage) with create / "not related"; browse with filters, bulk assessment, bulk Trash, CSV; edit, swap direction, evidence verification and removal; relationship types add/edit/delete (delete only when unused). Fixes the old page returning before the "Add" form when a scope had no relationships.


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
