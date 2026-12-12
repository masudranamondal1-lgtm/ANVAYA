"""Spatial Analysis → Spatial SQL: read-only queries on the database, with geometry functions, a results table,
the results on a map when they have coordinates, and a CSV download."""
from __future__ import annotations

import io

import pandas as pd
import pydeck as pdk
import streamlit as st

from database import db
from modules import spatial_sql
from utils import i18n

tr = i18n.tr


def render() -> None:
    st.caption(tr("Ask the database directly in SQL. The connection is read-only, so nothing can be changed. "
                  "Geometry functions: {names}.", names=", ".join(spatial_sql.FUNCTIONS)))
    ex = st.selectbox(tr("Start from an example"), list(spatial_sql.EXAMPLES), key="sql_example", index=None,
                      placeholder=tr("Choose an example query"))
    if ex and st.session_state.get("sql_loaded") != ex:
        st.session_state["sql_text"] = spatial_sql.EXAMPLES[ex]
        st.session_state["sql_loaded"] = ex
    sql = st.text_area("SQL", key="sql_text", height=180, placeholder="SELECT canonical_name, latitude, longitude FROM entities WHERE latitude IS NOT NULL")
    with st.expander(tr("Tables and columns")):
        try:
            for table, cols in spatial_sql.schema(db.DB_PATH).items():
                st.markdown(f"**{table}** — {', '.join(cols)}")
        except Exception as exc:
            st.caption(str(exc))
    if st.button(tr("Run query"), type="primary", key="sql_run", icon=":material/play_arrow:"):
        try:
            st.session_state["sql_result"] = spatial_sql.run(db.DB_PATH, sql)
        except ValueError as exc:
            st.session_state.pop("sql_result", None)
            st.error(str(exc))
    res = st.session_state.get("sql_result")
    if not res:
        return
    cols, rows, truncated = res
    frame = pd.DataFrame(rows, columns=cols)
    st.caption(tr("{count} rows", count=len(frame)) + (" · " + tr("only the first {limit} are shown", limit=spatial_sql.MAX_ROWS) if truncated else ""))
    st.dataframe(frame, hide_index=True, width="stretch", height=min(40 + 35 * len(frame), 420))
    buf = io.StringIO()
    frame.to_csv(buf, index=False)
    st.download_button(tr("Download (CSV)"), ("﻿" + buf.getvalue()).encode("utf-8"), file_name="anvaya_query.csv", mime="text/csv",
                       key="sql_csv")
    lat = next((c for c in cols if c.lower() in ("latitude", "lat")), None)
    lon = next((c for c in cols if c.lower() in ("longitude", "lon", "lng")), None)
    if lat and lon:
        pts = frame[[lat, lon] + [c for c in cols if c not in (lat, lon)][:2]].dropna(subset=[lat, lon])
        if len(pts):
            label = next((c for c in cols if c not in (lat, lon)), lat)
            data = [{"lat": float(r[lat]), "lon": float(r[lon]), "name": str(r.get(label, ""))} for r in pts.to_dict("records")]
            deck = pdk.Deck(layers=[pdk.Layer("ScatterplotLayer", data=data, get_position=["lon", "lat"], get_fill_color=[180, 70, 46, 220],
                                              get_radius=150, radius_min_pixels=5, radius_max_pixels=12, pickable=True)],
                            initial_view_state=pdk.ViewState(latitude=sum(d["lat"] for d in data) / len(data),
                                                             longitude=sum(d["lon"] for d in data) / len(data), zoom=8),
                            map_style=None, tooltip={"text": "{name}"})
            st.pydeck_chart(deck, height=360, key="sql_map")
