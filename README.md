# ANVAYA | অন্বয়

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25113234.svg)](https://doi.org/10.5281/zenodo.25113234)

**A Tool for Text Encoding · টেক্সট এনকোডিংয়ের যন্ত্র**

ANVAYA is a local-first, Bengali-first Digital Humanities workstation for reading texts closely and turning what they name —
people, places, rivers, plants, institutions, practices — into research data you can check, map, connect and publish.
It runs on your own computer, as a Windows program or from the source (Python, SQLite). Your texts and annotations never leave it.

Version 2.0.0-beta.1 · designed and built by Masud Shaon · formerly *TextEncode*

---

## Principles

- **The researcher decides.** Recognition proposes; nothing becomes an annotation, a link to an authority, a place location
  or a relationship until you accept it. Every change is written to an audit log.
- **Text first, evidence kept.** An entity is distinct from its mentions; every mention keeps its exact position in the text
  (Unicode code points), and relationships carry the passages that support them.
- **Bengali first.** Bengali conjuncts, vowel signs and nukta letters are handled everywhere — in highlights, matching,
  search, charts and saved images. The interface is in English or Bengali, with an approved glossary
  (`locales/terminology.json`).
- **Local first.** Nothing is sent anywhere unless you press a button that says so, and then only names, identifiers,
  coordinates or a map rectangle — never passages. See [docs/PRIVACY_AND_NETWORK.md](docs/PRIVACY_AND_NETWORK.md).
- **Nothing is lost by accident.** Deleting moves things to Trash; permanent deletion asks for confirmation and makes a
  backup first; database upgrades make a verified backup before they start.

## The Windows program (beta)

1. On GitHub open **Actions → Windows installer**, choose the newest run with a green tick, and download
   **ANVAYA-Windows-installer** at the bottom of the page. You must be signed in to GitHub.
2. Unzip it and run the file inside. Windows may say it does not know the publisher, because the program is not signed:
   choose **More info → Run anyway**.
3. The app starts empty. To bring in your earlier work, open **Settings → Bring in an earlier ANVAYA database** and choose
   your `textencode.db`. The file is copied and stays as it is.

It needs Windows 10 or 11, 64-bit. To build it yourself: `npm --prefix desktop ci`, `npm --prefix desktop run build`,
`python tools/bundle_core.py` (needs [uv](https://docs.astral.sh/uv/)), then in `desktop`
`npx tauri build --config src-tauri/tauri.release.json` (needs [Rust](https://rustup.rs)).

## What it does

| Area | Pages | What you can do |
|---|---|---|
| Workspace | Dashboard, Projects, Documents, Reader | Organise projects and corpora; import Markdown and plain-text files; read with category highlights, paragraph numbers and hover cards; select words to annotate them; move between pages from the top or the bottom of the text. |
| Annotation | Candidate Review, Manual Annotation, Entity Catalogue, Relationships | Review recognised words in one table (accept, reject, edit, correct the category, link to Wikidata) or word by word; annotate by hand; merge spelling variants; describe entities; record typed relationships with evidence and an assessment. |
| Analysis | Text Analysis, Network Analysis, Spatial Analysis | Word and n-gram frequencies, concordance, where entities and categories occur through a text; networks of entities mentioned together or of recorded relationships; the deep map. |
| Configuration | Taxonomy, Lexicon, Trash and Recovery, Export, Settings, Help | Categories, relationship types and metadata; word lists for recognition; restore or delete; exports with checks; language, theme, reading settings, WHG token. |

### Analysis at every level

- **Corpus Search** finds a word or phrase in all your texts, whichever way য়, ড় or ো was typed, and opens its passage.
- **Analysis Workbench** marks words, phrases, clauses, sentences, lines, paragraphs, sections and whole texts under fifteen
  methods: language, grammar, verb and agency, stylistics, plot, narrative voice, structure, logic, claims in the text,
  rhetoric, theme and motif, time and place, quotation and allusion, editions and translations, prosody. Rules suggest; you decide.
  Marks can be counted, compared across texts and sampled, and you can write your own methods.
- **Claims and Arguments** joins claims, hypotheses, proposals and theses to passages and counts, for and against, and tests
  every quotation and count again.

### The deep map (Spatial Analysis)

- **Places as the text has them:** only place-type entities, drawn as points, lines (rivers, roads) or areas (villages,
  towns, forests), coloured by category and sized by mentions.
- **Read the map with a document:** a story slider limits the map to a range of passages; the narrative path joins places in
  reading order; arcs join places mentioned in the same passage; a heat surface shows where the text lingers; rings and
  dashes mark locations that are approximate, historical or unverified.
- **Map and text linked both ways:** click a place for the passages that name it and open any of them in the Reader;
  click a highlighted place in the Reader to see it on the map.
- **Layers:** import GeoJSON, CSV (coordinates or WKT), KML/KMZ, GPX, zipped Shapefiles or GeoPackage, or fetch
  OpenStreetMap features, geoBoundaries boundaries and Natural Earth layers for the area round your places. Each layer
  records whether it is historical (with its period) or present-day, its source, licence and attribution. Link layer
  features to your places by hand or from exact name matches.
- **Notes and testimonies** pinned to places: notes, oral testimony, archival sources, field visits, images.
- **Approving locations:** everything found online or in a file waits as a candidate; namesakes are compared on a map by
  their distance from the text's other places; a place can keep several shapes with roles (a town and its district).
- **Rasters:** GeoTIFFs (any EPSG system; single-band, multi-band, multispectral; continuous or thematic), images with world
  files, and scanned maps placed by their corners — as colour ramps with hill-shading, named classes, band composites or the NDVI.
- **Views:** 2D, 2.5D, 3D terrain and globe, over Plain, Satellite, Hybrid or Topographic backgrounds; street-level links;
  a print layout (PDF, SVG, PNG, JPEG); and read-only Spatial SQL with geometry functions.
- **Gazetteers:** match places with World Historical Gazetteer (with your token) and Wikidata; add the GeoNames,
  OpenStreetMap, Who's On First and Getty TGN identifiers Wikidata lists.

### Charts, maps and images

Every chart, the map and the network can be saved as PNG or JPEG (200 dpi, with title, subtitle and source line). Images are
drawn with matplotlib 3.11+ and the bundled *ANVAYA Chart* font (Inter + Noto Serif Bengali), so Bengali comes out correctly.
Map images draw your places, lines, areas, layers, the narrative path, names, coordinates, a scale bar, a north arrow and
the attribution of every layer, without an online base map, so they can be printed.

### Export

| Format | Contents | For |
|---|---|---|
| JSON | Everything active: documents, passages, entities, identifiers, mentions, relationships, evidence | Backup, other tools |
| TEI XML | One document with `<rs>` mentions and a `<standOff>` of entities and relationships; well-formedness checked (not validated against TEI P5) | Editions |
| GEXF, CSV | Network of entities mentioned together or of recorded relationships | Gephi, Cytoscape |
| GeoJSON | Located places with category, source and authority links | QGIS |
| GeoPackage, Shapefile, KML, GPX, CSV (WKT), GML 3.2, TopoJSON | Places with every approved shape (role, certainty, period) or the main location; any layer | QGIS, ArcGIS, Google Earth, GPS devices, web maps |
| Linked Places (JSON-LD) | Places with names and languages, certainty, authority links and citing documents | World Historical Gazetteer, Pelagios |

Each export shows checks before you download: counts, mentions whose offsets no longer match, mentions TEI cannot encode
(listed), places without a location or an authority link.

## Installing and running (Windows)

ANVAYA needs Python 3.11 or later.

```powershell
cd C:\path\to\TextEncode
python -m venv .venv-1
.venv-1\Scripts\python.exe -m pip install -r requirements.txt
.venv-1\Scripts\python.exe -m streamlit run app.py
```

The app opens in your browser at `http://localhost:8501`. Use the virtual environment's Python as shown (a plain `python`
may be a different installation without Streamlit). Updates are delivered as PowerShell installer files that check the
repository, back up the database, apply the change on a new branch, install missing packages and run the tests.

### Requirements

Streamlit 1.50+ (tested with 1.67), pandas, lxml, networkx, markdown-it-py, python-docx, pypdfium2, regex, streamlit-agraph,
requests, matplotlib 3.11+ (images; Bengali shaping), pyshp (Shapefiles), tifffile, imagecodecs and pyproj (rasters and
coordinate systems). Development: pytest.

## Files

| Where | What |
|---|---|
| `textencode.db` | The SQLite database (schema version 9) |
| `anvaya_settings.json` | Language, theme, reading settings, WHG token (plain text) |
| `anvaya_wikidata_cache.json`, `anvaya_spatial_kinds.json` | Look-up cache; your choice of point, line or area per place |
| `anvaya_methods/` | Methods of analysis you add yourself (JSON) |
| `anvaya_media/` | Images attached to notes; raster files and their resampled grids (`rasters/`) |
| `textencode.backup-*.db` | Backups made before upgrades and permanent deletions |

All of these sit beside the database and are ignored by git.

### Code

| Folder | Contents |
|---|---|
| `app.py` | Navigation and the pages not split out |
| `ui/` | Pages and components (`reader_*`, `review_queue`, `entity_catalogue`, `spatial_view`, `deepmap_view`, `layers_view`, `gazetteer_view`, `network_view`, `export_page`, `charts`, `theme`, `tokens`, …) |
| `modules/` | Text, recognition and research logic (`parser`, `processor`, `bengali_nlp/`, `network`, `spatial`, `deepmap`, `layers`, `geo_import`, `gazetteers`, `figures`, `exporter`, `export_checks`, …) |
| `database/` | Schema, migrations, entity operations, taxonomy packs, repair |
| `methods/` | The fifteen built-in methods of analysis (JSON) |
| `locales/` | `en.json`, `bn.json` (keyed text), `phrases.bn.json` (phrasebook), `terminology.json` (glossary) |
| `static/` | Fonts (SIL OFL) and brand files |
| `tools/` | `make_chart_font.py` |
| `tests/` | The test suite |
| `docs/` | User guide, privacy and network note, regression report; `docs/archive/` holds the earlier TextEncode documents |

## Tests

```powershell
.venv-1\Scripts\python.exe -m pytest -q
```

The suite (about 650 tests) covers parsing, Bengali processing, recognition, the database and its migrations, every page in
English and Bengali (Streamlit AppTest), exports, images, the map and layers, file import, and the online sources with
recorded responses (no test uses the network). See [docs/REGRESSION_REPORT.md](docs/REGRESSION_REPORT.md).

## Licences and credits

- Code: see `LICENSE`.
- Fonts: Tiro Bangla, Noto Serif Bengali, Source Serif 4, Inter, IBM Plex Mono and the merged ANVAYA Chart, all under the
  SIL Open Font License 1.1 (`static/fonts/OFL.txt`).
- Data you fetch keeps its own licence, recorded with each layer and record: OpenStreetMap (ODbL 1.0, “© OpenStreetMap
  contributors”), Natural Earth (public domain), geoBoundaries (per country, mostly CC BY 4.0 or ODbL), World Historical
  Gazetteer (per source; shown with each record), Wikidata (CC0), GeoNames (CC BY 4.0).
- Map images published in India: international boundary datasets may differ from the official Survey of India boundary;
  import the Survey of India boundary as a layer for such maps.
- Code co-written with Claude (Anthropic) and DeepSeek, under the direction of Masud Shaon.

## Documentation

- [User guide](docs/USER_GUIDE.md) — how to do things, page by page.
- [Privacy and network](docs/PRIVACY_AND_NETWORK.md) — every request ANVAYA can make, and when.
- [Regression report](docs/REGRESSION_REPORT.md) — what was checked for 1.2.0, and what could not be.
- [Changelog](CHANGELOG.md).
