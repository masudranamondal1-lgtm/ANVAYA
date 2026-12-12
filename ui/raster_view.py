"""Spatial Analysis → Layers: add a raster (GeoTIFF, a georeferenced image in a zip, or a scanned map placed by its
corners) and style it: continuous with a colour ramp and hill-shading, thematic classes with names, a red-green-blue
composite of any three bands (multispectral and hyperspectral), or a normalised-difference index of two bands."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from database import db
from modules import layers as layer_store, rasters
from utils import i18n

tr = i18n.tr

MODE_LABELS = {"continuous": "Continuous values (colour ramp)", "thematic": "Classes (thematic, discrete)",
               "rgb": "Colour composite of three bands", "index": "Index of two bands: (A − B) / (A + B)"}
KIND_LABELS = {"geotiff": "GeoTIFF", "worldfile": "Image with world file", "scanned": "Scanned map placed by its corners"}


def import_form() -> None:
    st.markdown(f"**{tr('Add a raster or a scanned map')}**")
    st.caption(tr("A GeoTIFF (elevation, land cover, satellite or multispectral bands), a zip with an image and its world file, "
                  "or a scanned map (PNG, JPEG, TIFF) placed by the longitude and latitude of its edges. Read on this computer; "
                  "the original file is kept beside the database."))
    missing = rasters.available()
    if missing:
        st.info(tr("For GeoTIFFs and coordinate systems install:  python -m pip install tifffile imagecodecs pyproj") +
                "  \n" + tr("Missing: {names}", names=", ".join(missing)))
    up = st.file_uploader(tr("Raster file"), type=["tif", "tiff", "zip", "png", "jpg", "jpeg"], key="rs_upload")
    if not up:
        return
    corners = None
    needs_corners = up.name.lower().endswith((".png", ".jpg", ".jpeg"))
    if up.name.lower().endswith((".tif", ".tiff")):
        needs_corners = st.checkbox(tr("This TIFF has no georeference: place it by its corners"), key="rs_tif_corners")
    with st.form("rs_form"):
        c1, c2 = st.columns(2)
        name = c1.text_input(tr("Layer name"), value=up.name.rsplit(".", 1)[0])
        time = c2.radio(i18n.t("ly.time"), ["present", "historical"], horizontal=True, format_func=lambda k: i18n.t("ly.time." + k))
        if needs_corners:
            st.caption(tr("Edges of the map in degrees (north up). Read them from the map's own graticule or a known place in each corner."))
            e1, e2, e3, e4 = st.columns(4)
            west = e1.number_input(tr("West (longitude)"), -180.0, 180.0, 88.5, format="%.5f")
            south = e2.number_input(tr("South (latitude)"), -90.0, 90.0, 22.5, format="%.5f")
            east = e3.number_input(tr("East (longitude)"), -180.0, 180.0, 89.0, format="%.5f")
            north = e4.number_input(tr("North (latitude)"), -90.0, 90.0, 23.0, format="%.5f")
            corners = (west, south, east, north)
        p1, p2 = st.columns(2)
        start = p1.text_input(i18n.t("ly.period_start"), placeholder="1850")
        end = p2.text_input(i18n.t("ly.period_end"), placeholder="1900")
        l1, l2 = st.columns(2)
        licence = l1.text_input(i18n.t("ly.licence"), placeholder="CC BY 4.0, public domain …")
        attribution = l2.text_input(i18n.t("ly.attribution"), placeholder="Survey of India, sheet 79 B/5 (1915)")
        source = st.text_input(i18n.t("ly.source"))
        if st.form_submit_button(tr("Add raster"), type="primary"):
            if time == "historical" and not (start or end):
                st.error(i18n.t("ly.period_needed"))
                return
            try:
                src, kind = rasters.read_any(up.getvalue(), up.name, corners)
                with st.spinner(tr("Placing the raster…")):
                    with db.get_connection() as conn:
                        lid = rasters.import_raster(conn, src, name=name, file_name=up.name, original=up.getvalue(), licence=licence,
                                                    attribution=attribution, period_start=start if time == "historical" else "",
                                                    period_end=end if time == "historical" else "",
                                                    source_detail=up.name + (f" · {source}" if source else ""), kind=kind)
                st.session_state["spatial_flash"] = tr("Added the raster {name} ({kind}).", name=name, kind=tr(KIND_LABELS[kind]))
                st.rerun()
            except (rasters.RasterProblem, ValueError) as exc:
                st.error(str(exc))


def style_panel(l: dict) -> None:
    """Controls for one raster layer."""
    lid, style = l["layer_id"], l["style"]
    meta = style.get("raster") or {}
    st.caption(" · ".join(str(x) for x in (tr(KIND_LABELS.get(meta.get("kind"), "GeoTIFF")), meta.get("crs"),
                                           f"{meta.get('width')}×{meta.get('height')} px", tr("{count} bands", count=meta.get("bands", 1)),
                                           meta.get("dtype")) if x))
    nb = int(meta.get("bands", 1))
    names = meta.get("names") or [f"Band {i + 1}" for i in range(nb)]
    band_label = lambda i: f"{i} · {names[i - 1]}" if 0 < i <= len(names) else str(i)
    modes = [m for m in rasters.MODES if nb >= {"rgb": 3, "index": 2}.get(m, 1)]
    mode = st.selectbox(tr("Show as"), modes, index=modes.index(style.get("mode")) if style.get("mode") in modes else 0,
                        key=f"rs_mode_{lid}", format_func=lambda k: tr(MODE_LABELS[k]))
    changes: dict = {}
    bands = list(style.get("bands") or [1])
    if mode == "rgb":
        c1, c2, c3, c4 = st.columns(4)
        want = [bands[i] if i < len(bands) else i + 1 for i in range(3)]
        new = [c.selectbox(lbl, range(1, nb + 1), index=min(want[i], nb) - 1, key=f"rs_b{i}_{lid}", format_func=band_label)
               for i, (c, lbl) in enumerate(zip((c1, c2, c3), (tr("Red"), tr("Green"), tr("Blue"))))]
        stretch = c4.toggle(tr("Stretch contrast"), value=bool(style.get("stretch", True)), key=f"rs_st_{lid}")
        changes.update(bands=new, stretch=stretch)
    elif mode == "index":
        c1, c2, c3 = st.columns(3)
        a = c1.selectbox(tr("Band A (e.g. near-infrared)"), range(1, nb + 1), index=min(bands[0] if bands else 4, nb) - 1,
                         key=f"rs_a_{lid}", format_func=band_label)
        b = c2.selectbox(tr("Band B (e.g. red)"), range(1, nb + 1), index=min(bands[1] if len(bands) > 1 else 3, nb) - 1,
                         key=f"rs_ib_{lid}", format_func=band_label)
        cmap = c3.selectbox(tr("Colours"), rasters.COLORMAPS, index=rasters.COLORMAPS.index(style.get("colormap") or "RdYlGn")
                            if (style.get("colormap") or "RdYlGn") in rasters.COLORMAPS else 0, key=f"rs_ic_{lid}")
        changes.update(bands=[a, b], colormap=cmap, range=[-1.0, 1.0])
        st.caption(tr("With near-infrared and red bands this is the NDVI: green for vegetation, red for bare ground or water."))
    else:
        c1, c2, c3 = st.columns(3)
        band = c1.selectbox(tr("Band"), range(1, nb + 1), index=min(bands[0], nb) - 1, key=f"rs_band_{lid}", format_func=band_label)
        changes.update(bands=[band])
        if mode == "continuous":
            cmap = c2.selectbox(tr("Colours"), rasters.COLORMAPS, index=rasters.COLORMAPS.index(style.get("colormap") or "terrain")
                                if (style.get("colormap") or "terrain") in rasters.COLORMAPS else 0, key=f"rs_cm_{lid}")
            shade = c3.toggle(tr("Hill-shading"), value=bool(style.get("hillshade")), key=f"rs_hs_{lid}",
                              help=tr("Shades the colours by slope, for elevation rasters."))
            changes.update(colormap=cmap, hillshade=shade, range=None)
    opacity = st.slider(i18n.t("ly.opacity"), 0.1, 1.0, float(style.get("opacity", 0.75)), 0.05, key=f"rs_op_{lid}")
    changes["opacity"] = opacity
    changes["mode"] = mode
    if any(style.get(k) != v for k, v in changes.items()):
        try:
            with db.get_connection() as conn:
                rasters.restyle(conn, lid, **changes)
            st.rerun()
        except rasters.RasterProblem as exc:
            st.error(str(exc))
    legend = style.get("legend") or {}
    if legend.get("mode") == "thematic" and legend.get("classes"):
        st.markdown(f"**{tr('Classes')}**")
        frame = pd.DataFrame([{"value": c["value"], "label": c["label"] if c["label"] != c["value"] else "", "colour": c["colour"]}
                              for c in legend["classes"]])
        edited = st.data_editor(frame, hide_index=True, key=f"rs_cls_{lid}", disabled=["value"], width="stretch",
                                column_config={"value": st.column_config.TextColumn(tr("Value"), width="small"),
                                               "label": st.column_config.TextColumn(tr("Name")),
                                               "colour": st.column_config.TextColumn(tr("Colour (#RRGGBB)"), width="small")})
        if st.button(tr("Save class names and colours"), key=f"rs_cls_save_{lid}"):
            classes = {}
            for r in edited.to_dict("records"):
                colour = str(r["colour"] or "").strip()
                classes[str(r["value"])] = {"label": (r["label"] or "").strip() or None,
                                            "colour": colour if len(colour) == 7 and colour.startswith("#") else None}
            with db.get_connection() as conn:
                rasters.restyle(conn, lid, classes=classes)
            st.rerun()
    elif legend.get("mode") in ("continuous", "index"):
        st.caption(tr("Colours from {low} (low) to {high} (high).", low=f"{legend.get('min', 0):.4g}", high=f"{legend.get('max', 1):.4g}"))
