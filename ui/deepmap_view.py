"""The deep map: places as the text names them, moves through and dwells in them, over the researcher's own layers
(historical and present-day), with notes, and linked both ways to the Reader."""
from __future__ import annotations

import html
import json
from pathlib import Path

import pydeck as pdk
import streamlit as st

from database import db
from modules import rasters, deepmap, figures, layers as layer_store
from ui import map_views, charts, nav, tokens
from utils import i18n

UNCERTAIN = {"Uncertain", "Approximate", "Historical", None, ""}
PASSAGES_PER_PAGE = 5


BASE_LABELS = {"plain": "Plain", "detailed": "Detailed", "quiet": "No labels", "satellite": "Satellite", "hybrid": "Hybrid",
               "topo": "Topographic", "none": "None"}
VIEW_LABELS = {"2d": "2D", "oblique": "2.5D", "terrain": "3D terrain", "globe": "Globe"}
_ROLE_LABELS = {"settlement": "Settlement", "administrative": "Administrative area", "water": "River or water body",
               "landscape": "Forest, wetland or landscape", "route": "Road or route", "site": "Site or building",
               "historical": "Historical extent", "other": "Other"}


def _rgb(hex_colour: str, alpha: int = 255) -> list[int]:
    h = (hex_colour or "#777777").lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)] + [alpha]


def _mix(a: str, b: str, t: float, alpha: int = 230) -> list[int]:
    ca, cb = _rgb(a), _rgb(b)
    return [round(ca[i] + (cb[i] - ca[i]) * t) for i in range(3)] + [alpha]


def _geom(r):
    if r.get("geometry_json"):
        try:
            return json.loads(r["geometry_json"])
        except (TypeError, ValueError):
            return None
    return None


def _anchor(r):
    """(lon, lat) used for paths, arcs and heat: the point, else the shape's centre."""
    if r.get("latitude") is not None:
        return r["longitude"], r["latitude"]
    g = _geom(r)
    if g:
        from modules import spatial
        c = spatial.centroid(g)
        if c:
            return c[1], c[0]
    return None


# ------------------------------------------------------------------ controls

def _controls(rows, scoped_docs):
    t = i18n.t
    f1, f2, f3, f4 = st.columns([1, 1, 1, 3], vertical_alignment="bottom")
    show = {"points": f1.toggle(t("spatial.kind.Point"), True, key="sp_points"),
            "lines": f2.toggle(t("spatial.kind.LineString"), True, key="sp_lines"),
            "areas": f3.toggle(t("spatial.kind.Polygon"), True, key="sp_areas")}
    cats = sorted({r["category_name"] for r in rows})
    chosen = f4.multiselect(t("reader.categories"), cats, default=cats, key="sp_cats", format_func=i18n.category,
                            placeholder=t("reader.categories.all"))
    docs = {d["doc_id"]: d for d in scoped_docs}
    r1, r2 = st.columns([2, 3], vertical_alignment="bottom")
    doc_id = r1.selectbox(t("dm.reading"), [None] + list(docs), key="dm_doc",
                          format_func=lambda k: t("dm.reading.all") if k is None else f"{k} · {docs[k]['title']}")
    seq_range = None
    if doc_id:
        with db.get_connection() as conn:
            lo, hi = deepmap.passage_span(conn, doc_id)
        if hi > lo:
            key = f"dm_range_{doc_id}"
            seq_range = r2.slider(t("dm.slider"), lo, hi, value=st.session_state.get(key, (lo, hi)), key=key, help=t("dm.slider.help"))
        else:
            seq_range = (lo, hi)
    with st.popover(t("dm.layers"), icon=":material/layers:"):
        extras = {"path": st.toggle(t("dm.path"), value=bool(doc_id), key="dm_path", disabled=not doc_id, help=t("dm.path.help")),
                  "arcs": st.toggle(t("dm.arcs"), value=False, key="dm_arcs", help=t("dm.arcs.help")),
                  "heat": st.toggle(t("dm.heat"), value=False, key="dm_heat", help=t("dm.heat.help")),
                  "uncertain": st.toggle(t("dm.uncertain"), value=True, key="dm_uncertain", help=t("dm.uncertain.help")),
                  "notes": st.toggle(t("dm.notes"), value=True, key="dm_notes"),
                  "all_shapes": st.toggle(i18n.tr("Every approved shape of a place"), value=True, key="dm_all_shapes",
                                          help=i18n.tr("Besides its main location, a place's additional shapes (a town's district, a forest beside it) in a lighter tone."))}
        with db.get_connection() as conn:
            user_layers = [l for l in layer_store.list_layers(conn) if l["kind"] in ("vector", "image")]
        default = [l["layer_id"] for l in user_layers if l["style"].get("visible", True)]
        names = {l["layer_id"]: l for l in user_layers}
        known = st.session_state.get("dm_known_layers")
        if known is not None and "dm_user_layers" in st.session_state:
            # a layer added (or switched on) in the Layers tab since the last run appears on the map
            fresh = [lid for lid in default if lid not in known]
            st.session_state["dm_user_layers"] = [k for k in st.session_state["dm_user_layers"] if k in names] + fresh
        st.session_state["dm_known_layers"] = default
        picked = st.multiselect(t("dm.my_layers"), list(names), default=[d for d in default if d in names], key="dm_user_layers",
                                format_func=lambda k: _layer_label(names[k]), placeholder=t("dm.my_layers.none")) if names else []
        if not names:
            st.caption(t("dm.my_layers.empty"))
    extras["columns"] = st.session_state.get("sp_view", "2d") == "oblique"
    shown = [r for r in rows if r["category_name"] in (chosen or cats)]
    return show, shown, cats, doc_id, seq_range, extras, [names[k] for k in picked]


def _layer_label(l) -> str:
    t = i18n.t
    period = " – ".join(x for x in (l.get("period_start"), l.get("period_end")) if x)
    return f"{l['name']}" + (f" ({period})" if period else f" ({t('dm.present')})")


# ------------------------------------------------------------------ deck layers

def build(rows, theme_name, show, extras, user_layers, doc_ids, doc_id, seq_range):
    """All deck.gl layers, bottom to top, and what the map image needs."""
    c = tokens.tokens(theme_name)
    place_ids = [r["entity_id"] for r in rows]
    with db.get_connection() as conn:
        if doc_id:
            counts = deepmap.place_mentions(conn, [doc_id], place_ids, seq_range)
            rows = [dict(r, mentions=counts.get(r["entity_id"], 0)) for r in rows]
            rows = [r for r in rows if r["mentions"]]
        user = [(l, layer_store.feature_collection(conn, l["layer_id"])) for l in user_layers if l["kind"] == "vector"]
        notes_id = None
        if extras["notes"]:
            nl = [l for l in layer_store.list_layers(conn) if l["kind"] == "notes"]
            notes_id = nl[0]["layer_id"] if nl else None
        notes = layer_store.feature_collection(conn, notes_id)["features"] if notes_id else []
        located = {r["entity_id"]: _anchor(r) for r in rows if _anchor(r)}
        steps = deepmap.narrative_path(conn, doc_id, located, seq_range) if (doc_id and extras["path"] and located) else []
        pairs = deepmap.copresence(conn, [doc_id] if doc_id else doc_ids, list(located), seq_range) if (extras["arcs"] and located) else []
    top = max([r["mentions"] for r in rows] + [1])
    out, points, lines, areas = [], [], [], []

    for l in user_layers:                          # rasters at the bottom, under everything else
        if l["kind"] == "image":
            meta = l["style"].get("raster") or {}
            with db.get_connection() as conn:
                url = rasters.display_url(conn, l)
            if url and meta.get("bounds_web"):
                out.append(map_views.bitmap(l["layer_id"], url, meta["bounds_web"], l["style"].get("opacity", 0.75)))
    for l, fc in user:
        if not fc["features"]:
            continue
        colour = l["style"].get("colour", "#5B5F8C")
        alpha = int(255 * float(l["style"].get("opacity", 0.55)))
        for f in fc["features"]:
            f["properties"]["_layer"] = l["name"]
        by = l["style"].get("colour_by")
        ranged = layer_store.colour_by(fc, by, alpha=max(40, alpha)) if by else None
        fill = "properties._fill" if ranged else _rgb(colour, max(20, alpha // 3))
        line = "properties._line" if ranged else _rgb(colour, alpha)
        out.append(pdk.Layer("GeoJsonLayer", id=f"lyr_{l['layer_id']}", data=fc, stroked=True, filled=True, pickable=True,
                             auto_highlight=True, get_fill_color=fill, get_line_color=line,
                             line_width_min_pixels=max(1, int(l["style"].get("width", 2))), point_radius_min_pixels=4,
                             get_point_radius=60))
    if extras["heat"]:
        heat = [{"position": list(located[r["entity_id"]]), "weight": r["mentions"]} for r in rows if r["entity_id"] in located]
        if heat:
            out.append(pdk.Layer("HeatmapLayer", id="heat", data=heat, get_position="position", get_weight="weight",
                                 radius_pixels=70, opacity=0.55,
                                 color_range=[_rgb(c["highlight"])[:3], _rgb(c["ochre"])[:3], _rgb(c["oxblood"])[:3]]))
    for r in rows:
        colour = tokens.category_colour(r["category_name"], theme_name)
        info = {"name": r["canonical_name"], "category": i18n.category(r["category_name"]), "entity_id": r["entity_id"],
                "detail": i18n.t("network.mentions", count=i18n.num(r["mentions"]))}
        geom = _geom(r)
        if geom and geom.get("type") in ("LineString", "MultiLineString") and show["lines"]:
            parts = [geom["coordinates"]] if geom["type"] == "LineString" else geom["coordinates"]
            lines += [{**info, "path": p, "color": _rgb(colour)} for p in parts]
        elif geom and geom.get("type") in ("Polygon", "MultiPolygon") and show["areas"]:
            parts = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
            areas += [{**info, "polygon": p, "fill": _rgb(colour, 70), "line": _rgb(colour)} for p in parts]
        elif geom and geom.get("type") == "MultiPoint" and show["points"]:
            points += [{**info, "lon": p[0], "lat": p[1], "color": _rgb(colour), "mentions": r["mentions"],
                        "radius": 120 + 600 * (r["mentions"] / top) ** 0.5, "status": r.get("location_status") or ""} for p in geom["coordinates"]]
            continue
        if r.get("latitude") is not None and show["points"] and not (geom and r["kind"] != "Point"):
            points.append({**info, "lon": r["longitude"], "lat": r["latitude"], "color": _rgb(colour), "mentions": r["mentions"],
                           "radius": 120 + 900 * (r["mentions"] / top) ** 0.5, "status": r.get("location_status") or ""})
    extra_pts, extra_lines, extra_areas = [], [], []
    if extras.get("all_shapes"):
        for r in rows:
            colour = tokens.category_colour(r["category_name"], theme_name)
            for g in r.get("extra") or []:
                info = {"name": r["canonical_name"], "category": i18n.category(r["category_name"]), "entity_id": r["entity_id"],
                        "detail": i18n.tr("Additional shape: {role}", role=i18n.tr(_ROLE_LABELS.get(g["role"], "Other")))}
                geom = g["geometry"]
                if geom["type"] in ("LineString", "MultiLineString") and show["lines"]:
                    for p in ([geom["coordinates"]] if geom["type"] == "LineString" else geom["coordinates"]):
                        extra_lines.append({**info, "path": p, "color": _rgb(colour, 120)})
                elif geom["type"] in ("Polygon", "MultiPolygon") and show["areas"]:
                    for p in ([geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]):
                        extra_areas.append({**info, "polygon": p, "fill": _rgb(colour, 28), "line": _rgb(colour, 120)})
                elif geom["type"] in ("Point", "MultiPoint") and show["points"]:
                    for p in ([geom["coordinates"]] if geom["type"] == "Point" else geom["coordinates"]):
                        extra_pts.append({**info, "lon": p[0], "lat": p[1], "color": _rgb(colour, 120)})
    if extra_areas:
        out.append(pdk.Layer("PolygonLayer", id="extra_areas", data=extra_areas, get_polygon="polygon", get_fill_color="fill",
                             get_line_color="line", line_width_min_pixels=1, pickable=True, auto_highlight=True))
    if extra_lines:
        out.append(pdk.Layer("PathLayer", id="extra_lines", data=extra_lines, get_path="path", get_color="color", width_min_pixels=2,
                             pickable=True, auto_highlight=True))
    if extra_pts:
        out.append(pdk.Layer("ScatterplotLayer", id="extra_points", data=extra_pts, get_position=["lon", "lat"], get_fill_color="color",
                             get_radius=90, radius_min_pixels=3, radius_max_pixels=8, pickable=True, auto_highlight=True))
    if areas:
        out.append(pdk.Layer("PolygonLayer", id="areas", data=areas, get_polygon="polygon", get_fill_color="fill", get_line_color="line",
                             line_width_min_pixels=1, pickable=True, auto_highlight=True))
    if lines:
        out.append(pdk.Layer("PathLayer", id="lines", data=lines, get_path="path", get_color="color", width_min_pixels=3,
                             pickable=True, auto_highlight=True))
    names = {r["entity_id"]: r["canonical_name"] for r in rows}
    arcs = []
    if pairs:
        top_w = max(p["weight"] for p in pairs)
        for p in pairs:
            a, b = located[p["a"]], located[p["b"]]
            arcs.append({"source": list(a), "target": list(b), "width": 1 + 5 * (p["weight"] - 1) / max(top_w - 1, 1),
                         "name": f"{names[p['a']]} ↔ {names[p['b']]}", "category": i18n.t("dm.arc.tip"),
                         "detail": i18n.t("network.together", count=i18n.num(p["weight"])), "pair": [p["a"], p["b"]]})
        out.append(pdk.Layer("ArcLayer", id="arcs", data=arcs, get_source_position="source", get_target_position="target",
                             get_width="width", width_min_pixels=1, get_source_color=_rgb(c["accent"], 150),
                             get_target_color=_rgb(c["accent"], 150), pickable=True, auto_highlight=True))
    segments = deepmap.path_segments(steps)
    if segments:
        path_data = [{**s, "color": _mix(c["ochre"], c["oxblood"], s["order"]), "width": 2 + min(s["times"], 4),
                      "name": f"{names[s['from_id']]} → {names[s['to_id']]}", "category": i18n.t("dm.path.tip"),
                      "detail": i18n.t("dm.path.at", passage=i18n.num(s["first_passage"]))} for s in segments]
        out.append(pdk.Layer("LineLayer", id="path", data=path_data, get_source_position="source", get_target_position="target",
                             get_color="color", get_width="width", width_min_pixels=2, pickable=True, auto_highlight=True))
    if extras["uncertain"]:
        halo = [dict(p, radius=p["radius"] * 1.9) for p in points if p["status"] in UNCERTAIN]
        if halo:
            out.append(pdk.Layer("ScatterplotLayer", id="uncertain", data=halo, get_position=["lon", "lat"], filled=False, stroked=True,
                                 get_line_color=_rgb(c["muted"], 200), line_width_min_pixels=1.5, get_radius="radius",
                                 radius_min_pixels=9, radius_max_pixels=30, pickable=False))
    if points and extras.get("columns"):
        out.append(map_views.columns(points, top))
    elif points:
        out.append(pdk.Layer("ScatterplotLayer", id="points", data=points, get_position=["lon", "lat"], get_fill_color="color",
                             get_radius="radius", radius_min_pixels=4, radius_max_pixels=18, stroked=True, get_line_color=[255, 255, 255],
                             line_width_min_pixels=1, pickable=True, auto_highlight=True))
    if notes:
        note_rows = [{"lon": f["geometry"]["coordinates"][0], "lat": f["geometry"]["coordinates"][1], "feature_id": f["properties"]["feature_id"],
                      "name": f["properties"].get("name", ""), "category": i18n.t("dm.note.tip"),
                      "detail": f["properties"].get("entity_name", "")} for f in notes if f["geometry"]["type"] == "Point"]
        out.append(pdk.Layer("ScatterplotLayer", id="notes", data=note_rows, get_position=["lon", "lat"], get_fill_color=_rgb(c["ochre"]),
                             get_line_color=_rgb(c["text"]), line_width_min_pixels=1.5, stroked=True, get_radius=80,
                             radius_min_pixels=6, radius_max_pixels=9, pickable=True, auto_highlight=True))
    return {"layers": out, "rows": rows, "points": points, "lines": lines, "areas": areas, "steps": steps, "pairs": pairs,
            "user": user, "notes": notes, "located": located, "user_layers": user_layers}


def view_state(points, lines, areas, focus=None):
    if focus:
        return pdk.ViewState(latitude=focus[1], longitude=focus[0], zoom=11, pitch=0)
    lats, lons = [], []
    for p in points:
        lats.append(p["lat"]); lons.append(p["lon"])
    for item in lines + areas:
        coords = item.get("path") or (item.get("polygon") or [[]])[0]
        for lon, lat, *_ in coords[:: max(1, len(coords) // 50)]:
            lats.append(lat); lons.append(lon)
    if not lats:
        return pdk.ViewState(latitude=22.98, longitude=88.6, zoom=7)
    span = max(max(lats) - min(lats), max(lons) - min(lons), 0.05)
    zoom = 10 if span < 0.2 else 9 if span < 0.5 else 8 if span < 1.2 else 7 if span < 2.5 else 6 if span < 5 else 5
    return pdk.ViewState(latitude=(max(lats) + min(lats)) / 2, longitude=(max(lons) + min(lons)) / 2, zoom=zoom, pitch=0)


def read_pick(event) -> dict | None:
    """What was clicked: a place, a layer feature, a note, a pair of places or a path step."""
    try:
        objs = event.selection.objects or {}
    except AttributeError:
        return None
    for layer_id, items in objs.items():
        if not items:
            continue
        obj = items[0]
        props = obj.get("properties", obj) if isinstance(obj, dict) else {}
        if layer_id in ("points", "lines", "areas"):
            return {"type": "entity", "id": obj.get("entity_id")}
        if layer_id == "notes":
            return {"type": "note", "id": obj.get("feature_id")}
        if layer_id.startswith("lyr_"):
            return {"type": "feature", "id": props.get("feature_id")}
        if layer_id == "arcs":
            return {"type": "pair", "ids": obj.get("pair")}
        if layer_id == "path":
            return {"type": "entity", "id": obj.get("to_id")}
    return None


# ------------------------------------------------------------------ details panel

def open_in_reader(doc_id: str, passage_id: str) -> None:
    from ui import reader_page
    with db.get_connection() as conn:
        page = deepmap.reader_page(conn, doc_id, passage_id, reader_page.PAGE_SIZE)
    st.session_state["selected_doc"] = doc_id
    st.session_state[f"reader_page_{doc_id}"] = page
    st.session_state["reader_goto"] = {"doc": doc_id, "pid": passage_id}
    nav.switch("reader")


def _entity_panel(row, doc_ids, doc_id, seq_range):
    t = i18n.t
    eid = row["entity_id"]
    with db.get_connection() as conn:
        records = layer_store.entity_features(conn, eid)
    st.markdown(f"<div class='anv-word' lang='bn' style='font-size:1.6rem'>{html.escape(row['canonical_name'])}</div>"
                f"<div class='anv-chips'><span class='anv-chip'>{html.escape(i18n.category(row['category_name']))}</span>"
                f"<span class='anv-meta'>{html.escape(t('spatial.as.' + row['kind']))} · "
                f"{html.escape(t('network.mentions', count=i18n.num(row['mentions'])))}</span></div>", unsafe_allow_html=True)
    if row.get("latitude") is not None:
        st.caption(t("ent.panel.coords", lat=round(row["latitude"], 4), lon=round(row["longitude"], 4), src=row["coordinate_source"] or "—")
                   + " · " + t("dm.certainty." + (row.get("location_status") or "Uncertain")))
    if row.get("latitude") is not None:
        with st.popover(i18n.tr("Street-level view"), icon=":material/streetview:"):
            st.caption(i18n.tr("Opens in your browser and sends this point's coordinates to that service."))
            for label, url in map_views.street_links(row["latitude"], row["longitude"]).items():
                st.link_button(label, url, width="stretch")
    notes = [r for r in records if r["kind"] == "notes"]
    others = [r for r in records if r["kind"] != "notes"]
    tabs = st.tabs([t("dm.tab.passages"), t("dm.tab.notes", count=i18n.num(len(notes))), t("dm.tab.records", count=i18n.num(len(others)))])
    with tabs[0]:
        key = f"dm_pp_{eid}"
        page = st.session_state.get(key, 0)
        with db.get_connection() as conn:
            items, total = deepmap.passages_for(conn, eid, [doc_id] if doc_id else doc_ids, limit=PASSAGES_PER_PAGE,
                                                offset=page * PASSAGES_PER_PAGE, seq_range=seq_range if doc_id else None)
        if not items:
            st.caption(t("dm.no_passages"))
        for i, it in enumerate(items):
            st.markdown(f"<div class='anv-meta'>{html.escape(it['doc_id'])} · {html.escape(t('dm.passage', n=i18n.num(it['sequence'])))}</div>"
                        f"<div lang='bn' style='font-family:var(--font-reading, serif);line-height:1.7'>{it['snippet']}</div>",
                        unsafe_allow_html=True)
            if st.button(t("dm.open_reader"), key=f"dm_open_{it['passage_id']}", type="tertiary", icon=":material/menu_book:"):
                open_in_reader(it["doc_id"], it["passage_id"])
        if total > PASSAGES_PER_PAGE:
            a, b, c_ = st.columns([1, 2, 1], vertical_alignment="center")
            if a.button("‹", key=f"{key}_prev", disabled=page == 0):
                st.session_state[key] = page - 1
                st.rerun()
            b.caption(t("dm.passages.count", shown=i18n.num(min(total, (page + 1) * PASSAGES_PER_PAGE)), total=i18n.num(total)))
            if c_.button("›", key=f"{key}_next", disabled=(page + 1) * PASSAGES_PER_PAGE >= total):
                st.session_state[key] = page + 1
                st.rerun()
    with tabs[1]:
        for n in notes:
            _note_body(n["properties"], n["feature_id"])
        _add_note_form(eid, row)
    with tabs[2]:
        if not others:
            st.caption(t("dm.no_records"))
        for r in others:
            period = " – ".join(x for x in (r["valid_from"] or r["period_start"], r["valid_to"] or r["period_end"]) if x)
            st.markdown(f"**{html.escape(r['name'] or '—')}** · {html.escape(r['layer_name'])}" + (f" · {html.escape(period)}" if period else ""))
            props = {k: v for k, v in r["properties"].items() if v not in (None, "") and not str(k).startswith("_")}
            if props:
                st.caption(" · ".join(f"{k}: {v}" for k, v in list(props.items())[:8]))
            if r["attribution"]:
                st.caption(r["attribution"])


def _note_body(props: dict, feature_id: int):
    t = i18n.t
    with st.container(border=True):
        st.markdown(f"**{html.escape(props.get('name', ''))}** <span class='anv-meta'>· {html.escape(t('dm.note.kind.' + props.get('note_kind', 'note')))}"
                    + (f" · {html.escape(props['period'])}" if props.get("period") else "") + "</span>", unsafe_allow_html=True)
        if props.get("body"):
            st.markdown(html.escape(props["body"]).replace("\n", "  \n"))
        image = props.get("image")
        if image:
            folder = (Path(db.DB_PATH).resolve().parent / MEDIA_DIR).resolve()
            path = (folder.parent / str(image)).resolve()
            if path.is_relative_to(folder) and path.is_file():        # only images kept beside the database
                st.image(str(path))
        if props.get("citation"):
            st.caption(t("dm.note.cite", citation=props["citation"]))
        if st.button(t("dm.note.delete"), key=f"dm_note_del_{feature_id}", type="tertiary", icon=":material/delete:"):
            with db.get_connection() as conn:
                layer_store.delete_feature(conn, feature_id)
            st.rerun()


MEDIA_DIR = "anvaya_media"
_IMAGE_TYPES = ("png", "jpg", "jpeg", "webp")


def save_media(data: bytes, filename: str) -> str:
    """Store an image beside the database; returns its path relative to the database folder."""
    import uuid
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext not in _IMAGE_TYPES:
        raise ValueError("Images must be PNG, JPEG or WebP.")
    if len(data) > 10 * 1024 * 1024:
        raise ValueError("Images must be under 10 MB.")
    folder = Path(db.DB_PATH).resolve().parent / MEDIA_DIR
    folder.mkdir(exist_ok=True)
    name = f"{uuid.uuid4().hex}.{ext}"
    (folder / name).write_bytes(data)
    return f"{MEDIA_DIR}/{name}"


def _add_note_form(eid, row):
    t = i18n.t
    with st.popover(t("dm.note.add"), icon=":material/edit_note:", width="stretch"):
        with st.form(f"dm_note_form_{eid}", clear_on_submit=True):
            title = st.text_input(t("dm.note.title"))
            kind = st.selectbox(t("dm.note.kind"), ["note", "oral", "archival", "field", "image"], format_func=lambda k: t("dm.note.kind." + k))
            body = st.text_area(t("dm.note.body"), height=120)
            period = st.text_input(t("dm.note.period"), placeholder=t("dm.note.period.placeholder"))
            citation = st.text_input(t("dm.note.citation"))
            image = st.file_uploader(t("dm.note.image"), type=list(_IMAGE_TYPES))
            if st.form_submit_button(t("common.save"), type="primary"):
                try:
                    media = save_media(image.getvalue(), image.name) if image else ""
                    with db.get_connection() as conn:
                        if row.get("latitude") is None:
                            anchor = _anchor(row)
                            if not anchor:
                                raise ValueError(t("dm.note.no_location"))
                            layer_store.add_note(conn, title=title, body=body, entity_id=eid, lon=anchor[0], lat=anchor[1],
                                                 citation=citation, image=media, period=period, kind=kind)
                        else:
                            layer_store.add_note(conn, title=title, body=body, entity_id=eid, citation=citation, image=media,
                                                 period=period, kind=kind)
                    st.session_state["spatial_flash"] = t("dm.note.saved")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))


def _feature_panel(feature_id, rows):
    t = i18n.t
    with db.get_connection() as conn:
        r = conn.execute("""SELECT f.*, l.name AS layer_name, l.attribution, l.period_start, l.period_end, l.kind FROM layer_features f
                            JOIN map_layers l ON l.layer_id = f.layer_id WHERE f.feature_id = ?""", (feature_id,)).fetchone()
    if r is None:
        st.caption(t("dm.gone"))
        return
    props = json.loads(r["properties_json"] or "{}")
    if r["kind"] == "notes":
        _note_body({**props}, feature_id)
        return
    st.markdown(f"<div class='anv-word' lang='bn' style='font-size:1.4rem'>{html.escape(r['name'] or '—')}</div>"
                f"<div class='anv-meta'>{html.escape(r['layer_name'])}"
                + (f" · {html.escape(' – '.join(x for x in (r['valid_from'] or r['period_start'], r['valid_to'] or r['period_end']) if x))}"
                   if (r['valid_from'] or r['period_start']) else "") + "</div>", unsafe_allow_html=True)
    shown = {k: v for k, v in props.items() if v not in (None, "") and not str(k).startswith("_")}
    if shown:
        st.dataframe([{"key": k, "value": str(v)} for k, v in list(shown.items())[:40]], hide_index=True, width="stretch",
                     column_config={"key": t("dm.prop"), "value": t("dm.value")})
    if r["attribution"]:
        st.caption(r["attribution"])
    places = {x["entity_id"]: x["canonical_name"] for x in rows}
    current = r["entity_id"]
    options = [None] + sorted(places, key=lambda k: places[k])
    choice = st.selectbox(t("dm.link"), options, index=options.index(current) if current in options else 0, key=f"dm_link_{feature_id}",
                          format_func=lambda k: t("dm.link.none") if k is None else places[k], help=t("dm.link.help"))
    if choice != current and st.button(t("dm.link.save"), key=f"dm_link_save_{feature_id}", type="primary"):
        with db.get_connection() as conn:
            layer_store.link_feature(conn, feature_id, choice)
        st.rerun()


def _pair_panel(ids, rows, doc_ids):
    t = i18n.t
    names = {r["entity_id"]: r["canonical_name"] for r in rows}
    a, b = ids
    st.markdown(f"**{html.escape(names.get(a, a))} ↔ {html.escape(names.get(b, b))}**")
    with db.get_connection() as conn:
        rows_ = conn.execute(f"""SELECT m1.doc_id, m1.passage_id, p.sequence, p.plain_text FROM mentions m1
                                 JOIN mentions m2 ON m2.passage_id = m1.passage_id AND m2.entity_id = ? AND m2.deleted_at IS NULL
                                 JOIN passages p ON p.passage_id = m1.passage_id
                                 WHERE m1.entity_id = ? AND m1.deleted_at IS NULL AND m1.doc_id IN ({', '.join('?' for _ in doc_ids)})
                                 GROUP BY m1.passage_id ORDER BY m1.doc_id, p.sequence LIMIT 6""", [b, a] + doc_ids).fetchall()
    for r in rows_:
        st.markdown(f"<div class='anv-meta'>{html.escape(r['doc_id'])} · {html.escape(t('dm.passage', n=i18n.num(r['sequence'])))}</div>"
                    f"<div lang='bn'>{html.escape((r['plain_text'] or '')[:260])}…</div>", unsafe_allow_html=True)
        if st.button(t("dm.open_reader"), key=f"dm_pair_open_{r['passage_id']}", type="tertiary", icon=":material/menu_book:"):
            open_in_reader(r["doc_id"], r["passage_id"])


# ------------------------------------------------------------------ map image

def map_image(built, show, extras, title_suffix, fmt, *, title: str | None = None, subtitle: str | None = None, credits: str = "",
              dpi: int = 200, **opts):
    t = i18n.t
    feats, legend = [], {}
    for r in built["rows"]:
        g = _geom(r)
        kind = (g or {}).get("type", "")
        if g and (("Line" in kind and not show["lines"]) or ("Polygon" in kind and not show["areas"])):
            g = None
        if g is None and r.get("latitude") is not None and show["points"]:
            g = {"type": "Point", "coordinates": [r["longitude"], r["latitude"]]}
        if g is None:
            continue
        colour = tokens.category_colour(r["category_name"], "Warm Ivory")
        legend[i18n.category(r["category_name"])] = colour
        feats.append({"name": r["canonical_name"], "colour": colour, "mentions": r["mentions"], "geometry": g,
                      "uncertain": extras["uncertain"] and (r.get("location_status") in UNCERTAIN)})
    context = []
    for l, fc in built["user"]:
        legend[l["name"]] = l["style"].get("colour", "#5B5F8C")
        by = l["style"].get("colour_by")
        ranged = layer_store.colour_by(fc, by) if by else None
        for f in fc["features"]:
            colour = l["style"].get("colour", "#5B5F8C")
            if ranged and f["properties"].get("_fill"):
                colour = "#{:02X}{:02X}{:02X}".format(*f["properties"]["_fill"][:3])
            context.append({"geometry": f["geometry"], "colour": colour, "alpha": float(l["style"].get("opacity", 0.55))})
    path = [[s["lon"], s["lat"]] for s in built["steps"]]
    images = []
    with db.get_connection() as conn:
        for l in built.get("user_layers", []):
            meta = l["style"].get("raster") or {}
            png = rasters.print_image(conn, l["layer_id"]) if l["kind"] == "image" else None
            if png and meta.get("bounds_geo"):
                images.append({"png": png, "bounds": meta["bounds_geo"], "alpha": l["style"].get("opacity", 0.75)})
                legend[l["name"]] = "#A8743A"
    attrib = layer_store.attributions([l for l, _ in built["user"]] + [l for l in built.get("user_layers", []) if l["kind"] == "image"])
    note = " · ".join(["ANVAYA", "WGS 84"] + ([credits] if credits else []) + attrib)
    if not feats and not context and not images:
        raise ValueError("nothing to draw")
    return figures.map_image(feats, title=(t("spatial.image.title") + title_suffix) if title is None else title,
                             subtitle=t("spatial.image.sub", count=i18n.num(len(feats))) if subtitle is None else subtitle,
                             legend_labels=legend, context=context, path=path, path_label=t("dm.path") if path else "",
                             uncertain_label=t("dm.uncertain"), note=note, fmt=fmt, dpi=dpi, rasters=images, **opts)


# ------------------------------------------------------------------ the tab

def render_map(rows, scoped_docs, theme_name):
    t = i18n.t
    doc_ids = [d["doc_id"] for d in scoped_docs]
    show, shown, cats, doc_id, seq_range, extras, user_layers = _controls(rows, scoped_docs)
    built = build(shown, theme_name, show, extras, user_layers, doc_ids, doc_id, seq_range)
    if doc_id and seq_range:
        st.caption(t("dm.range.caption", count=i18n.num(len(built["rows"])), total=i18n.num(len(shown)),
                     start=i18n.num(seq_range[0]), end=i18n.num(seq_range[1])))
    focus = None
    target = st.session_state.pop("sp_focus_entity", None)
    if target:
        r = next((r for r in rows if r["entity_id"] == target), None)
        focus = _anchor(r) if r else None
        st.session_state["sp_pick"] = {"type": "entity", "id": target}
    left, right = st.columns([3, 1.35], gap="medium")
    with left:
        if not built["layers"]:
            st.info(t("spatial.nothing_drawn"))
        else:
            dark = tokens.tokens(theme_name)["base"] == "dark"
            deck = map_views.deck(built["layers"], view_state(built["points"], built["lines"], built["areas"], focus),
                                  base=st.session_state.get("sp_base", "plain"), view=st.session_state.get("sp_view", "2d"), dark=dark,
                                  exaggeration=float(st.session_state.get("sp_exag", 5)),
                                  tooltip={"html": "<b>{name}</b><br/>{category}<br/>{detail}",
                                           "style": {"fontFamily": "Noto Serif Bengali, Inter, sans-serif"}})
            event = st.pydeck_chart(deck, height=580, on_select="rerun", selection_mode="single-object", key="sp_deck")
            pick = read_pick(event)
            if pick and pick != st.session_state.get("sp_pick"):
                st.session_state["sp_pick"] = pick
                if pick["type"] == "entity":
                    st.session_state["sp_selected"] = pick["id"]
        st.segmented_control(t("spatial.base"), list(map_views.BASES), key="sp_base", default="plain",
                             format_func=lambda k: i18n.tr(BASE_LABELS[k]), required=True)
        st.segmented_control(i18n.tr("View"), list(map_views.VIEWS), key="sp_view", default="2d",
                             format_func=lambda k: i18n.tr(VIEW_LABELS[k]), required=True)
        view = st.session_state.get("sp_view", "2d")
        if view == "terrain":
            st.slider(i18n.tr("Height exaggeration"), 1, 30, 5, key="sp_exag",
                      help=i18n.tr("The delta is nearly flat: raising heights makes river terraces, levees and hills visible."))
        if view == "globe":
            st.caption(i18n.tr("The globe shows your places and layers on a graticule; add Natural Earth countries in Layers for land outlines."))
        base = st.session_state.get("sp_base", "plain")
        used = [base] if base != "none" and view in ("2d", "oblique") else []
        if view == "terrain":
            used = [base if base in ("satellite", "hybrid", "topo") else "plain", "terrain"]
        if used:
            st.caption(i18n.tr("Background: {credits}", credits=" · ".join(dict.fromkeys(map_views.ATTRIBUTION[u] for u in used))))
        st.caption(t("dm.legend"))
        attrib = layer_store.attributions(user_layers)
        if attrib:
            st.caption(t("dm.attribution", text=" · ".join(attrib)))
        if built["layers"]:
            suffix = f" — {doc_id}" if doc_id else ""
            charts.downloads(lambda fmt: map_image(built, show, extras, suffix, fmt), "anvaya_map", "sp_map")
            st.caption(t("spatial.image.note") + " " + t("dm.boundary.caution"))
    with right:
        pick = st.session_state.get("sp_pick") or ({"type": "entity", "id": st.session_state["sp_selected"]}
                                                   if st.session_state.get("sp_selected") else None)
        by_id = {r["entity_id"]: r for r in built["rows"]} or {}
        all_rows = {r["entity_id"]: r for r in rows}
        with st.container(border=True):
            if pick and pick["type"] == "entity" and pick["id"] in all_rows:
                _entity_panel(by_id.get(pick["id"], all_rows[pick["id"]]), doc_ids, doc_id, seq_range)
            elif pick and pick["type"] in ("feature", "note") and pick.get("id"):
                _feature_panel(int(pick["id"]), rows)
            elif pick and pick["type"] == "pair" and pick.get("ids"):
                _pair_panel(pick["ids"], rows, [doc_id] if doc_id else doc_ids)
            else:
                st.markdown(f"<div class='anv-muted' style='padding:.6rem 0'>{html.escape(t('dm.pick'))}</div>", unsafe_allow_html=True)
        legend = "".join(f"<div><span class='anv-dot' style='background:{tokens.category_colour(c, theme_name)}'></span> "
                         f"{html.escape(i18n.category(c))}</div>" for c in cats)
        legend += "".join(f"<div><span class='anv-dot' style='background:{l['style'].get('colour') if l['kind'] != 'image' else 'linear-gradient(90deg,#F2E8C9,#6B4423)'}'></span> "
                          f"{html.escape(_layer_label(l))}</div>" for l in user_layers)
        st.markdown(f"<div class='anv-meta' style='margin-top:1rem;line-height:1.9'>{legend}</div>", unsafe_allow_html=True)

    if built["steps"]:
        with st.expander(t("dm.route", count=i18n.num(len(built["steps"])))):
            names = {r["entity_id"]: r["canonical_name"] for r in built["rows"]}
            st.markdown(" → ".join(f"{html.escape(names.get(s['entity_id'], '?'))}<sub>{i18n.num(s['sequence'])}</sub>"
                                   for s in built["steps"]), unsafe_allow_html=True)
            st.caption(t("dm.route.note"))
    built["show"], built["extras"], built["doc_id"] = show, extras, doc_id
    return built
