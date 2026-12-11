"""Entity Catalogue → Place data: match places and rivers to Wikidata and store their data locally."""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

from database import db, entity_ops as ops
from modules import place_data
from utils import i18n

STATE = "place_data_candidates"


def _links(d):
    out = [f"[Wikidata {d['qid']}]({d['uri']})"]
    if d.get("wikipedia_bn"):
        out.append(f"[বাংলা উইকিপিডিয়া](https://bn.wikipedia.org/wiki/{d['wikipedia_bn'].replace(' ', '_')})")
    if d.get("wikipedia_en"):
        out.append(f"[English Wikipedia](https://en.wikipedia.org/wiki/{d['wikipedia_en'].replace(' ', '_')})")
    if d.get("geonames_id"):
        out.append(f"[GeoNames {d['geonames_id']}](https://www.geonames.org/{d['geonames_id']})")
    if d.get("osm_relation"):
        out.append(f"[OpenStreetMap](https://www.openstreetmap.org/relation/{d['osm_relation']})")
    return " · ".join(out)


def render_record(d: dict) -> None:
    """Show a stored or fetched place record."""
    st.markdown(f"**{html.escape(d.get('label_bn') or d.get('label_en') or d['qid'])}**"
                + (f" / {html.escape(d['label_en'])}" if d.get("label_en") and d.get("label_bn") else ""))
    rows = []
    if d.get("types"):
        rows.append(("Type", ", ".join(t["label"] for t in d["types"])))
    if d.get("admin_chain"):
        rows.append(("Administrative location", " › ".join(c["label"] for c in d["admin_chain"])))
    if d.get("country"):
        rows.append(("Country", ", ".join(c["label"] for c in d["country"])))
    if d.get("latitude") is not None:
        rows.append(("Coordinates", f"{d['latitude']:.5f}, {d['longitude']:.5f}"))
    if d.get("population"):
        rows.append(("Population (Wikidata)", f"{d['population']:,}"))
    names = [n for n in [*d.get("aliases_bn", []), *d.get("aliases_en", [])] if n]
    if names:
        rows.append(("Other names", ", ".join(names)))
    if d.get("description_bn") or d.get("description_en"):
        rows.append(("Description", d.get("description_bn") or d.get("description_en")))
    if d.get("retrieved_at"):
        rows.append(("Retrieved", d["retrieved_at"][:16]))
    if rows:
        st.dataframe(pd.DataFrame(rows, columns=["", "value"]), hide_index=True, width="stretch")
    st.markdown(_links(d))
    if d.get("latitude") is not None:
        st.map(pd.DataFrame([{"lat": d["latitude"], "lon": d["longitude"]}]), latitude="lat", longitude="lon", zoom=8, height=220)


def render(profile_id: int) -> None:
    st.caption(i18n.tr('Match your places and rivers to Wikidata and keep their data here: coordinates, administrative location (block › district › state), type, other names, population, GeoNames and Wikipedia links. Only entity names are sent as search words. Every match is confirmed by you; a dated copy of the data is stored.'))
    with db.get_connection() as conn:
        rows = ops.place_entities(conn, profile_id)
    if not rows:
        st.info(i18n.tr('No entities in place-type categories yet (Place, River or hydrological feature, or their sub-categories).'))
        return
    frame = pd.DataFrame([{"entity": r["canonical_name"], "id": r["entity_id"], "category": r["category_name"], "mentions": r["mentions"],
                           "wikidata": r["wikidata_id"] or "", "data": (r["data_retrieved"] or "")[:10],
                           "coordinates": "✓" if r["latitude"] is not None else ""} for r in rows])
    m1, m2, m3 = st.columns(3)
    m1.metric(i18n.tr('Place entities'), len(rows))
    m2.metric(i18n.tr('With Wikidata data'), sum(1 for r in rows if r["data_retrieved"]))
    m3.metric(i18n.tr('With coordinates'), sum(1 for r in rows if r["latitude"] is not None))
    st.dataframe(frame, hide_index=True, width="stretch", height=230)

    o1, o2, o3 = st.columns(3)
    set_coords = o1.checkbox(i18n.tr('Set coordinates from Wikidata'), value=True, key="pd_opt_coords")
    add_names = o2.checkbox(i18n.tr('Add Wikidata names as aliases'), value=True, key="pd_opt_names",
                            help=i18n.tr('Bengali and English labels and aliases become alternative names, so recognition finds them too.'))
    fill_desc = o3.checkbox(i18n.tr('Fill empty descriptions'), value=True, key="pd_opt_desc")
    options = dict(set_coordinates=set_coords, add_names=add_names, fill_description=fill_desc)

    with_id = [r for r in rows if r["wikidata_id"] and not r["data_retrieved"]]
    if with_id:
        st.markdown(i18n.tr('**{n_with_id} entit{v3} a Wikidata id but no stored data** (for example created from the Wikidata lexicon).', n_with_id=len(with_id), v3='y has' if len(with_id) == 1 else 'ies have'))
        if st.button(i18n.tr('Fetch data for these {n_with_id}', n_with_id=len(with_id)), key="pd_fetch_known"):
            _fetch_known(with_id, options)

    st.markdown(i18n.tr('#### Find matches'))
    unmatched = [r for r in rows if not r["wikidata_id"]]
    by_id = {r["entity_id"]: r for r in rows}
    pick = st.multiselect(i18n.tr('Entities to look up (most mentioned first)'), [r["entity_id"] for r in rows],
                          default=[r["entity_id"] for r in unmatched[:10]], key="pd_pick",
                          format_func=lambda x: f"{by_id[x]['canonical_name']} ({by_id[x]['mentions']}×)")
    if st.button(i18n.tr('Search Wikidata for {n_pick} place(s)', n_pick=len(pick)), type="primary", disabled=not pick, key="pd_search"):
        found, errors = {}, []
        bar = st.progress(0.0)
        for i, eid in enumerate(pick):
            try:
                found[eid] = place_data.search(by_id[eid]["canonical_name"])
            except place_data.PlaceDataError as exc:
                errors.append(f"{by_id[eid]['canonical_name']}: {exc}")
                break
            bar.progress((i + 1) / len(pick))
        bar.empty()
        st.session_state[STATE] = found
        for e in errors:
            st.error(e)
    found = st.session_state.get(STATE) or {}
    if found:
        st.caption(i18n.tr("Choose the right item for each place, or 'none of these'. Candidates with coordinates in India or Bangladesh are listed first."))
        choices = {}
        for eid, cands in found.items():
            if eid not in by_id:
                continue
            with st.container(border=True):
                st.markdown(i18n.tr('**{v1}** · {category_name} · {mentions} mention(s)', v1=html.escape(by_id[eid]['canonical_name']), category_name=by_id[eid]['category_name'], mentions=by_id[eid]['mentions']))
                opts = ["none"] + [c["qid"] for c in cands]
                labels = {c["qid"]: f"{c.get('label_bn') or c.get('label_en')} ({c['qid']}) — {place_data.describe(c)}" for c in cands}
                default = 1 if cands and cands[0]["score"] >= 4 else 0
                sel = st.radio(i18n.tr('Match'), opts, index=default, key=f"pd_sel_{eid}", label_visibility="collapsed",
                               format_func=lambda q: "None of these" if q == "none" else labels[q])
                manual = st.text_input(i18n.tr('…or type a Wikidata id (Q…)'), key=f"pd_manual_{eid}", placeholder="Q12345")
                choices[eid] = manual.strip().upper() if manual.strip() else (None if sel == "none" else sel)
        chosen = {k: v for k, v in choices.items() if v}
        if st.button(i18n.tr('Save {n_chosen} match(es) and fetch their data', n_chosen=len(chosen)), type="primary", disabled=not chosen, key="pd_save"):
            saved, failed = 0, []
            bar = st.progress(0.0)
            for i, (eid, qid) in enumerate(chosen.items()):
                try:
                    data = place_data.fetch(qid)
                    with db.get_connection() as conn:
                        ops.save_place_data(conn, eid, data, **options)
                    saved += 1
                except place_data.PlaceDataError as exc:
                    failed.append(f"{by_id[eid]['canonical_name']}: {exc}")
                bar.progress((i + 1) / len(chosen))
            bar.empty()
            st.session_state[STATE] = None
            st.session_state["pd_flash"] = f"Saved Wikidata data for {saved} place(s)." + (" Not saved: " + "; ".join(failed) if failed else "")
            st.rerun()
    if st.session_state.get("pd_flash"):
        st.success(st.session_state.pop("pd_flash"))

    st.markdown(i18n.tr('#### Stored data'))
    have = [r for r in rows if r["data_retrieved"]]
    if not have:
        st.caption(i18n.tr('Nothing stored yet.'))
        return
    hid = {r["entity_id"]: r for r in have}
    eid = st.selectbox(i18n.tr('Place'), list(hid), key="pd_show", format_func=lambda x: hid[x]["canonical_name"])
    with db.get_connection() as conn:
        rec = ops.get_external_data(conn, eid)
    if rec:
        render_record(rec)
        c1, c2 = st.columns(2)
        if c1.button(i18n.tr('Refresh from Wikidata'), key=f"pd_refresh_{eid}"):
            try:
                data = place_data.fetch(rec["qid"])
                with db.get_connection() as conn:
                    ops.save_place_data(conn, eid, data, **options)
                st.rerun()
            except place_data.PlaceDataError as exc:
                st.error(str(exc))
        if c2.button(i18n.tr('Remove stored data (keeps names and coordinates)'), key=f"pd_clear_{eid}"):
            with db.get_connection() as conn:
                ops.clear_place_data(conn, eid)
            st.rerun()


def _fetch_known(rows, options):
    saved, failed = 0, []
    bar = st.progress(0.0)
    for i, r in enumerate(rows):
        try:
            data = place_data.fetch(r["wikidata_id"])
            with db.get_connection() as conn:
                ops.save_place_data(conn, r["entity_id"], data, **options)
            saved += 1
        except place_data.PlaceDataError as exc:
            failed.append(f"{r['canonical_name']}: {exc}")
            if "reached" in str(exc):
                break
        bar.progress((i + 1) / len(rows))
    st.session_state["pd_flash"] = f"Fetched data for {saved} place(s)." + (" Problems: " + "; ".join(failed) if failed else "")
    st.rerun()
