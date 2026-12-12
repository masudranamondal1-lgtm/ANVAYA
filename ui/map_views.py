"""Base maps and ways of looking at the map: plain, detailed, no labels, satellite, hybrid, topographic or none;
seen flat (2D), at an angle with places raised by their mentions (2.5D), over 3D terrain, or on a globe.

Online backgrounds load only when chosen: the map area on screen is requested from that service as tiles.
Satellite and hybrid: Esri World Imagery (and Esri's boundaries and places labels). Topographic: OpenTopoMap.
Terrain heights: the free AWS Terrain Tiles (Terrarium). Street-level views open in the researcher's browser.
"""
from __future__ import annotations

import math

import pydeck as pdk

ESRI_IMAGERY = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
ESRI_LABELS = "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}"
OPENTOPO = "https://tile.opentopomap.org/{z}/{x}/{y}.png"
CARTO_LIGHT_TILES = "https://basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png"
TERRARIUM = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
TERRARIUM_DECODER = {"rScaler": 256, "gScaler": 1, "bScaler": 1 / 256, "offset": -32768}

BASES = ("plain", "detailed", "quiet", "satellite", "hybrid", "topo", "none")
VIEWS = ("2d", "oblique", "terrain", "globe")
ATTRIBUTION = {
    "satellite": "Imagery © Esri, Maxar, Earthstar Geographics and the GIS User Community",
    "hybrid": "Imagery © Esri, Maxar, Earthstar Geographics; labels © Esri",
    "topo": "Map data © OpenStreetMap contributors, SRTM · Map style © OpenTopoMap (CC BY-SA)",
    "terrain": "Terrain: AWS Terrain Tiles (Mapzen Terrarium; SRTM, GMTED, ETOPO1 and others)",
    "plain": "© OpenStreetMap contributors © CARTO", "detailed": "© OpenStreetMap contributors © CARTO",
    "quiet": "© OpenStreetMap contributors © CARTO",
}


def _raster_style(tiles: list[str], attribution: str, max_zoom: int = 19) -> dict:
    sources, layers = {}, []
    for i, url in enumerate(tiles):
        sources[f"s{i}"] = {"type": "raster", "tiles": [url], "tileSize": 256, "attribution": attribution, "maxzoom": max_zoom}
        layers.append({"id": f"l{i}", "type": "raster", "source": f"s{i}"})
    return {"version": 8, "sources": sources, "layers": layers}


def map_style(base: str, dark: bool):
    """A Carto style URL, a raster style object (satellite, hybrid, topographic) or None."""
    if base == "plain":
        return pdk.map_styles.CARTO_DARK if dark else pdk.map_styles.CARTO_LIGHT
    if base == "detailed":
        return pdk.map_styles.CARTO_ROAD
    if base == "quiet":
        return pdk.map_styles.CARTO_DARK_NO_LABELS if dark else pdk.map_styles.CARTO_LIGHT_NO_LABELS
    if base == "satellite":
        return _raster_style([ESRI_IMAGERY], ATTRIBUTION["satellite"])
    if base == "hybrid":
        return _raster_style([ESRI_IMAGERY, ESRI_LABELS], ATTRIBUTION["hybrid"])
    if base == "topo":
        return _raster_style([OPENTOPO], ATTRIBUTION["topo"], max_zoom=17)
    return None


def texture(base: str) -> str:
    """The tile template draped over 3D terrain."""
    return {"satellite": ESRI_IMAGERY, "hybrid": ESRI_IMAGERY, "topo": OPENTOPO}.get(base, CARTO_LIGHT_TILES)


def deck(layers: list, view_state: pdk.ViewState, *, base: str, view: str, dark: bool, exaggeration: float = 1.0,
         tooltip: dict | None = None) -> pdk.Deck:
    """The deck for a view: the base map as the map style (2D, 2.5D), under 3D terrain, or a globe."""
    extra = []
    if view == "terrain":
        extra.append(pdk.Layer("TerrainLayer", id="terrain", elevation_decoder={k: v * exaggeration for k, v in TERRARIUM_DECODER.items()},
                               elevation_data=f"'{TERRARIUM}'", texture=f"'{texture(base)}'", wireframe=False, max_zoom=14))
    if view == "globe":
        extra += [pdk.Layer("SolidPolygonLayer", id="globe_ocean", data=[{"p": [[-180, 90], [0, 90], [180, 90], [180, -90], [0, -90], [-180, -90]]}],
                            get_polygon="p", get_fill_color=[214, 226, 234, 255] if not dark else [30, 40, 52, 255],
                            parameters={"depthWriteEnabled": False}),
                  graticule(dark)]
    if view in ("oblique", "terrain"):
        view_state.pitch = 50 if view == "oblique" else 55
        view_state.bearing = -15
    kwargs = {}
    if view == "globe":
        kwargs["views"] = [pdk.View(type="_GlobeView", controller=True)]
        view_state.zoom = 1.2             # the whole globe, centred on the places
    if tooltip:
        kwargs["tooltip"] = tooltip
    d = pdk.Deck(layers=extra + layers, initial_view_state=view_state, map_provider="carto", map_style=None, **kwargs)
    if view in ("2d", "oblique"):
        style = map_style(base, dark)
        # Streamlit hands the base map a style URL, or the first item of a list: a raster style object goes in a list
        # (set after construction, because pydeck itself accepts a style object only with the Mapbox provider)
        d.map_style = [style] if isinstance(style, dict) else style
    return d


def graticule(dark: bool = False, step: int = 15) -> pdk.Layer:
    """Meridians and parallels, so the globe has a frame even without land outlines."""
    segs = []
    for lon in range(-180, 181, step):
        for lat in range(-80, 80, 5):
            segs.append({"s": [lon, lat], "t": [lon, lat + 5]})
    for lat in range(-75, 76, step):
        for lon in range(-180, 180, 5):
            segs.append({"s": [lon, lat], "t": [lon + 5, lat]})
    return pdk.Layer("LineLayer", id="graticule", data=segs, get_source_position="s", get_target_position="t",
                     get_color=[140, 160, 178, 200] if not dark else [120, 130, 140, 160], width_min_pixels=1)


def columns(points: list[dict], top: int) -> pdk.Layer:
    """Places raised by their mentions, for the 2.5D view."""
    data = [{**p, "elevation": 500 + 12000 * math.sqrt((p.get("mentions") or 0) / max(top, 1))} for p in points]
    return pdk.Layer("ColumnLayer", id="columns", data=data, get_position=["lon", "lat"], get_elevation="elevation",
                     elevation_scale=1, radius=700, disk_resolution=12, get_fill_color="color", pickable=True, auto_highlight=True,
                     extruded=True)


def bitmap(layer_id: int, url: str, bounds, opacity: float) -> pdk.Layer:
    w, s, e, n = bounds
    return pdk.Layer("BitmapLayer", id=f"raster_{layer_id}", image=f"'{url}'", bounds=[w, s, e, n], opacity=float(opacity),
                     pickable=False)


def street_links(lat: float, lon: float) -> dict[str, str]:
    """Street-level imagery in the researcher's browser; nothing is loaded inside ANVAYA."""
    return {"Google Street View": f"https://www.google.com/maps/@?api=1&map_action=pano&viewpoint={lat:.6f},{lon:.6f}",
            "Mapillary": f"https://www.mapillary.com/app/?lat={lat:.6f}&lng={lon:.6f}&z=17",
            "OpenStreetMap": f"https://www.openstreetmap.org/?mlat={lat:.6f}&mlon={lon:.6f}#map=16/{lat:.6f}/{lon:.6f}"}
