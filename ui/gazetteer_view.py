"""Gazetteers tab (WHG matching, IDs from Wikidata) and the online sources for layers (OpenStreetMap, geoBoundaries,
Natural Earth). Nothing is sent until the researcher clicks; nothing is saved until the researcher chooses."""
from __future__ import annotations

import html
import json
import math

import streamlit as st

from database import db, entity_ops
from modules import gazetteers as gz, layers as layer_store
from ui import nav
from utils import i18n

PER_PAGE = 8
KEEP_LANGS = ("bn", "en", "")


def _err(exc) -> str:
    t = i18n.t
    code = str(exc)
    key = f"src.err.{code}" if code in ("whg_token", "whg_unauthorised", "whg_unavailable", "whg_not_found", "whg_restricted",
                                         "osm_area_too_large", "osm_busy", "osm_nothing", "gb_no_file") else "src.err.other"
    return t(key, detail=code)


def _km(a, b) -> float:
    (lon1, lat1), (lon2, lat2) = a, b
    p = math.pi / 180
    h = math.sin((lat2 - lat1) * p / 2) ** 2 + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def _anchor(r):
    from ui.deepmap_view import _anchor as anchor
    return anchor(r)


# ------------------------------------------------------------------ WHG

def _whg(rows):
    t = i18n.t
    token = st.session_state.get("whg_token", "")
    st.markdown(f"#### {t('gz.whg')}")
    st.caption(t("gz.whg.about"))
    if not token:
        st.info(t("gz.whg.no_token"))
        nav.link("settings", t("gz.whg.settings"), ":material/key:")
        return
    with db.get_connection() as conn:
        linked = {r[0] for r in conn.execute("""SELECT ei.entity_id FROM entity_identifiers ei JOIN external_authorities ea
                                               ON ea.authority_id = ei.authority_id WHERE ea.namespace = 'whg'""")}
    by_id = {r["entity_id"]: r for r in rows}
    unlinked = [r["entity_id"] for r in sorted(rows, key=lambda r: -r["mentions"]) if r["entity_id"] not in linked]
    c1, c2, c3 = st.columns([3, 2, 2], vertical_alignment="bottom")
    chosen = c1.multiselect(t("gz.places"), list(by_id), default=unlinked[:15], key="gz_whg_places",
                            format_func=lambda k: by_id[k]["canonical_name"] + (" ✓" if k in linked else ""))
    countries = c2.multiselect(t("gz.countries"), ["IN", "BD", "NP", "MM", "BT", "PK", "LK", "GB"], default=["IN", "BD"], key="gz_whg_cc")
    radius = c3.slider(t("gz.radius"), 0, 100, 30, 5, key="gz_whg_radius", help=t("gz.radius.help"))
    p1, p2, p3 = st.columns([1, 1, 2], vertical_alignment="bottom")
    use_period = p1.toggle(t("gz.period"), key="gz_whg_period", help=t("gz.period.help"))
    start = p2.number_input(t("gz.start"), -3000, 2100, 1800, key="gz_whg_start", disabled=not use_period)
    end = p3.number_input(t("gz.end"), -3000, 2100, 1950, key="gz_whg_end", disabled=not use_period)
    st.caption(t("gz.whg.sent"))
    if st.button(t("gz.whg.go", count=i18n.num(len(chosen))), type="primary", disabled=not chosen, key="gz_whg_go"):
        queries, keys = {}, {}
        for i, eid in enumerate(chosen):
            r = by_id[eid]
            a = _anchor(r)
            q = gz.whg_query(r["canonical_name"], countries=countries or None,
                             lat=a[1] if (a and radius) else None, lng=a[0] if (a and radius) else None, radius_km=radius or None,
                             start=start if use_period else None, end=end if use_period else None)
            queries[f"q{i}"], keys[f"q{i}"] = q, eid
        try:
            with st.spinner(t("gz.whg.searching")):
                res = gz.whg_reconcile(queries, token)
            st.session_state["gz_whg_results"] = {keys[k]: v for k, v in res.items()}
            st.session_state["gz_whg_page"] = 0
        except gz.SourceError as exc:
            st.error(_err(exc))
        except Exception as exc:                     # network failure: say so plainly
            st.error(t("src.err.network", detail=type(exc).__name__))
    results = st.session_state.get("gz_whg_results")
    if results:
        _whg_review(results, by_id, token)


def _cand_label(c, anchor) -> str:
    t = i18n.t
    bits = [c.get("name") or "?", c.get("namespace") or "", ", ".join(c.get("ccodes") or []), t("gz.score", score=c.get("score", "–"))]
    if anchor and c.get("point"):
        bits.append(t("gz.km", km=f"{_km(anchor, c['point']):.1f}"))
    return " · ".join(b for b in bits if b)


def _whg_review(results, by_id, token):
    t = i18n.t
    items = [(eid, cands) for eid, cands in results.items() if eid in by_id]
    found = [x for x in items if x[1]]
    st.success(t("gz.whg.found", found=i18n.num(len(found)), total=i18n.num(len(items))))
    st.caption(t("gz.whg.review"))
    page = st.session_state.get("gz_whg_page", 0)
    pages = max(1, math.ceil(len(found) / PER_PAGE))
    picks = st.session_state.setdefault("gz_whg_picks", {})
    for eid, cands in found[page * PER_PAGE:(page + 1) * PER_PAGE]:
        r = by_id[eid]
        a = _anchor(r)
        with st.container(border=True):
            st.markdown(f"**{html.escape(r['canonical_name'])}** <span class='anv-meta'>· {html.escape(i18n.category(r['category_name']))}"
                        + (f" · {a[1]:.3f}, {a[0]:.3f}" if a else f" · {html.escape(t('spatial.st.missing'))}") + "</span>",
                        unsafe_allow_html=True)
            options = [None] + list(range(len(cands)))
            current = picks.get(eid, {}).get("index")
            idx = st.radio(t("gz.choose"), options, index=options.index(current) if current in options else 0, key=f"gz_pick_{eid}",
                           format_func=lambda i: t("gz.none") if i is None else _cand_label(cands[i], a), label_visibility="collapsed")
            if idx is not None:
                c = cands[idx]
                if c.get("alt_names"):
                    st.caption(t("gz.alt", names=", ".join(c["alt_names"][:12])))
                o1, o2 = st.columns(2)
                names = o1.checkbox(t("gz.add_names"), value=True, key=f"gz_names_{eid}")
                point = o2.checkbox(t("gz.take_point"), value=not a, disabled=bool(a), key=f"gz_point_{eid}", help=t("gz.take_point.help"))
                picks[eid] = {"index": idx, "id": c["id"], "names": names, "point": point and not a}
            else:
                picks.pop(eid, None)
    if pages > 1:
        x, y, z = st.columns([1, 2, 1], vertical_alignment="center")
        if x.button("‹", key="gz_whg_prev", disabled=page == 0):
            st.session_state["gz_whg_page"] = page - 1
            st.rerun()
        y.caption(t("gz.page", page=i18n.num(page + 1), pages=i18n.num(pages)))
        if z.button("›", key="gz_whg_next", disabled=page + 1 >= pages):
            st.session_state["gz_whg_page"] = page + 1
            st.rerun()
    chosen = {k: v for k, v in picks.items() if k in results}
    if st.button(t("gz.save", count=i18n.num(len(chosen))), type="primary", disabled=not chosen, key="gz_whg_save"):
        saved, failed = 0, []
        bar = st.progress(0.0)
        for i, (eid, pick) in enumerate(chosen.items(), 1):
            try:
                record = gz.whg_place(pick["id"], token)
                summary = gz.summarise_whg(record)
                names = [n["toponym"] for n in summary["names"] if n["lang"] in KEEP_LANGS] if pick["names"] else []
                with db.get_connection() as conn:
                    gz.save_whg(conn, eid, pick["id"], summary, names=names, take_point=pick["point"])
                saved += 1
            except gz.SourceError as exc:
                failed.append(f"{by_id[eid]['canonical_name']}: {_err(exc)}")
            except Exception as exc:
                failed.append(f"{by_id[eid]['canonical_name']}: {t('src.err.network', detail=type(exc).__name__)}")
            bar.progress(i / len(chosen))
        bar.empty()
        st.session_state.pop("gz_whg_picks", None)
        st.session_state.pop("gz_whg_results", None)
        st.session_state["spatial_flash"] = t("gz.saved", count=i18n.num(saved)) + ("  \n" + "  \n".join(failed) if failed else "")
        st.rerun()


# ------------------------------------------------------------------ Wikidata as the hub

def _hub(rows):
    t = i18n.t
    st.markdown(f"#### {t('gz.hub')}")
    st.caption(t("gz.hub.about"))
    ids = {r["entity_id"] for r in rows}
    names = {r["entity_id"]: r["canonical_name"] for r in rows}
    offers, stale = [], []
    with db.get_connection() as conn:
        entity_ops.ensure_external_tables(conn)
        for r in conn.execute("SELECT entity_id, data_json FROM entity_external_data WHERE authority = 'wikidata'"):
            if r["entity_id"] not in ids:
                continue
            data = json.loads(r["data_json"])
            if "wof_id" not in data:
                stale.append((r["entity_id"], data.get("qid")))
            have = gz.existing_ids(conn, r["entity_id"])
            for o in gz.hub_ids(data):
                if (o["namespace"], o["identifier"]) not in have:
                    offers.append({**o, "entity_id": r["entity_id"]})
    if not offers and not stale:
        st.caption(t("gz.hub.none"))
        return
    if offers:
        picked = []
        for i, o in enumerate(offers):
            if st.checkbox(f"{names[o['entity_id']]} · {o['source']} {o['identifier']}", value=True, key=f"gz_hub_{i}"):
                picked.append(o)
        if st.button(t("gz.hub.add", count=i18n.num(len(picked))), type="primary", disabled=not picked, key="gz_hub_add"):
            with db.get_connection() as conn:
                n = sum(gz.add_identifier(conn, o["entity_id"], o["namespace"], o["identifier"], names[o["entity_id"]], "Listed by Wikidata")
                        for o in picked)
            st.session_state["spatial_flash"] = t("gz.hub.added", count=i18n.num(n))
            st.rerun()
    if stale:
        st.caption(t("gz.hub.stale", count=i18n.num(len(stale))))
        if st.button(t("gz.hub.refresh", count=i18n.num(len(stale))), key="gz_hub_refresh"):
            from modules import place_data
            done = 0
            for eid, qid in stale:
                try:
                    data = place_data.fetch(qid)
                    with db.get_connection() as conn:
                        conn.execute("INSERT OR REPLACE INTO entity_external_data VALUES (?, 'wikidata', ?, ?, ?)",
                                     (eid, qid, json.dumps(data, ensure_ascii=False), db.utc_now()))
                    done += 1
                except Exception:
                    pass
            st.session_state["spatial_flash"] = t("gz.hub.refreshed", count=i18n.num(done), total=i18n.num(len(stale)))
            st.rerun()


def render(rows):
    _whg(rows)
    st.divider()
    _hub(rows)


# ------------------------------------------------------------------ online sources for layers

def _make_layer(name, feats, **meta):
    t = i18n.t
    if not feats:
        st.warning(t("src.empty"))
        return
    if len(feats) > layer_store.MAX_FEATURES:
        st.error(t("ly.too_many", limit=i18n.num(layer_store.MAX_FEATURES)))
        return
    with db.get_connection() as conn:
        lid = layer_store.create_layer(conn, name, **meta)
        n = layer_store.add_features(conn, lid, feats)
    st.session_state["spatial_flash"] = t("ly.added", name=name, count=i18n.num(n))
    st.rerun()


def online_sources(rows):
    t = i18n.t
    pts = [a for a in (_anchor(r) for r in rows) if a]
    with st.expander(t("src.title"), icon=":material/public:"):
        st.caption(t("src.about"))
        if not pts:
            st.info(t("src.no_places"))
            return
        pad = st.slider(t("src.margin"), 0, 100, 15, 5, key="src_pad", help=t("src.margin.help")) / 100
        area = gz.area_of(pts, pad=pad)
        s, w, n, e = area
        km_w = (e - w) * 111.32 * math.cos(math.radians((s + n) / 2))
        st.caption(t("src.area", s=s, w=w, n=n, e=e, kmw=f"{km_w:.0f}", kmh=f"{(n - s) * 111.32:.0f}"))
        osm_tab, gb_tab, ne_tab = st.tabs([t("src.osm"), t("src.gb"), t("src.ne")])
        with osm_tab:
            st.caption(t("src.osm.about"))
            presets = st.multiselect(t("src.osm.kinds"), list(gz.OSM_PRESETS), default=["waterways", "settlements"], key="src_osm_presets",
                                     format_func=lambda k: t("src.osm." + k))
            too_big = gz.area_size(area) > gz.MAX_AREA_DEG2
            if too_big:
                st.warning(t("src.err.osm_area_too_large"))
            if st.button(t("src.osm.go"), type="primary", disabled=not presets or too_big, key="src_osm_go"):
                try:
                    with st.spinner(t("src.fetching")):
                        feats, query = gz.fetch_osm(presets, area)
                    _make_layer(f"OpenStreetMap: {', '.join(t('src.osm.' + p) for p in presets)} ({gz.today()})", feats, source="osm",
                                source_detail=f"Overpass API, {gz.today()}: {query}", licence="ODbL 1.0",
                                attribution="© OpenStreetMap contributors", description=t("src.osm.note"))
                except gz.SourceError as exc:
                    st.error(_err(exc))
                except Exception as exc:
                    st.error(t("src.err.network", detail=type(exc).__name__))
        with gb_tab:
            st.caption(t("src.gb.about"))
            g1, g2, g3 = st.columns(3)
            iso = g1.selectbox(t("src.gb.country"), ["IND", "BGD", "NPL", "BTN", "MMR"], key="src_gb_iso")
            level = g2.selectbox(t("src.gb.level"), ["ADM1", "ADM2", "ADM3"], index=1, key="src_gb_level",
                                 format_func=lambda k: t("src.gb." + k))
            clip = g3.toggle(t("src.clip"), value=True, key="src_gb_clip")
            st.caption(t("dm.boundary.caution"))
            if st.button(t("src.gb.go"), type="primary", key="src_gb_go"):
                try:
                    with st.spinner(t("src.fetching")):
                        feats, info = gz.fetch_geoboundaries(iso, level, area if clip else None)
                    _make_layer(f"geoBoundaries {iso} {level}" + (f" ({info['year']})" if info["year"] else ""), feats, source="geoboundaries",
                                source_detail=f"{info['url']} · {info['source']} · {gz.today()}",
                                licence=" · ".join(x for x in (info["licence"], info["licence_detail"]) if x),
                                attribution=f"geoBoundaries (Runfola et al. 2020); source: {info['source']}" if info["source"] else
                                "geoBoundaries (Runfola et al. 2020)")
                except gz.SourceError as exc:
                    st.error(_err(exc))
                except Exception as exc:
                    st.error(t("src.err.network", detail=type(exc).__name__))
        with ne_tab:
            st.caption(t("src.ne.about"))
            n1, n2 = st.columns([2, 1], vertical_alignment="bottom")
            key = n1.selectbox(t("src.ne.layer"), list(gz.NATURAL_EARTH_LAYERS), key="src_ne_layer", format_func=lambda k: t("src.ne." + k))
            clip = n2.toggle(t("src.clip"), value=True, key="src_ne_clip")
            if key == "countries_india_view":
                st.caption(t("src.ne.india"))
            if st.button(t("src.ne.go"), type="primary", key="src_ne_go"):
                try:
                    with st.spinner(t("src.fetching")):
                        feats, url = gz.fetch_natural_earth(key, area if clip else None)
                    _make_layer(f"Natural Earth: {t('src.ne.' + key)}", feats, source="naturalearth", source_detail=f"{url} · {gz.today()}",
                                licence="Public domain", attribution="Made with Natural Earth")
                except gz.SourceError as exc:
                    st.error(_err(exc))
                except Exception as exc:
                    st.error(t("src.err.network", detail=type(exc).__name__))
