"""Export: four formats, each with what it contains, checks before and after, and a download."""
from __future__ import annotations

import html
import json
import re

import streamlit as st

from database import db
from modules import export_checks, exporter, network
from utils import i18n

_ICON = {"ok": "✓", "warn": "⚠", "info": "·"}


EXPORT_SHAPE_LABELS = {"every": "Every approved shape", "main": "Main location only"}


def show_checks(findings) -> None:
    t = i18n.t
    lines = []
    for level, key, values in findings:
        vals = {k: (i18n.num(v) if isinstance(v, int) else v) for k, v in values.items()}
        colour = {"warn": "var(--warning-text, #8a5a00)", "ok": "var(--accent)", "info": "var(--text-muted)"}[level]
        lines.append(f"<div style='margin:.15rem 0'><span style='color:{colour};font-weight:600;display:inline-block;width:1.2rem'>"
                     f"{_ICON[level]}</span>{html.escape(t('export.check.' + key, **vals))}</div>")
    st.markdown(f"<div class='anv-meta' style='font-size:.92rem;line-height:1.55'>{''.join(lines)}</div>", unsafe_allow_html=True)


def _ready(key, data, file_name, mime, label):
    st.download_button(label, data=data, file_name=file_name, mime=mime, type="primary", key=f"{key}_dl")


def render(documents: list, document_label) -> None:
    t = i18n.t
    tabs = st.tabs([t("export.tab.json"), t("export.tab.tei"), t("export.tab.network"), t("export.tab.geo")])
    labels = {d["doc_id"]: document_label(d) for d in documents}

    with tabs[0]:
        st.markdown(t("export.json.about"))
        with db.get_connection() as conn:
            show_checks(export_checks.dataset(conn))
        if st.button(t("export.prepare"), key="exp_json_go"):
            try:
                with db.get_connection() as conn:
                    st.session_state["exp_json"] = exporter.generate_json_export(conn).encode("utf-8")
            except Exception:
                st.error(t("export.failed"))
        if st.session_state.get("exp_json"):
            st.caption(t("export.size", size=_size(st.session_state["exp_json"])))
            _ready("exp_json", st.session_state["exp_json"], "anvaya_dataset.json", "application/json", t("export.dl.json"))

    with tabs[1]:
        st.markdown(t("export.tei.about"))
        doc_id = st.selectbox(t("export.tei.doc"), list(labels), format_func=labels.get, key="tei_document")
        with db.get_connection() as conn:
            show_checks(export_checks.tei_before(conn, doc_id))
        if st.session_state.get("exp_tei_doc") != doc_id:
            st.session_state.pop("exp_tei", None)
        if st.button(t("export.prepare"), key="exp_tei_go"):
            try:
                with db.get_connection() as conn:
                    xml = exporter.generate_tei_xml(conn, doc_id)
                    st.session_state["exp_tei"] = xml
                    st.session_state["exp_tei_doc"] = doc_id
                    st.session_state["exp_tei_checks"] = export_checks.tei_after(xml, conn, doc_id)
            except Exception:
                st.error(t("export.failed"))
        if st.session_state.get("exp_tei"):
            show_checks(st.session_state["exp_tei_checks"])
            if any(k == "tei.skipped" for _, k, _ in st.session_state["exp_tei_checks"]):
                with st.expander(t("export.tei.skipped_list")):
                    with db.get_connection() as conn:
                        skipped = export_checks.skipped_mentions(conn, doc_id)
                    import pandas as pd
                    frame = pd.DataFrame([{**r, "reason": t("export.tei.reason." + r["reason"])} for r in skipped])
                    st.dataframe(frame, hide_index=True, width="stretch", column_order=["sequence", "words", "entity", "reason", "other", "context"],
                                 column_config={"sequence": st.column_config.NumberColumn(t("export.tei.col.passage"), format="%d", width="small"),
                                                "words": st.column_config.TextColumn(t("export.tei.col.words")),
                                                "entity": st.column_config.TextColumn(t("ent.col.name")),
                                                "reason": st.column_config.TextColumn(t("export.tei.col.reason")),
                                                "other": st.column_config.TextColumn(t("export.tei.col.other")),
                                                "context": st.column_config.TextColumn(t("export.tei.col.context"), width="large")})
                    st.caption(t("export.tei.skipped_help"))
            _ready("exp_tei", st.session_state["exp_tei"].encode("utf-8"), f"{doc_id}_tei.xml", "application/xml", t("export.dl.tei"))
            with st.expander(t("export.preview")):
                st.code(st.session_state["exp_tei"][:6000], language="xml")

    with tabs[2]:
        st.markdown(t("export.network.about"))
        c1, c2 = st.columns(2)
        scope = c1.selectbox(t("export.network.scope"), [None] + list(labels), key="network_export_scope",
                             format_func=lambda k: t("export.all_docs") if k is None else labels[k])
        mode = c2.selectbox(t("network.mode"), list(network.MODES), key="network_export_mode",
                            format_func=lambda m: t(f"network.mode.{m}"))
        doc_ids = list(labels) if scope is None else [scope]
        with db.get_connection() as conn:
            nodes, edges = network.build(conn, doc_ids, mode)
        if mode == "relationships":
            linked = {e[k] for e in edges for k in ("source", "target")}
            nodes = {k: v for k, v in nodes.items() if k in linked}
        show_checks(export_checks.network(nodes, edges, mode))
        nodes_csv, edges_csv = network.to_csv(nodes, edges)
        d1, d2, d3 = st.columns(3)
        d1.download_button(t("network.dl.gexf"), network.to_gexf(nodes, edges, mode), file_name=f"anvaya_network_{mode}.gexf",
                           mime="application/gexf+xml", type="primary", width="stretch", key="exp_gexf", disabled=not nodes)
        d2.download_button(t("network.dl.nodes"), nodes_csv, file_name=f"anvaya_nodes_{mode}.csv", mime="text/csv",
                           width="stretch", key="exp_nodes", disabled=not nodes)
        d3.download_button(t("network.dl.edges"), edges_csv, file_name=f"anvaya_edges_{mode}.csv", mime="text/csv",
                           width="stretch", key="exp_edges", disabled=not edges)
        st.caption(t("network.dl.note"))

    with tabs[3]:
        st.markdown(t("export.geo.about"))
        try:
            with db.get_connection() as conn:
                text = exporter.generate_qgis_geojson(conn)
                findings = export_checks.geojson(conn, text)
        except Exception:
            st.error(t("export.failed"))
            return
        show_checks(findings)
        if json.loads(text).get("features"):
            _ready("exp_geo", text.encode("utf-8"), "anvaya_places.geojson", "application/geo+json", t("export.dl.geo"))
        st.divider()
        _gis_formats()
        st.divider()
        _lpf(documents)


def _gis_formats() -> None:
    """Places in the other formats GIS tools read, with every approved shape or the main location only."""
    from modules import geo_export
    st.markdown(f"**{i18n.tr('Other GIS formats')}**")
    st.caption(i18n.tr("GeoPackage, Shapefile, KML, GPX, CSV with WKT, GML and TopoJSON, in longitude/latitude (WGS 84). "
                       "Heights (Z) are kept where the format allows; each shape carries its place, role, certainty and period."))
    c1, c2 = st.columns(2)
    fmt = c1.selectbox(i18n.tr("Format"), [k for k in geo_export.FORMATS if k != "geojson"], key="exp_gis_fmt",
                       format_func=lambda k: geo_export.FORMATS[k][0])
    every = c2.radio(i18n.tr("Shapes"), ["every", "main"], key="exp_gis_every", horizontal=True,
                     format_func=lambda k: i18n.tr(EXPORT_SHAPE_LABELS[k])) == "every"
    if st.button(i18n.tr("Prepare {format}", format=geo_export.FORMATS[fmt][0]), key="exp_gis_go"):
        try:
            with db.get_connection() as conn:
                feats = geo_export.place_features(conn, every_shape=every)
            data, name, mime, notes = geo_export.write(fmt, feats)
            st.session_state["exp_gis"] = (data, name, mime, notes, fmt)
        except ValueError as exc:
            st.warning(str(exc))
    ready = st.session_state.get("exp_gis")
    if ready and ready[4] == fmt:
        data, name, mime, notes, _ = ready
        for n in notes:
            st.info(n)
        st.caption(i18n.t("export.size", size=_size(data)))
        _ready("exp_gis", data, name, mime, i18n.tr("Download {name}", name=name))


def _lpf(documents) -> None:
    """Linked Places format, the upload format of World Historical Gazetteer."""
    from modules import deepmap, spatial
    t = i18n.t
    st.markdown(f"**{t('export.lpf.title')}**")
    st.markdown(t("export.lpf.about"))
    base = st.text_input(t("export.lpf.base"), value=st.session_state.get("lpf_base", "urn:anvaya:place:"), key="lpf_base",
                         help=t("export.lpf.base.help"))
    only_located = st.toggle(t("export.lpf.located"), value=True, key="lpf_located")
    with db.get_connection() as conn:
        rows = conn.execute("""SELECT e.entity_id, c.name AS category_name, e.latitude, e.geometry_json,
                                      (SELECT COUNT(*) FROM entity_identifiers i WHERE i.entity_id = e.entity_id AND i.match_status = 'accepted') AS links,
                                      (SELECT COUNT(*) FROM mentions m WHERE m.entity_id = e.entity_id AND m.deleted_at IS NULL) AS mentions
                               FROM entities e JOIN entity_categories c ON c.category_id = e.category_id WHERE e.deleted_at IS NULL""").fetchall()
        places = [r for r in rows if spatial.is_place(r["category_name"]) and r["mentions"]]
        if only_located:
            places = [r for r in places if r["latitude"] is not None or r["geometry_json"]]
        titles = {d["doc_id"]: d["title"] for d in documents}
        findings = [("info", "lpf.count", {"count": len(places)})]
        unlinked = sum(1 for r in places if not r["links"])
        if unlinked:
            findings.append(("warn", "lpf.unlinked", {"count": unlinked}))
        unlocated = sum(1 for r in places if r["latitude"] is None and not r["geometry_json"])
        if unlocated:
            findings.append(("info", "lpf.unlocated", {"count": unlocated}))
        if not base.strip() or not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", base.strip()):
            findings.append(("warn", "lpf.base_bad", {}))
        show_checks(findings)
        if places:
            ids = [r["entity_id"] for r in places]

            def make():
                c = conn_factory()
                try:
                    return json.dumps(deepmap.linked_places(c, ids, base_uri=base.strip(), doc_titles=titles),
                                      ensure_ascii=False, indent=1).encode("utf-8")
                finally:
                    c.close()
            st.download_button(t("export.dl.lpf"), data=make, file_name="anvaya_places_lpf.json", mime="application/ld+json",
                               type="primary", key="exp_lpf_dl", on_click="ignore")


def conn_factory():
    """A connection for deferred downloads (the data is read when the button is clicked)."""
    import sqlite3
    conn = sqlite3.connect(db.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _size(data: bytes) -> str:
    n = len(data)
    return f"{n / 1_048_576:.1f} MB" if n >= 1_048_576 else f"{max(1, round(n / 1024))} KB"
