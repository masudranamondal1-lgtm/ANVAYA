# Privacy and network use

ANVAYA works without the internet. Your documents, passages, annotations, relationships, notes and images stay on your
computer, in `textencode.db` and the files beside it, and are never sent anywhere.

Every network request below starts only when you press the button that names it — with one exception, the base map, which
is described first. All requests identify themselves as `ANVAYA/1.0` and send no account or tracking information.
Streamlit's usage statistics are switched off (`gatherUsageStats = false`), and all fonts are stored inside the app.

The Windows program talks to its own service on this computer (127.0.0.1), which refuses any other program without the key
made at each start. Links to websites open in your browser. If your Windows has no WebView2 (Windows 11 has it), the
installer downloads it from Microsoft.

## The one automatic request: map tiles

| When | To | What is sent |
|---|---|---|
| The Map tab is open with a background chosen | CARTO (Plain, Detailed, No labels), Esri World Imagery (Satellite, Hybrid, and the 3D terrain texture), OpenTopoMap (Topographic), AWS Terrain Tiles (3D terrain), via the browser | Requests for the map images of the area on screen, which reveal that area and your IP address |

Choose **Base map → None** in the 2D or 2.5D view to load nothing; the globe loads nothing. Without internet the background
stays blank; your places, layers, rasters and notes are drawn locally either way. Map images and printed pages never use an
online background.

**Street-level view** buttons open Google Street View, Mapillary or OpenStreetMap in your browser at the place's point: only
then is that point's latitude and longitude sent, to the service you chose.

## Requests you start

| Button (page) | Service and host | What is sent | What is saved |
|---|---|---|---|
| Look up on Wikidata (Candidate Review) | Wikidata Query Service, `query.wikidata.org` | The candidate words and a few spelling variants of each | Matches in `anvaya_wikidata_cache.json`; a link only when you accept one |
| Find locations (Spatial Analysis → Places and shapes) | Wikidata API, `www.wikidata.org` | The place's Wikidata ID, or its name (Bengali, then English) | Candidates only, until you approve one in Review locations |
| Find locations (Places and shapes) | Nominatim, `nominatim.openstreetmap.org` | The place name and the countries you chose (or none, for worldwide), or its OSM relation ID; up to eight matches | Candidates only; one request a second |
| Look up word lists (Lexicon) | Wikidata Query Service and API | A category query or one name | Words you choose to import |
| Match with WHG (Gazetteers) | World Historical Gazetteer, `whgazetteer.org` | Place names (at most 50 a request), the countries you chose, an optional period and, if set, each place's coordinates with a radius; your WHG token in the address | Nothing until you choose a match; then the WHG ID, and coordinates only if the place had none |
| Fetch from OpenStreetMap (Gazetteers → context layers) | Overpass API, `overpass-api.de` | A rectangle round your places (at most 1.5 square degrees) and the kinds of feature | A new layer with ODbL attribution |
| Fetch from geoBoundaries | `www.geoboundaries.org`, then GitHub | A country code and level | A new layer, clipped to your area, with its licence |
| Fetch from Natural Earth | `raw.githubusercontent.com` | The name of the layer file | A new layer, clipped to your area |

No request sends a passage, an annotation, a note or a document title. Rasters, scanned maps and Spatial SQL work entirely
on this computer.

## What is stored as plain text

- `anvaya_settings.json` holds the WHG token. Anyone who can read your files can read it. You can clear it in Settings,
  and you can revoke it on whgazetteer.org at any time.
- Backups (`textencode.backup-*.db`) contain everything in the database. Keep them where you keep the database.

## Sharing exports

Exports contain exactly what the export page lists. JSON and TEI include the passages of the documents you export; GeoJSON
and Linked Places include place names, coordinates, authority links and the titles of citing documents. Check the source
licence and attribution of any layer before publishing it; ANVAYA records them with each layer and prints them on map
images.
