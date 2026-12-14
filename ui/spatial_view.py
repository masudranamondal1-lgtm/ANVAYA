"""Spatial Analysis: places only, as points, lines and areas, with their shapes fetched on request."""
from __future__ import annotations

import html
import json

import pandas as pd
import pydeck as pdk
import streamlit as st

from database import db
from modules import locations, spatial
from modules import figures
from ui import charts, components, deepmap_view, gazetteer_view, layers_view, layout_view, locations_view, sql_view, tokens
from utils import i18n

tr = i18n.tr


COUNTRIES = ["in", "bd", "np", "bt", "mm", "pk", "lk", "gb", "us"]
COUNTRY_LABELS = {"in": "India", "bd": "Bangladesh", "np": "Nepal", "bt": "Bhutan", "mm": "Myanmar", "pk": "Pakistan", "lk": "Sri Lanka",
                 "gb": "United Kingdom", "us": "United States"}


def _rgb(hex_colour: str, alpha: int = 255) -> list[int]:
    h = hex_colour.lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)] + [alpha]


def place_rows(conn, profile_id: int, doc_ids: list[str], include_ids=()) -> list[dict]:
    ph = ", ".join("?" for _ in doc_ids) or "''"
    rows = conn.execute(f"""
        SELECT e.entity_id, e.canonical_name, e.latitude, e.longitude, e.geometry_type, e.geometry_json, e.coordinate_source,
               e.location_status, c.name AS category_name,
               (SELECT COUNT(*) FROM mentions m WHERE m.entity_id = e.entity_id AND m.deleted_at IS NULL AND m.doc_id IN ({ph})) AS mentions
        FROM entities e JOIN entity_categories c ON c.category_id = e.category_id
        WHERE e.profile_id = ? AND e.deleted_at IS NULL
        ORDER BY e.canonical_name""", doc_ids + [profile_id]).fetchall()
    chosen = spatial.chosen_kinds(conn)
    pending = locations.pending_counts(conn)
    out = []
    for r in rows:
        r = dict(r)
        if (not spatial.is_place(r["category_name"]) or not r["mentions"]) and r["entity_id"] not in include_ids:
            continue
        r["kind"] = spatial.effective_kind(r, chosen)
        r["has_point"] = r["latitude"] is not None
        r["has_shape"] = bool(r["geometry_json"])
        r["pending"] = pending.get(r["entity_id"], 0)
        out.append(r)
    extra = locations.secondary_shapes(conn, [r["entity_id"] for r in out])
    for r in out:
        r["extra"] = extra.get(r["entity_id"], [])
    return out


def hidden_places(conn, profile_id: int, doc_ids: list[str], shown: set[str], query: str = "") -> list[dict]:
    """Places and rivers with a location (or a place category) that are NOT on the map, each with the reason."""
    ph = ", ".join("?" for _ in doc_ids) or "''"
    q = (query or "").strip().casefold()
    out = []
    for r in conn.execute(f"""
        SELECT e.entity_id, e.canonical_name, e.latitude, e.geometry_json, e.deleted_at, c.name AS category_name,
               (SELECT COUNT(*) FROM mentions m WHERE m.entity_id=e.entity_id AND m.deleted_at IS NULL AND m.doc_id IN ({ph})) AS here,
               (SELECT COUNT(*) FROM mentions m WHERE m.entity_id=e.entity_id AND m.deleted_at IS NULL) AS everywhere
        FROM entities e JOIN entity_categories c ON c.category_id=e.category_id WHERE e.profile_id=? ORDER BY e.canonical_name""", doc_ids + [profile_id]):
        r = dict(r)
        if r["entity_id"] in shown:
            continue
        located = r["latitude"] is not None or bool(r["geometry_json"])
        placey = spatial.is_place(r["category_name"])
        if not (located or placey) or (q and q not in r["canonical_name"].casefold()):
            continue
        if r["deleted_at"]:
            why = "trash"
        elif not placey:
            why = "category"
        elif not r["here"]:
            why = "marks_elsewhere" if r["everywhere"] else "no_marks"
        else:
            continue
        r["why"] = why
        r["located"] = located
        out.append(r)
    return out[:300]


def hidden_panel(profile_id: int, doc_ids: list[str], shown: set[str]) -> None:
    """Says why a place is missing from the map and lets you bring it back."""
    reasons = {"trash": tr("In the trash"), "category": tr("Its category is not a place or river category"),
               "marks_elsewhere": tr("Not marked in the chosen documents (it is marked in other documents)"),
               "no_marks": tr("Not marked in any document")}
    with st.expander(tr("Places not on the map, and why"), expanded=False):
        q = st.text_input(tr("Find a name"), key="sp_hid_q")
        with db.get_connection() as conn:
            rows = hidden_places(conn, profile_id, doc_ids, shown, q)
        if not rows:
            st.caption(tr("Nothing is hidden."))
            return
        frame = pd.DataFrame([{"pick": False, "id": r["entity_id"], tr("Name"): r["canonical_name"], tr("Category"): r["category_name"],
                               tr("Has a location"): "yes" if r["located"] else "", tr("Why not shown"): reasons[r["why"]]} for r in rows])
        edited = st.data_editor(frame, hide_index=True, width="stretch", key="sp_hid_tbl", disabled=[c for c in frame.columns if c != "pick"],
                                column_config={"pick": st.column_config.CheckboxColumn(tr("Choose")), "id": None})
        chosen = [r["id"] for _i, r in edited.iterrows() if r["pick"]]
        c1, c2 = st.columns(2)
        if c1.button(tr("Show the chosen places on the map (trashed ones are restored)"), disabled=not chosen, key="sp_hid_show"):
            keep = set(st.session_state.get("sp_include", [])) | set(chosen)
            st.session_state["sp_include"] = sorted(keep)
            with db.get_connection() as conn:
                for eid in chosen:
                    db.restore_entity(conn, eid)                 # a trashed place comes back from the trash
            st.rerun()
        if st.session_state.get("sp_include") and c2.button(tr("Forget my additions"), key="sp_hid_clear"):
            st.session_state.pop("sp_include")
            st.rerun()


def _fetch(rows, sources, countries):
    t = i18n.t
    bar = st.progress(0.0, text=t("spatial.fetching"))
    counts = {"candidates": 0, "nothing": 0, "error": 0}
    for i, r in enumerate(rows, 1):
        try:
            with db.get_connection() as conn:
                counts[spatial.fetch_for(conn, r, sources=sources, countries=countries)] += 1
        except Exception:
            counts["error"] += 1
        bar.progress(i / len(rows), text=t("spatial.fetching.n", done=i, total=len(rows)))
    bar.empty()
    st.session_state["spatial_flash"] = t("spatial.fetched", found=i18n.num(counts["candidates"]), nothing=i18n.num(counts["nothing"]),
                                          errors=i18n.num(counts["error"]))


def render(scoped_docs: list, profile_id: int) -> None:
    t = i18n.t
    theme_name = st.session_state.get("theme_mode")
    doc_ids = [d["doc_id"] for d in scoped_docs]
    with db.get_connection() as conn:
        rows = place_rows(conn, profile_id, doc_ids, set(st.session_state.get("sp_include", [])))
    hidden_panel(profile_id, doc_ids, {r["entity_id"] for r in rows})
    if st.session_state.get("spatial_flash"):
        st.success(st.session_state.pop("spatial_flash"))
    if not rows:
        st.info(t("spatial.none"))
        return
    components.metric_row([{"label": t("spatial.m.places"), "value": len(rows)},
                           {"label": t("spatial.m.located"), "value": sum(r["has_point"] or r["has_shape"] for r in rows)},
                           {"label": t("spatial.m.shapes"), "value": sum(r["has_shape"] for r in rows)},
                           {"label": t("spatial.m.missing"), "value": sum(not (r["has_point"] or r["has_shape"]) for r in rows)}], per_row=4)
    waiting = sum(r["pending"] for r in rows)
    review_label = t("spatial.tab.review") + (f" ({i18n.num(waiting)})" if waiting else "")
    map_tab, data_tab, review_tab, layers_tab, gaz_tab, layout_tab, sql_tab = st.tabs(
        [t("spatial.tab.map"), t("spatial.tab.places"), review_label, t("spatial.tab.layers"), t("spatial.tab.gazetteers"),
         i18n.tr("Print layout"), i18n.tr("Spatial SQL")], key="sp_tabs", on_change="rerun")
    with map_tab:
        names = {r["entity_id"]: f"{r['canonical_name']} ({i18n.category(r['category_name'])})" for r in rows}
        pick = st.multiselect(tr("Show only these places (leave empty to show all)"), list(names), format_func=names.get, key="sp_only")
        built = deepmap_view.render_map([r for r in rows if r["entity_id"] in pick] if pick else rows, scoped_docs, theme_name)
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

    with review_tab:
        locations_view.render_review(rows)

    with layout_tab:
        layout_view.render(built)

    with sql_tab:
        sql_view.render()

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
                               "shapes": 1 + len(r["extra"]) if (r["has_point"] or r["has_shape"]) else 0, "waiting": r["pending"],
                               "source": (r["coordinate_source"] or "") if (r["has_point"] or r["has_shape"]) else ""} for r in rows])
        edited = st.data_editor(frame, hide_index=True, width="stretch", key="sp_table", height=min(40 + 35 * len(rows), 520),
                                disabled=["entity_id", "name", "category", "mentions", "status", "shapes", "waiting", "source"],
                                column_order=["fetch", "name", "category", "mentions", "kind", "status", "shapes", "waiting", "source"],
                                column_config={"fetch": st.column_config.CheckboxColumn(t("spatial.col.fetch"), width="small"),
                                               "name": st.column_config.TextColumn(t("ent.col.name")),
                                               "category": st.column_config.TextColumn(t("review.category")),
                                               "mentions": st.column_config.NumberColumn(t("ent.col.mentions"), format="%d", width="small"),
                                               "kind": st.column_config.SelectboxColumn(t("spatial.col.kind"), options=list(kinds.values()), required=True),
                                               "status": st.column_config.TextColumn(t("spatial.col.status")),
                                               "shapes": st.column_config.NumberColumn(i18n.tr("Shapes"), format="%d", width="small"),
                                               "waiting": st.column_config.NumberColumn(i18n.tr("Waiting"), format="%d", width="small",
                                                                                        help=i18n.tr("Candidate locations waiting in Review locations.")),
                                               "source": st.column_config.TextColumn(t("spatial.col.source"), width="large")})
        by_id = {r["entity_id"]: r for r in rows}
        changed = [(rid, back[k]) for rid, k in zip(edited["entity_id"], edited["kind"]) if back[k] != by_id[rid]["kind"]]
        ticked = [by_id[rid] for rid, f in zip(edited["entity_id"], edited["fetch"]) if f]
        o1, o2 = st.columns(2)
        src_opts = {"wikidata": "Wikidata", "osm": "OpenStreetMap"}
        sources = o1.multiselect(i18n.tr("Look in"), list(src_opts), default=list(src_opts), format_func=src_opts.get, key="sp_sources")
        countries = o2.multiselect(i18n.tr("Countries (OpenStreetMap)"), COUNTRIES, default=["in", "bd"], key="sp_countries",
                                   format_func=lambda k: f"{k.upper()} · {i18n.tr(COUNTRY_LABELS[k])}",
                                   help=i18n.tr("Leave empty to search the whole world."))
        b1, b2 = st.columns(2)
        if b1.button(t("spatial.save_kinds", count=i18n.num(len(changed))), disabled=not changed, key="sp_save_kinds"):
            with db.get_connection() as conn:
                for rid, kind in changed:
                    spatial.set_kind(conn, rid, kind)
            st.rerun()
        if b2.button(t("spatial.fetch", count=i18n.num(len(ticked))), type="primary", disabled=not (ticked and sources), key="sp_fetch",
                     help=t("spatial.fetch.help")):
            with db.get_connection() as conn:
                for rid, kind in changed:
                    spatial.set_kind(conn, rid, kind)
            for r in ticked:
                r["kind"] = dict(changed).get(r["entity_id"], r["kind"])
            _fetch(ticked, tuple(sources), tuple(countries))
            st.rerun()
        st.caption(t("spatial.fetch.help"))

        st.subheader(t("spatial.manual"))
        locations_view.render_editor(rows)
