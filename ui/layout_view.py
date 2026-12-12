"""Spatial Analysis → Print layout: the map as a page — title, subtitle, credits, paper size and orientation, legend,
scale bar, north arrow, graticule, a locator inset — previewed here and saved as PDF, SVG, PNG or JPEG.
Drawn on this computer without the online base map, so it can be printed and published."""
from __future__ import annotations

import streamlit as st

from ui import deepmap_view
from utils import i18n

tr = i18n.tr

PAPERS = {"A4": (11.69, 8.27), "A3": (16.54, 11.69), "Letter": (11.0, 8.5), "Slide 16:9": (13.33, 7.5)}
ORIENTATION_LABELS = {"landscape": "Landscape", "portrait": "Portrait"}
FORMAT_LABELS = {"pdf": "PDF (vector, for print)", "svg": "SVG (vector, for editing)", "png": "PNG", "jpeg": "JPEG"}
MIME = {"pdf": "application/pdf", "svg": "image/svg+xml", "png": "image/png", "jpeg": "image/jpeg"}


def render(built: dict | None) -> None:
    if not built or not (built.get("rows") or built.get("user")):
        st.info(i18n.t("spatial.nothing_drawn"))
        return
    st.caption(tr("The page uses what the Map tab shows: the same places, document, passages, path and layers. "
                  "Change them there, then come back here."))
    c1, c2 = st.columns(2)
    title = c1.text_input(tr("Title"), value=i18n.t("spatial.image.title") + (f" — {built['doc_id']}" if built.get("doc_id") else ""),
                          key="lo_title")
    subtitle = c2.text_input(tr("Subtitle"), value=i18n.t("spatial.image.sub", count=i18n.num(len(built["rows"]))), key="lo_sub")
    credits = st.text_input(tr("Credits line"), key="lo_credits", placeholder=tr("e.g. Map: your name, 2026"),
                            help=tr("Printed at the bottom with the date and the attribution of every layer."))
    p1, p2, p3, p4 = st.columns(4)
    paper = p1.selectbox(tr("Paper"), list(PAPERS), key="lo_paper")
    orient = p2.radio(tr("Orientation"), list(ORIENTATION_LABELS), key="lo_orient", horizontal=True,
                      format_func=lambda k: tr(ORIENTATION_LABELS[k]))
    fmt = p3.selectbox(tr("Format"), list(FORMAT_LABELS), key="lo_fmt", format_func=lambda k: tr(FORMAT_LABELS[k]))
    dpi = p4.select_slider(tr("Resolution (dpi)"), [150, 200, 300], value=200, key="lo_dpi", disabled=fmt in ("pdf", "svg"))
    t1, t2, t3, t4, t5 = st.columns(5)
    legend = t1.toggle(tr("Legend"), True, key="lo_legend")
    scale = t2.toggle(tr("Scale bar"), True, key="lo_scale")
    north = t3.toggle(tr("North arrow"), True, key="lo_north")
    grid = t4.toggle(tr("Degree ticks"), True, key="lo_grid")
    context = [f for _, fc in built.get("user", []) for f in fc["features"]]
    inset = t5.toggle(tr("Locator inset"), bool(context), key="lo_inset", disabled=not context,
                      help=tr("A small map of the wider area from your layers (for example Natural Earth countries), with this map's extent."))
    w, h = PAPERS[paper]
    page = (w, h) if orient == "landscape" else (h, w)
    opts = dict(title=title, subtitle=subtitle, credits=credits, page=page, legend=legend, scale_bar=scale, north_arrow=north,
                graticule=grid, inset=[{"geometry": f["geometry"]} for f in context] if inset else None)
    if st.button(tr("Preview"), key="lo_preview", icon=":material/visibility:"):
        try:
            st.session_state["lo_preview_png"] = deepmap_view.map_image(built, built["show"], built["extras"], "", "png", dpi=70, **opts)
        except ValueError as exc:
            st.warning(str(exc))
    if st.session_state.get("lo_preview_png"):
        st.image(st.session_state["lo_preview_png"], caption=tr("Preview (low resolution)"))
    st.download_button(tr("Save the page"), data=lambda: deepmap_view.map_image(built, built["show"], built["extras"], "", fmt, dpi=dpi, **opts),
                       file_name=f"anvaya_map_{paper.split()[0].lower()}_{orient}.{'jpg' if fmt == 'jpeg' else fmt}", mime=MIME[fmt],
                       key="lo_save", type="primary", icon=":material/print:", on_click="ignore")
    st.caption(i18n.t("dm.boundary.caution"))
