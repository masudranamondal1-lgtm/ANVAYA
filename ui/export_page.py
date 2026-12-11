"""Export: four formats, each with what it contains, checks before and after, and a download."""
from __future__ import annotations

import html
import json

import streamlit as st

from database import db
from modules import export_checks, exporter, network
from utils import i18n

_ICON = {"ok": "✓", "warn": "⚠", "info": "·"}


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


def _size(data: bytes) -> str:
    n = len(data)
    return f"{n / 1_048_576:.1f} MB" if n >= 1_048_576 else f"{max(1, round(n / 1024))} KB"
