# ANVAYA user guide

This guide follows the order of a typical piece of research. The interface can be switched between English and Bengali in
**Settings → Language**; page names below are the English ones.

## The desktop version

- **Library and import** holds your projects, corpora and texts. Drop files on it, look at the preview, then save.
- **Reader:** select words. The panel beside the text has four parts: Entity, Analyse, Correct, Comment. Click a mark to
  change or remove it. **Changes** lists every correction and undoes any of them.
- **Names to review:** choose Mark, Refuse or Never for as many words as you like, then Apply once.
- **Workbench** and **Claims** work as described below. In Suggestions, press R for right and W for wrong.
- Pages that are not rebuilt yet (entities, statistics, networks, maps, taxonomy, word lists, export, trash) open in the
  same window as they were. The first one takes a few seconds.
- **Settings** opens your data folder, makes a backup, and brings in the database of an earlier version. Pictures and map
  images are not in the database: copy the folder `anvaya_media` yourself.

The rest of this guide describes the Streamlit version; the steps are the same.

## 1. Set up a project

1. **Projects** → create a project, then a corpus inside it. The sidebar shows which project and corpus you are working in.
2. **Documents** → upload Markdown (`.md`) or plain-text (`.txt`) files. Headings become sections and paragraphs become
   passages. Add author, language and publication details.
3. **Taxonomy** → choose the categories and relationship types you need. A ready-made set of further categories (people
   and society, the living world, places and landscape, culture and things) and relationship types can be added in one
   step; you can rename, recolour and add your own.
4. **Lexicon** → add word lists that recognition should use: type them, import a `.txt`, `.csv` or `.tsv` file, or fetch
   one from Wikidata.

## 2. Review what recognition found

**Candidate Review** → run recognition for a document. Rule-based methods and your word lists propose candidates; nothing
is annotated yet.

- **Table** (default): every proposed word once, with its count, suggested category and examples. Tick, edit the name or
  category, mark *Reject*, then press **Apply** once. Large changes ask for confirmation.
- **Word by word**: one word at a time with its passages; the next word opens after each decision.
- **Wikidata**: look up the words; a match shows its label, description and type. Linking is your decision; accepted
  places take their coordinates from the match.

Rejected words are not proposed again. Words already linked are not proposed again.

## 3. Read and annotate

**Reader** → read a document with each category highlighted. Hover over a highlight for its entity; click a place to see
it on the map. Paging controls are at the top and bottom of the text. Select words to annotate them as a new or existing
entity. Distraction-free mode hides everything but the text.

**Manual Annotation** → add an annotation by choosing the passage and the exact words, when selection is awkward.

## 4. Shape the entities

**Entity Catalogue** → every entity with its category, mentions and links.

- Open an entity for its details: names and spelling variants, transliteration, description, notes, identifiers, location
  and every occurrence, which you can confirm or remove one by one.
- **Merge** variants that are the same entity (for example a full name and a short form). Mentions and relationships move
  to the entity you keep.
- *Where it appears* charts the entity through each document.

**Relationships** → record that one entity relates to another (for example *lives in*, *flows past*, *is kin to*), with the
passage that shows it, an assessment, a confidence and, if you wish, outside evidence (book, page, archive, URL).
**Suggestions** lists entities mentioned together in the same passage that have no relationship yet; a suggestion is only a
pointer — you choose the type, and the shared passage is attached as evidence.

## 5. Analyse

**Text Analysis** → an overview, word frequencies and n-grams (with Bengali function words and verb forms hidden if you
choose), a concordance (keyword in context) and where entities and categories occur through the text.

**Network Analysis** → entities as a network, either *mentioned together* (in the same passage) or *recorded
relationships*. Filter by category, focus on one entity, set how often a pair must occur and how many entities to show; a table lists
the links.

**Spatial Analysis** has four tabs.

- **Map** — the deep map. Use the controls beside the map to show places, the narrative path (reading order), arcs between
  places named together, a heat surface, names and uncertainty rings; choose layers; move the **story slider** to see
  only part of the text. Click a place for its passages, notes and links; open any passage in the Reader.
- **Places and shapes** — decide whether each place is drawn as a point, a line (a river, a road) or an area (a village, a
  forest); this stays as you set it. Tick places and press **Find locations** to look them up on Wikidata and OpenStreetMap,
  in the countries you choose. Below, **Edit a place's locations**: mark the main shape, set roles, certainty and periods,
  convert or edit a shape, or add one by hand (a point, an approximate area round a point, or pasted GeoJSON/WKT).
- **Review locations** — everything found waits here. Compare namesakes on the small map (numbered, with the middle of the
  text's other places as a ring) and in the table, then approve one as the main location, others as additional shapes with a
  role (a town as a settlement, its district as an administrative area), reject the rest, or separate a namesake into a new
  place and move the mentions that mean it.
- **Layers** — import GeoJSON, CSV, KML/KMZ, GPX, a zipped Shapefile or a GeoPackage. Say whether the layer is present-day
  or historical (with its period) and give its source and licence. **Suggest links** proposes features whose names match
  your places; apply the ones you agree with. Colour a layer by a value or by height, make a surface (TIN) from a point
  layer, offer linked features as candidate locations, and download a layer in any of the GIS formats. Add notes, oral testimony, archival references, field visits and images to
  places from the map.
- **Gazetteers** — match places with World Historical Gazetteer (needs your token in Settings): choose countries and,
  if you like, a period; review each place's candidates, where *No match* is the default. Add the identifiers Wikidata
  lists (GeoNames, OpenStreetMap, Who's On First, Getty TGN). Fetch context layers from OpenStreetMap, geoBoundaries or
  Natural Earth for the area round your places.

- **Rasters** (Layers → Add a raster or a scanned map) — a GeoTIFF (elevation, land cover, satellite or multispectral
  bands), an image with its world file in a zip, or a scanned map placed by its edges. Show it as values with a colour ramp
  (and hill-shading), as named classes, as a three-band colour composite, or as an index of two bands such as the NDVI.
- **Views and backgrounds** — under the map: Plain, Detailed, No labels, Satellite, Hybrid, Topographic or None; 2D, 2.5D
  (places raised by mentions), 3D terrain (with height exaggeration) or Globe. A place's panel has **Street-level view**.
- **Print layout** — title, subtitle, credits, paper size and orientation, legend, scale bar, north arrow, degree ticks and a
  locator inset; preview, then save as PDF, SVG, PNG or JPEG.
- **Spatial SQL** — read-only queries with geometry functions (distance, area, length, point in area), with examples; results
  as a table, on a map and as CSV.

Every chart, the map and the network have **PNG** and **JPEG** buttons for a print-ready image.

### Search all texts

**Corpus Search** finds a word at the beginning of a word (ইছামতী also finds ইছামতীর), as a whole word, or anywhere. **Open** takes
you to the passage in the Reader.

### Mark and count at every level

1. In the Reader, select words and choose **Annotate → Analyse**; or open **Analysis Workbench → Mark** and choose a level.
2. **Suggestions** runs a method's rules. Press **Right** or **Wrong** for each. The rules read verb endings and joining words and
   make mistakes; *How often the rules were right* shows how many, from what you have checked.
3. **Patterns** counts marks and compares texts, authors, corpora or sections by rate. Give a pattern a name to use it as evidence.
4. **Sample** draws a random set of sentences or paragraphs from a corpus too large to mark whole, and gives a range for the result.
5. **Compare versions** sets two editions side by side word by word, or a text and its translation passage by passage.
6. **Methods** shows each method. Download one, change it, and add it as your own.

### Claims and arguments

Write a claim, say whose it is and what would count against it, and add passages or patterns for and against. Join claims with
*supports*, *objects to*, *depends on* or *replies to*. **Argument map** shows everything under a thesis; **Check project** tests every
quotation and count again.

## 6. Export

**Export** → choose what to export and see the checks first.

- **JSON** for a complete backup or for other tools.
- **TEI XML** for an edition: mentions become `<rs>` elements; the list shows any mention TEI could not encode.
- **GEXF / CSV** for Gephi or Cytoscape.
- **GeoJSON** for QGIS; **GeoPackage, Shapefile, KML, GPX, CSV with WKT, GML and TopoJSON** with every approved shape or the
  main location only; **Linked Places** for World Historical Gazetteer and Pelagios.

## Looking after your data

- **Trash and Recovery** → anything deleted can be restored. Permanent deletion asks for confirmation and makes a backup
  first.
- Copy `textencode.db` (and `anvaya_media/` if you use images in notes) to keep a backup of your work.
- See [PRIVACY_AND_NETWORK.md](PRIVACY_AND_NETWORK.md) for what is ever sent online.

## Settings

Language (English or Bengali), whether the other language's term is shown the first time it appears, theme (Warm Ivory
or Ink-blue Black), Reader font size, line spacing and width, and your World Historical Gazetteer token. Settings are saved in `anvaya_settings.json`.
