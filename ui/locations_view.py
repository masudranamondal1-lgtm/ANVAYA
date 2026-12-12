"""Spatial Analysis → Review locations, and the location editor in Places and shapes.

Every location found online or in a layer waits here until the researcher decides: approve one as the
place's main shape, approve others as additional shapes with a role, reject, or separate a namesake
into a new place with the mentions that belong to it.
"""
from __future__ import annotations

import html
import json

import pandas as pd
import pydeck as pdk
import streamlit as st

from database import db
from modules import locations, spatial
from ui import tokens
from utils import i18n

tr = i18n.tr

PALETTE = ["#B4462E", "#2F6F9F", "#5E7F3A", "#8C4A6B", "#A06B12", "#3E7A72", "#6B4FA0", "#7A5C3A"]
ROLE_LABELS = {"settlement": "Settlement", "administrative": "Administrative area", "water": "River or water body",
               "landscape": "Forest, wetland or landscape", "route": "Road or route", "site": "Site or building",
               "historical": "Historical extent", "other": "Other"}
SOURCE_TITLES = {"wikidata": "Wikidata", "osm": "OpenStreetMap", "whg": "World Historical Gazetteer", "layer": "Layer",
                 "manual": "Researcher", "import": "Import"}
TYPE_LABELS = {"Point": "Point", "MultiPoint": "Points", "LineString": "Line", "MultiLineString": "Lines", "Polygon": "Area",
               "MultiPolygon": "Areas"}
CERTAINTY_KEYS = locations.CERTAINTY
CONVERT_LABELS = {"point": "Use its centre as a point", "bbox": "Use its bounding box as an area",
                  "part": "Keep one part of a multi-part shape", "edit": "Edit the coordinates"}
ADD_LABELS = {"point": "A point", "circle": "An approximate area round a point", "text": "Paste GeoJSON, WKT or 'latitude, longitude'"}


def role_label(k: str) -> str:
    return tr(ROLE_LABELS.get(k, "Other"))


def type_label(k: str) -> str:
    return tr(TYPE_LABELS.get(k, k))


def _rgb(hex_colour: str, alpha: int = 255) -> list[int]:
    h = hex_colour.lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)] + [alpha]


def _deck_layers(items: list[dict]) -> list:
    """Point, line and area layers for (geometry, colour, label) items."""
    pts, lines, areas = [], [], []
    for it in items:
        if it.get("ring"):
            continue
        g, colour, alpha = it["geometry"], it["colour"], it.get("alpha", 230)
        info = {"name": it["label"], "category": it.get("kind", ""), "detail": it.get("detail", "")}
        for part in locations.parts(g):
            if part["type"] == "Point":
                pts.append({**info, "lon": part["coordinates"][0], "lat": part["coordinates"][1], "color": _rgb(colour, alpha)})
            elif part["type"] == "LineString":
                lines.append({**info, "path": part["coordinates"], "color": _rgb(colour, alpha)})
            elif part["type"] == "Polygon":
                areas.append({**info, "polygon": part["coordinates"], "fill": _rgb(colour, 45), "line": _rgb(colour, alpha)})
    labels = [{"lon": it["anchor"][1], "lat": it["anchor"][0], "text": it["number"]} for it in items if it.get("number") and it.get("anchor")]
    rings = [{"lon": it["geometry"]["coordinates"][0], "lat": it["geometry"]["coordinates"][1]} for it in items if it.get("ring")]
    out = []
    if areas:
        out.append(pdk.Layer("PolygonLayer", id="loc_areas", data=areas, get_polygon="polygon", get_fill_color="fill", get_line_color="line",
                             line_width_min_pixels=2, pickable=True))
    if lines:
        out.append(pdk.Layer("PathLayer", id="loc_lines", data=lines, get_path="path", get_color="color", width_min_pixels=3, pickable=True))
    if rings:
        out.append(pdk.Layer("ScatterplotLayer", id="loc_centre", data=rings, get_position=["lon", "lat"], filled=False, stroked=True,
                             get_line_color=[30, 30, 30, 220], line_width_min_pixels=2.5, get_radius=400, radius_min_pixels=9,
                             radius_max_pixels=16))
    if pts:
        out.append(pdk.Layer("ScatterplotLayer", id="loc_points", data=pts, get_position=["lon", "lat"], get_fill_color="color",
                             get_radius=200, radius_min_pixels=6, radius_max_pixels=14, stroked=True, get_line_color=[255, 255, 255],
                             line_width_min_pixels=1, pickable=True))
    if labels:
        out.append(pdk.Layer("TextLayer", id="loc_numbers", data=labels, get_position=["lon", "lat"], get_text="text", get_size=15,
                             get_color=[20, 20, 20, 255], get_pixel_offset=[12, -12], font_weight=700,
                             outline_width=3, outline_color=[255, 255, 255, 230], font_settings={"sdf": True}))
    return out


def _view(items: list[dict]):
    lats, lons = [], []
    for it in items:
        for p in locations._positions(it["geometry"]["coordinates"]):
            lons.append(p[0]); lats.append(p[1])
    if not lats:
        return pdk.ViewState(latitude=22.9, longitude=88.6, zoom=6)
    span = max(max(lats) - min(lats), max(lons) - min(lons), 0.02)
    zoom = max(1, min(12, int(8.5 - __import__("math").log2(span))))
    return pdk.ViewState(latitude=(min(lats) + max(lats)) / 2, longitude=(min(lons) + max(lons)) / 2, zoom=zoom)


def _mini_map(items: list[dict], key: str, theme_name) -> None:
    dark = tokens.tokens(theme_name)["base"] == "dark"
    deck = pdk.Deck(layers=_deck_layers(items), initial_view_state=_view(items),
                    map_style=pdk.map_styles.CARTO_DARK if dark else pdk.map_styles.CARTO_LIGHT,
                    tooltip={"html": "<b>{name}</b><br/>{category}<br/>{detail}", "style": {"fontFamily": "Noto Serif Bengali, Inter, sans-serif"}})
    st.pydeck_chart(deck, height=360, key=key)


def _place_summary(conn, eid: str) -> str:
    shapes = locations.geometries(conn, eid)
    if not shapes:
        return tr("No approved location yet.")
    return " · ".join(f"{'★ ' if g['is_primary'] else ''}{type_label(g['geometry_type'])} — {role_label(g['role'])}" for g in shapes)


# ------------------------------------------------------------------ Review locations

ACTIONS = ("wait", "main", "extra", "reject", "separate")
ACTION_LABELS = {"wait": "Decide later", "main": "Approve as main location", "extra": "Approve as an additional shape",
                 "reject": "Reject", "separate": "A different place: separate it"}


def apply_decisions(conn, decisions, *, sep_name: str = "", sep_mentions=()) -> dict:
    """(candidate_id, action, role) rows from the review table; the main location first so additional shapes stay additional."""
    done = {"main": 0, "extra": 0, "reject": 0, "separate": 0}
    for cid, action, role in sorted(decisions, key=lambda d: d[1] != "main"):
        if action == "main":
            locations.approve(conn, cid, role=role, primary=True)
        elif action == "extra":
            locations.approve(conn, cid, role=role)
        elif action == "reject":
            locations.reject(conn, cid)
        elif action == "separate":
            locations.separate(conn, cid, name=sep_name, mention_ids=list(sep_mentions), role=role)
        else:
            continue
        done[action] += 1
    return done


def render_review(rows: list[dict]) -> None:
    theme_name = st.session_state.get("theme_mode")
    by_id = {r["entity_id"]: r for r in rows}
    with db.get_connection() as conn:
        counts = {k: v for k, v in locations.pending_counts(conn).items() if k in by_id}
        singles = [c for c in locations.single_matches(conn) if c["entity_id"] in by_id]
    if st.session_state.get("loc_flash"):
        st.success(st.session_state.pop("loc_flash"))
    st.caption(tr("Locations found online or in your layers wait here. Nothing becomes a place's location until you approve it. "
                  "Compare namesakes on the map: the distance to the text's other places helps tell them apart."))
    if not counts:
        st.info(tr("Nothing is waiting. Find locations in the Places and shapes tab."))
        return
    if singles:
        with st.expander(tr("Approve single matches ({count})", count=len(singles))):
            st.caption(tr("Places with exactly one candidate whose name matches and no approved location yet. Check the list first."))
            st.dataframe(pd.DataFrame([{tr("Place"): by_id[c["entity_id"]]["canonical_name"], tr("Found"): c["label"],
                                        tr("Type"): c["place_type"], tr("Where"): c["admin"] or c["country"],
                                        tr("Shape"): type_label(c["geometry_type"])} for c in singles]), hide_index=True, width="stretch")
            if st.button(tr("Approve these {count} as main locations", count=len(singles)), key="loc_bulk"):
                with db.get_connection() as conn:
                    for c in singles:
                        locations.approve(conn, c["candidate_id"], primary=True)
                st.session_state["loc_flash"] = tr("Approved {count} locations.", count=len(singles))
                st.rerun()

    ordered = sorted(counts, key=lambda k: (-by_id[k]["mentions"], by_id[k]["canonical_name"]))
    eid = st.selectbox(tr("Place"), ordered, key="loc_place",
                       format_func=lambda k: f"{by_id[k]['canonical_name']} · {i18n.category(by_id[k]['category_name'])} "
                                             f"({tr('{count} waiting', count=counts[k])})")
    r = by_id[eid]
    with db.get_connection() as conn:
        cands = locations.candidates(conn, eid)
        approved = locations.geometries(conn, eid)
        centre = locations.context_centre(conn, eid)
        summary = _place_summary(conn, eid)
    chosen_kind = r["kind"]
    st.markdown(f"**{html.escape(r['canonical_name'])}** · {html.escape(i18n.category(r['category_name']))} · "
                f"{tr('Shape type')}: {html.escape(i18n.t('spatial.as.' + chosen_kind))}  \n{html.escape(summary)}")

    items = [{"geometry": g["geometry"], "colour": "#7B7B7B", "alpha": 150, "label": r["canonical_name"],
              "kind": tr("Approved"), "detail": role_label(g["role"])} for g in approved]
    for i, c in enumerate(cands):
        items.append({"geometry": c["geometry"], "colour": PALETTE[i % len(PALETTE)], "label": f"{i + 1}. {c['label']}",
                      "kind": SOURCE_TITLES.get(c["source"], c["source"]), "detail": c["place_type"] or "",
                      "number": str(i + 1), "anchor": locations.representative_point(c["geometry"])})
    if centre:
        items.append({"geometry": locations.point(*centre), "ring": True, "label": tr("Middle of the text's other places")})
    _mini_map(items, f"loc_map_{eid}", theme_name)
    st.caption(tr("Numbers on the map match the rows. Grey: approved shapes. Dark ring: the middle of the text's other located places."))

    frame = pd.DataFrame([{"candidate_id": c["candidate_id"], "n": i + 1, "action": tr(ACTION_LABELS["wait"]),
                           "role": role_label(locations.guess_role(c["place_type"] or "", locations.kind_of(c["geometry_type"]), r["category_name"])),
                           "label": c["label"], "type": c["place_type"], "where": c["admin"] or c["country"],
                           "shape": type_label(c["geometry_type"]), "source": SOURCE_TITLES.get(c["source"], c["source"]),
                           "id": c["source_id"] or "", "score": c["score"] or 0, "note": c["description"]} for i, c in enumerate(cands)])
    action_back = {tr(v): k for k, v in ACTION_LABELS.items()}
    role_back = {role_label(k): k for k in locations.ROLES}
    edited = st.data_editor(frame, hide_index=True, width="stretch", key=f"loc_table_{eid}", height=min(38 + 35 * len(cands), 460),
                            disabled=["candidate_id", "n", "label", "type", "where", "shape", "source", "id", "score", "note"],
                            column_order=["n", "action", "role", "label", "type", "where", "shape", "source", "id", "score", "note"],
                            column_config={"n": st.column_config.NumberColumn("#", width="small"),
                                           "action": st.column_config.SelectboxColumn(tr("Decision"), options=list(action_back), required=True, width="medium"),
                                           "role": st.column_config.SelectboxColumn(tr("Role"), options=list(role_back), required=True),
                                           "label": st.column_config.TextColumn(tr("Found")),
                                           "type": st.column_config.TextColumn(tr("Type")),
                                           "where": st.column_config.TextColumn(tr("Where")),
                                           "shape": st.column_config.TextColumn(tr("Shape"), width="small"),
                                           "source": st.column_config.TextColumn(tr("Source")),
                                           "id": st.column_config.TextColumn(tr("Identifier")),
                                           "score": st.column_config.NumberColumn(tr("Match"), format="%.0f", width="small",
                                                                                  help=tr("Higher: same name, near the text's other places, the chosen shape type, a chosen country.")),
                                           "note": st.column_config.TextColumn(tr("Details"), width="large")})
    decisions = [(int(cid), action_back[a], role_back[ro]) for cid, a, ro in zip(edited["candidate_id"], edited["action"], edited["role"])
                 if action_back[a] != "wait"]
    mains = [d for d in decisions if d[1] == "main"]
    seps = [d for d in decisions if d[1] == "separate"]
    if len(mains) > 1:
        st.warning(tr("Only one candidate can be the main location. The others can be additional shapes."))
    if len(seps) > 1:
        st.warning(tr("Separate one candidate at a time."))
    sep_name, sep_mentions = "", []
    if len(seps) == 1:
        cand = next(c for c in cands if c["candidate_id"] == seps[0][0])
        st.markdown(f"**{tr('Separate into a new place')}**")
        st.caption(tr("Create a new place with this location (same category) and move to it the mentions that mean this one."))
        sep_name = st.text_input(tr("Name of the new place"), value=f"{r['canonical_name']} ({cand['label']})" if cand["label"] and cand["label"] != r["canonical_name"] else r["canonical_name"],
                                 key=f"loc_sep_name_{eid}")
        with db.get_connection() as conn:
            ments = conn.execute("""SELECT m.mention_id, m.doc_id, p.sequence, p.plain_text, m.char_start, m.char_end FROM mentions m
                                    JOIN passages p ON p.passage_id = m.passage_id WHERE m.entity_id = ? AND m.deleted_at IS NULL
                                    ORDER BY m.doc_id, p.sequence LIMIT 300""", (eid,)).fetchall()
        def _snip(m):
            s, e = m["char_start"] or 0, m["char_end"] or 0
            text = m["plain_text"] or ""
            return f"{m['doc_id']} ¶{m['sequence']}: …{text[max(0, s - 40):s]}【{text[s:e]}】{text[e:e + 40]}…"
        opts = {m["mention_id"]: _snip(m) for m in ments}
        sep_mentions = st.multiselect(tr("Mentions that belong to the new place"), list(opts), format_func=lambda k: opts[k],
                                      key=f"loc_sep_m_{eid}", placeholder=tr("Choose passages"))
    ok = decisions and len(mains) <= 1 and len(seps) <= 1 and (not seps or sep_name.strip())
    if st.button(tr("Apply decisions ({count})", count=len(decisions)), type="primary", disabled=not ok, key=f"loc_apply_{eid}"):
        with db.get_connection() as conn:
            done = apply_decisions(conn, decisions, sep_name=sep_name, sep_mentions=sep_mentions)
        st.session_state["loc_flash"] = tr("Approved {main} main and {extra} additional shapes; rejected {reject}; separated {separate}.",
                                           main=done["main"], extra=done["extra"], reject=done["reject"], separate=done["separate"])
        st.rerun()


# ------------------------------------------------------------------ Edit a place's locations

def render_editor(rows: list[dict]) -> None:
    theme_name = st.session_state.get("theme_mode")
    by_id = {r["entity_id"]: r for r in rows}
    eid = st.selectbox(tr("Place"), list(by_id), key="loc_edit_place",
                       format_func=lambda k: f"{by_id[k]['canonical_name']} · {i18n.category(by_id[k]['category_name'])}")
    r = by_id[eid]
    with db.get_connection() as conn:
        shapes = locations.geometries(conn, eid)
    if shapes:
        items = [{"geometry": g["geometry"], "colour": PALETTE[i % len(PALETTE)], "label": f"{i + 1}. {r['canonical_name']}",
                  "kind": role_label(g["role"]), "detail": type_label(g["geometry_type"]), "number": str(i + 1),
                  "anchor": locations.representative_point(g["geometry"])} for i, g in enumerate(shapes)]
        _mini_map(items, f"loc_edit_map_{eid}", theme_name)
        role_back = {role_label(k): k for k in locations.ROLES}
        cert_back = {i18n.t("dm.certainty." + k): k for k in CERTAINTY_KEYS}
        frame = pd.DataFrame([{"geometry_id": g["geometry_id"], "n": i + 1, "primary": bool(g["is_primary"]), "role": role_label(g["role"]),
                               "shape": type_label(g["geometry_type"]), "certainty": i18n.t("dm.certainty." + (g["certainty"] or "Uncertain")),
                               "from": g["valid_from"] or "", "to": g["valid_to"] or "", "source": g["source"] or "", "remove": False}
                              for i, g in enumerate(shapes)])
        edited = st.data_editor(frame, hide_index=True, width="stretch", key=f"loc_edit_table_{eid}",
                                disabled=["geometry_id", "n", "shape", "source"],
                                column_order=["n", "primary", "role", "shape", "certainty", "from", "to", "source", "remove"],
                                column_config={"n": st.column_config.NumberColumn("#", width="small"),
                                               "primary": st.column_config.CheckboxColumn(tr("Main"), width="small"),
                                               "role": st.column_config.SelectboxColumn(tr("Role"), options=list(role_back), required=True),
                                               "shape": st.column_config.TextColumn(tr("Shape"), width="small"),
                                               "certainty": st.column_config.SelectboxColumn(i18n.t("spatial.certainty"), options=list(cert_back), required=True),
                                               "from": st.column_config.TextColumn(tr("From (year)"), width="small"),
                                               "to": st.column_config.TextColumn(tr("To (year)"), width="small"),
                                               "source": st.column_config.TextColumn(tr("Source"), width="medium"),
                                               "remove": st.column_config.CheckboxColumn(tr("Remove"), width="small")})
        mains = [int(g) for g, p in zip(edited["geometry_id"], edited["primary"]) if p]
        if len(mains) > 1:
            st.warning(tr("Tick one main location."))
        if st.button(tr("Save changes"), key=f"loc_edit_save_{eid}", disabled=len(mains) > 1):
            with db.get_connection() as conn:
                for row in edited.to_dict("records"):
                    gid = int(row["geometry_id"])
                    if row["remove"]:
                        locations.delete_geometry(conn, gid)
                        continue
                    old = next(g for g in shapes if g["geometry_id"] == gid)
                    fields = {}
                    if role_back[row["role"]] != old["role"]:
                        fields["role"] = role_back[row["role"]]
                    if cert_back[row["certainty"]] != (old["certainty"] or "Uncertain"):
                        fields["certainty"] = cert_back[row["certainty"]]
                    for k, col in (("valid_from", "from"), ("valid_to", "to")):
                        if (row[col] or "") != (old[k] or ""):
                            fields[k] = (row[col] or "").strip()
                    if fields:
                        locations.update_geometry(conn, gid, **fields)
                if mains and not any(g["geometry_id"] == mains[0] and g["is_primary"] for g in shapes):
                    locations.set_primary(conn, mains[0])
            st.rerun()
        with st.popover(tr("Change a shape"), icon=":material/edit:"):
            pick = st.selectbox(tr("Shape"), [g["geometry_id"] for g in shapes], key=f"loc_conv_pick_{eid}",
                                format_func=lambda k: next(f"{i + 1}. {type_label(g['geometry_type'])} — {role_label(g['role'])}"
                                                           for i, g in enumerate(shapes) if g["geometry_id"] == k))
            g = next(x for x in shapes if x["geometry_id"] == pick)
            how = st.radio(tr("Change"), ["point", "bbox", "part", "edit"], key=f"loc_conv_how_{eid}",
                           format_func=lambda k: tr(CONVERT_LABELS[k]))
            part_no, text = 1, ""
            if how == "part":
                n_parts = len(locations.parts(g["geometry"]))
                part_no = st.number_input(tr("Part"), 1, max(n_parts, 1), 1, key=f"loc_conv_part_{eid}")
            if how == "edit":
                text = st.text_area(tr("GeoJSON or WKT"), value=json.dumps(g["geometry"]), height=160, key=f"loc_conv_text_{eid}_{pick}")
            as_new = st.checkbox(tr("Keep the original and add the result as a new shape"), value=how in ("point", "bbox"), key=f"loc_conv_new_{eid}")
            if st.button(tr("Apply"), key=f"loc_conv_apply_{eid}"):
                try:
                    if how == "point":
                        lat, lon = locations.representative_point(g["geometry"])
                        new = locations.point(lat, lon)
                    elif how == "bbox":
                        new = locations.bbox_area(g["geometry"])
                    elif how == "part":
                        new = locations.parts(g["geometry"])[int(part_no) - 1]
                    else:
                        new = locations.parse_text(text)
                    with db.get_connection() as conn:
                        if as_new:
                            locations.add_geometry(conn, eid, new, role=g["role"], source=f"derived from {g['source'] or 'shape'}",
                                                   certainty="Approximate" if how in ("point", "bbox") else g["certainty"] or "Uncertain")
                        else:
                            locations.update_geometry(conn, pick, geometry=new)
                    st.rerun()
                except (ValueError, IndexError, TypeError) as exc:
                    st.error(str(exc))
    else:
        st.info(tr("No approved location yet."))

    with st.expander(tr("Add a location by hand"), expanded=not shapes):
        how = st.radio(tr("How"), ["point", "circle", "text"], horizontal=True, key=f"loc_add_how_{eid}",
                       format_func=lambda k: tr(ADD_LABELS[k]))
        with st.form(f"loc_add_form_{eid}"):
            lat = lon = radius = None
            text = ""
            if how in ("point", "circle"):
                c1, c2, c3 = st.columns(3)
                lat = c1.number_input(i18n.t("spatial.lat"), -90.0, 90.0, float(r["latitude"] or 0.0), format="%.6f")
                lon = c2.number_input(i18n.t("spatial.lon"), -180.0, 180.0, float(r["longitude"] or 0.0), format="%.6f")
                if how == "circle":
                    radius = c3.number_input(tr("Radius (km)"), 0.1, 500.0, 2.0, step=0.5)
            else:
                text = st.text_area(tr("GeoJSON or WKT"), height=140, placeholder='{"type": "LineString", "coordinates": [[88.9, 22.6], [88.8, 22.9]]}')
            c1, c2, c3 = st.columns(3)
            role = c1.selectbox(tr("Role"), locations.ROLES, format_func=role_label,
                                index=locations.ROLES.index(locations.guess_role("", r["kind"], r["category_name"])))
            cert = c2.selectbox(i18n.t("spatial.certainty"), CERTAINTY_KEYS, index=CERTAINTY_KEYS.index("Certain" if how == "point" else "Approximate"),
                                format_func=lambda k: i18n.t("dm.certainty." + k))
            primary = c3.checkbox(tr("Main location"), value=not shapes)
            d1, d2, d3 = st.columns(3)
            vf = d1.text_input(tr("From (year)"))
            vt = d2.text_input(tr("To (year)"))
            src = d3.text_input(tr("Source"), value=tr("Researcher"))
            if st.form_submit_button(tr("Add location"), type="primary"):
                try:
                    if how == "point":
                        geom = locations.point(lat, lon)
                    elif how == "circle":
                        geom = locations.circle(lat, lon, radius)
                    else:
                        geom = locations.parse_text(text)
                    with db.get_connection() as conn:
                        locations.add_geometry(conn, eid, geom, role=role, source=src or "Researcher", certainty=cert,
                                               valid_from=vf.strip() or None, valid_to=vt.strip() or None, primary=primary)
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
