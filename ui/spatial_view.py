"""Spatial Analysis: places only, as points, lines and areas, with their shapes fetched on request."""
from __future__ import annotations

import html
import json

import pandas as pd
import pydeck as pdk
import streamlit as st

from database import db
from modules import spatial
from modules import figures
from ui import charts, components, tokens
from utils import i18n


def _rgb(hex_colour: str, alpha: int = 255) -> list[int]:
    h = hex_colour.lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)] + [alpha]


def place_rows(conn, profile_id: int, doc_ids: list[str]) -> list[dict]:
    ph = ", ".join("?" for _ in doc_ids) or "''"
    rows = conn.execute(f"""
        SELECT e.entity_id, e.canonical_name, e.latitude, e.longitude, e.geometry_type, e.geometry_json, e.coordinate_source,
               e.location_status, c.name AS category_name,
               (SELECT COUNT(*) FROM mentions m WHERE m.entity_id = e.entity_id AND m.deleted_at IS NULL AND m.doc_id IN ({ph})) AS mentions
        FROM entities e JOIN entity_categories c ON c.category_id = e.category_id
        WHERE e.profile_id = ? AND e.deleted_at IS NULL
        ORDER BY e.canonical_name""", doc_ids + [profile_id]).fetchall()
    chosen = spatial.chosen_kinds(conn)
    out = []
    for r in rows:
        r = dict(r)
        if not spatial.is_place(r["category_name"]) or not r["mentions"]:
            continue
        r["kind"] = spatial.effective_kind(r, chosen)
        r["has_point"] = r["latitude"] is not None
        r["has_shape"] = bool(r["geometry_json"])
        out.append(r)
    return out


def _layers(rows, theme_name, show):
    top = max([r["mentions"] for r in rows] + [1])
    points, lines, areas = [], [], []
    for r in rows:
        colour = tokens.category_colour(r["category_name"], theme_name)
        info = {"name": r["canonical_name"], "category": i18n.category(r["category_name"]), "entity_id": r["entity_id"]}
        geom = None
        if r["geometry_json"]:
            try:
                geom = json.loads(r["geometry_json"])
            except (ValueError, TypeError):
                geom = None
        if geom and geom.get("type") in ("LineString", "MultiLineString") and show["lines"]:
            parts = [geom["coordinates"]] if geom["type"] == "LineString" else geom["coordinates"]
            lines += [{**info, "path": p, "color": _rgb(colour)} for p in parts]
        elif geom and geom.get("type") in ("Polygon", "MultiPolygon") and show["areas"]:
            parts = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
            areas += [{**info, "polygon": p, "fill": _rgb(colour, 70), "line": _rgb(colour)} for p in parts]
        if r["has_point"] and show["points"] and not (geom and r["kind"] != "Point"):
            points.append({**info, "lon": r["longitude"], "lat": r["latitude"], "color": _rgb(colour), "mentions": r["mentions"],
                           "radius": 120 + 900 * (r["mentions"] / top) ** 0.5})
    layers = []
    if areas:
        layers.append(pdk.Layer("PolygonLayer", id="areas", data=areas, get_polygon="polygon", get_fill_color="fill", get_line_color="line",
                                line_width_min_pixels=1, pickable=True, auto_highlight=True))
    if lines:
        layers.append(pdk.Layer("PathLayer", id="lines", data=lines, get_path="path", get_color="color", width_min_pixels=3,
                                pickable=True, auto_highlight=True))
    if points:
        layers.append(pdk.Layer("ScatterplotLayer", id="points", data=points, get_position=["lon", "lat"], get_fill_color="color",
                                get_radius="radius", radius_min_pixels=4, radius_max_pixels=18, stroked=True, get_line_color=[255, 255, 255],
                                line_width_min_pixels=1, pickable=True, auto_highlight=True))
    return layers, points, lines, areas


def _view(points, lines, areas):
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


def _co_mentioned(conn, entity_id, doc_ids, limit=8):
    ph = ", ".join("?" for _ in doc_ids)
    return [dict(r) for r in conn.execute(f"""
        SELECT e.canonical_name, c.name AS category_name, COUNT(DISTINCT m2.passage_id) AS together
        FROM mentions m1 JOIN mentions m2 ON m2.passage_id = m1.passage_id AND m2.entity_id <> m1.entity_id AND m2.deleted_at IS NULL
        JOIN entities e ON e.entity_id = m2.entity_id AND e.deleted_at IS NULL LEFT JOIN entity_categories c ON c.category_id = e.category_id
        WHERE m1.entity_id = ? AND m1.deleted_at IS NULL AND m1.doc_id IN ({ph})
        GROUP BY m2.entity_id ORDER BY together DESC LIMIT ?""", [entity_id] + doc_ids + [limit])]


def _details(row, doc_ids):
    t = i18n.t
    with db.get_connection() as conn:
        near = _co_mentioned(conn, row["entity_id"], doc_ids)
    with st.container(border=True):
        st.markdown(f"<div class='anv-word' lang='bn' style='font-size:1.6rem'>{html.escape(row['canonical_name'])}</div>"
                    f"<div class='anv-chips'><span class='anv-chip'>{html.escape(i18n.category(row['category_name']))}</span>"
                    f"<span class='anv-meta'>{html.escape(t('spatial.kind.' + row['kind']))} · {html.escape(t('ent.panel.counts', mentions=i18n.num(row['mentions']), docs='–'))}</span></div>",
                    unsafe_allow_html=True)
        if row["has_point"]:
            st.caption(t("ent.panel.coords", lat=round(row["latitude"], 4), lon=round(row["longitude"], 4), src=row["coordinate_source"] or "—"))
        if near:
            st.markdown(f"**{t('spatial.near')}**")
            st.markdown("  \n".join(f"{html.escape(n['canonical_name'])} · {html.escape(i18n.category(n['category_name']))} · "
                                    f"{t('spatial.together', count=i18n.num(n['together']))}" for n in near))


def _fetch(rows, label_key):
    t = i18n.t
    bar = st.progress(0.0, text=t("spatial.fetching"))
    counts = {"point": 0, "shape": 0, "nothing": 0, "error": 0}
    for i, r in enumerate(rows, 1):
        try:
            with db.get_connection() as conn:
                counts[spatial.fetch_for(conn, r)] += 1
        except Exception:
            counts["error"] += 1
        bar.progress(i / len(rows), text=t("spatial.fetching.n", done=i, total=len(rows)))
    bar.empty()
    st.session_state["spatial_flash"] = t("spatial.fetched", points=i18n.num(counts["point"]), shapes=i18n.num(counts["shape"]),
                                          nothing=i18n.num(counts["nothing"]), errors=i18n.num(counts["error"]))


def _map_image(rows, show, fmt):
    feats, used = [], {}
    for r in rows:
        geom = None
        if r["geometry_json"]:
            try:
                geom = json.loads(r["geometry_json"])
            except (ValueError, TypeError):
                geom = None
        kind = (geom or {}).get("type", "")
        if geom and (("Line" in kind and not show["lines"]) or ("Polygon" in kind and not show["areas"])):
            geom = None
        if geom is None and r["has_point"] and show["points"]:
            geom = {"type": "Point", "coordinates": [r["longitude"], r["latitude"]]}
        if geom is None:
            continue
        colour = tokens.category_colour(r["category_name"], "Warm Ivory")
        used[i18n.category(r["category_name"])] = colour
        feats.append({"name": r["canonical_name"], "colour": colour, "mentions": r["mentions"], "geometry": geom})
    t = i18n.t
    return figures.map_image(feats, title=t("spatial.image.title"), subtitle=t("spatial.image.sub", count=i18n.num(len(feats))),
                             legend_labels=used, fmt=fmt)


def render(scoped_docs: list, profile_id: int) -> None:
    t = i18n.t
    theme_name = st.session_state.get("theme_mode")
    doc_ids = [d["doc_id"] for d in scoped_docs]
    with db.get_connection() as conn:
        rows = place_rows(conn, profile_id, doc_ids)
    if st.session_state.get("spatial_flash"):
        st.success(st.session_state.pop("spatial_flash"))
    if not rows:
        st.info(t("spatial.none"))
        return
    components.metric_row([{"label": t("spatial.m.places"), "value": len(rows)},
                           {"label": t("spatial.m.located"), "value": sum(r["has_point"] or r["has_shape"] for r in rows)},
                           {"label": t("spatial.m.shapes"), "value": sum(r["has_shape"] for r in rows)},
                           {"label": t("spatial.m.missing"), "value": sum(not (r["has_point"] or r["has_shape"]) for r in rows)}], per_row=4)
    map_tab, data_tab = st.tabs([t("spatial.tab.map"), t("spatial.tab.places")])
    with map_tab:
        f1, f2, f3, f4 = st.columns([1, 1, 1, 3], vertical_alignment="bottom")
        show = {"points": f1.toggle(t("spatial.kind.Point"), True, key="sp_points"),
                "lines": f2.toggle(t("spatial.kind.LineString"), True, key="sp_lines"),
                "areas": f3.toggle(t("spatial.kind.Polygon"), True, key="sp_areas")}
        cats = sorted({r["category_name"] for r in rows})
        chosen = f4.multiselect(t("reader.categories"), cats, default=cats, key="sp_cats", format_func=i18n.category,
                                placeholder=t("reader.categories.all"))
        shown = [r for r in rows if r["category_name"] in (chosen or cats)]
        layers, points, lines, areas = _layers(shown, theme_name, show)
        left, right = st.columns([3, 1.3], gap="medium")
        with left:
            if not layers:
                st.info(t("spatial.nothing_drawn"))
            else:
                dark = tokens.tokens(theme_name)["base"] == "dark"
                styles = {"plain": pdk.map_styles.CARTO_DARK if dark else pdk.map_styles.CARTO_LIGHT,
                          "detailed": pdk.map_styles.CARTO_ROAD, "quiet": pdk.map_styles.CARTO_DARK_NO_LABELS if dark else pdk.map_styles.CARTO_LIGHT_NO_LABELS,
                          "none": None}
                deck = pdk.Deck(layers=layers, initial_view_state=_view(points, lines, areas),
                                map_style=styles[st.session_state.get("sp_base", "plain")],
                                tooltip={"html": "<b>{name}</b><br/>{category}",
                                         "style": {"fontFamily": "Noto Serif Bengali, Inter, sans-serif"}})
                event = st.pydeck_chart(deck, height=560, on_select="rerun", selection_mode="single-object", key="sp_deck")
                picked = None
                try:
                    objs = event.selection.objects or {}
                    for layer_objs in objs.values():
                        if layer_objs:
                            picked = layer_objs[0].get("entity_id")
                except AttributeError:
                    picked = None
                if picked:
                    st.session_state["sp_selected"] = picked
            st.segmented_control(t("spatial.base"), ["plain", "detailed", "quiet", "none"], key="sp_base", default="plain",
                                 format_func=lambda k: t(f"spatial.base.{k}"), required=True)
            st.caption(t("spatial.legend"))
            if layers:
                charts.downloads(lambda fmt: _map_image(shown, show, fmt), "anvaya_map", "sp_map")
                st.caption(t("spatial.image.note"))
        with right:
            sel = next((r for r in rows if r["entity_id"] == st.session_state.get("sp_selected")), None)
            if sel:
                _details(sel, doc_ids)
            else:
                st.markdown(f"<div class='anv-muted' style='padding:1rem 0'>{html.escape(t('spatial.pick'))}</div>", unsafe_allow_html=True)
            legend = "".join(f"<div><span class='anv-dot' style='background:{tokens.category_colour(c, theme_name)}'></span> "
                             f"{html.escape(i18n.category(c))}</div>" for c in cats)
            st.markdown(f"<div class='anv-meta' style='margin-top:1rem;line-height:1.9'>{legend}</div>", unsafe_allow_html=True)

        ranked = sorted(shown, key=lambda r: -r["mentions"])[:25]
        if ranked:
            keys = list(dict.fromkeys(r["category_name"] for r in ranked))
            charts.show(figures.Chart("barh", [{"place": r["canonical_name"], "key": r["category_name"], "mentions": r["mentions"],
                                                 "category": i18n.category(r["category_name"])} for r in ranked],
                                      x="mentions", y="place", colour_field="key", by_category=True,
                                      colours=charts.category_colours(keys), labels=charts.category_labels(keys),
                                      title=t("spatial.chart.top", count=i18n.num(len(ranked))), x_title=t("ent.col.mentions"), y_title="",
                                      note=t("chart.note", scope=t("page.spatial.title"))),
                        "sp_top", file_name="anvaya_most_mentioned_places", heading=t("spatial.chart.top", count=i18n.num(len(ranked))))

    with data_tab:
        st.caption(t("spatial.places.note"))
        kinds = {k: t(f"spatial.as.{k}") for k in spatial.KINDS}
        back = {v: k for k, v in kinds.items()}
        frame = pd.DataFrame([{"fetch": not (r["has_point"] or r["has_shape"]), "entity_id": r["entity_id"], "name": r["canonical_name"],
                               "category": i18n.category(r["category_name"]), "mentions": r["mentions"], "kind": kinds[r["kind"]],
                               "status": t("spatial.st.shape") if r["has_shape"] else t("spatial.st.point") if r["has_point"] else t("spatial.st.missing"),
                               "source": (r["coordinate_source"] or "") if (r["has_point"] or r["has_shape"]) else ""} for r in rows])
        edited = st.data_editor(frame, hide_index=True, width="stretch", key="sp_table", height=min(40 + 35 * len(rows), 520),
                                disabled=["entity_id", "name", "category", "mentions", "status", "source"],
                                column_order=["fetch", "name", "category", "mentions", "kind", "status", "source"],
                                column_config={"fetch": st.column_config.CheckboxColumn(t("spatial.col.fetch"), width="small"),
                                               "name": st.column_config.TextColumn(t("ent.col.name")),
                                               "category": st.column_config.TextColumn(t("review.category")),
                                               "mentions": st.column_config.NumberColumn(t("ent.col.mentions"), format="%d", width="small"),
                                               "kind": st.column_config.SelectboxColumn(t("spatial.col.kind"), options=list(kinds.values()), required=True),
                                               "status": st.column_config.TextColumn(t("spatial.col.status")),
                                               "source": st.column_config.TextColumn(t("spatial.col.source"), width="large")})
        by_id = {r["entity_id"]: r for r in rows}
        changed = [(rid, back[k]) for rid, k in zip(edited["entity_id"], edited["kind"]) if back[k] != by_id[rid]["kind"]]
        ticked = [by_id[rid] for rid, f in zip(edited["entity_id"], edited["fetch"]) if f]
        b1, b2 = st.columns(2)
        if b1.button(t("spatial.save_kinds", count=i18n.num(len(changed))), disabled=not changed, key="sp_save_kinds"):
            with db.get_connection() as conn:
                for rid, kind in changed:
                    spatial.set_kind(conn, rid, kind)
            st.rerun()
        if b2.button(t("spatial.fetch", count=i18n.num(len(ticked))), type="primary", disabled=not ticked, key="sp_fetch",
                     help=t("spatial.fetch.help")):
            with db.get_connection() as conn:
                for rid, kind in changed:
                    spatial.set_kind(conn, rid, kind)
            for r in ticked:
                r["kind"] = dict(changed).get(r["entity_id"], r["kind"])
            _fetch(ticked, "spatial.fetch")
            st.rerun()
        st.caption(t("spatial.fetch.help"))

        with st.expander(t("spatial.manual")):
            opts = {r["entity_id"]: r for r in rows}
            eid = st.selectbox(t("reader.annotate.entity"), list(opts), format_func=lambda x: opts[x]["canonical_name"], key="spatial_entity")
            e = opts[eid]
            with st.form("spatial_coordinate_form"):
                c1, c2 = st.columns(2)
                lat = c1.number_input(t("spatial.lat"), value=float(e["latitude"] or 0.0), min_value=-90.0, max_value=90.0, format="%.6f")
                lon = c2.number_input(t("spatial.lon"), value=float(e["longitude"] or 0.0), min_value=-180.0, max_value=180.0, format="%.6f")
                sources = ["researcher", "authority-adopted", "historical-estimate"]
                src = st.selectbox(t("spatial.col.source"), sources, format_func=lambda s: t(f"spatial.src.{s}"))
                statuses = ["Certain", "Uncertain", "Approximate", "Historical"]
                status = st.selectbox(t("spatial.certainty"), statuses, index=1, format_func=lambda s: t(f"spatial.cert.{s}"))
                s1, s2 = st.columns(2)
                save = s1.form_submit_button(t("common.save"), type="primary")
                clear = s2.form_submit_button(t("spatial.clear"))
            if save:
                with db.get_connection() as conn:
                    conn.execute("UPDATE entities SET latitude=?, longitude=?, coordinate_source=?, location_status=? WHERE entity_id=?",
                                 (lat, lon, src, status, eid))
                st.rerun()
            if clear:
                with db.get_connection() as conn:
                    conn.execute("UPDATE entities SET latitude=NULL, longitude=NULL, geometry_json=NULL, coordinate_source='researcher', "
                                 "location_status='Uncertain' WHERE entity_id=?", (eid,))
                st.rerun()
