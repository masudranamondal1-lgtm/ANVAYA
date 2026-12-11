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
from ui import charts, components, deepmap_view, gazetteer_view, layers_view, tokens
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
    map_tab, data_tab, layers_tab, gaz_tab = st.tabs([t("spatial.tab.map"), t("spatial.tab.places"), t("spatial.tab.layers"),
                                                      t("spatial.tab.gazetteers")], key="sp_tabs", on_change="rerun")
    with map_tab:
        built = deepmap_view.render_map(rows, scoped_docs, theme_name)
        shown = built["rows"]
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

    with layers_tab:
        layers_view.render(rows)

    with gaz_tab:
        gazetteer_view.render(rows)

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
