"""Dashboard (Research Overview): what is in the workspace and what is waiting."""
from __future__ import annotations

from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from database import db, repair as data_repair
from modules import figures
from ui import charts, components, nav, tokens
from utils import i18n


def _documents(conn):
    return [dict(r) for r in conn.execute("""
        SELECT d.doc_id, d.title, d.language,
               (SELECT COUNT(*) FROM passages p WHERE p.doc_id = d.doc_id) AS passages,
               (SELECT COUNT(*) FROM mentions m WHERE m.doc_id = d.doc_id AND m.deleted_at IS NULL) AS mentions,
               (SELECT COUNT(*) FROM entity_candidates c WHERE c.doc_id = d.doc_id AND c.review_status = 'pending') AS pending,
               d.import_date AS changed
        FROM documents d WHERE d.deleted_at IS NULL ORDER BY d.import_date DESC""")]


def _by_category(conn):
    return [dict(r) for r in conn.execute("""
        SELECT COALESCE(c.name, '—') AS category, COUNT(*) AS mentions
        FROM mentions m JOIN entities e ON e.entity_id = m.entity_id LEFT JOIN entity_categories c ON c.category_id = e.category_id
        WHERE m.deleted_at IS NULL AND e.deleted_at IS NULL GROUP BY 1 ORDER BY 2 DESC""")]


def _review_counts(conn):
    rows = conn.execute("SELECT review_status, COUNT(*) FROM entity_candidates c JOIN documents d ON d.doc_id = c.doc_id "
                        "WHERE d.deleted_at IS NULL GROUP BY 1").fetchall()
    return {r[0]: r[1] for r in rows}


def _by_document_category(conn):
    return [dict(r) for r in conn.execute("""
        SELECT d.doc_id, d.title, COALESCE(c.name, '—') AS category, COUNT(*) AS mentions
        FROM mentions m JOIN entities e ON e.entity_id = m.entity_id AND e.deleted_at IS NULL
        JOIN documents d ON d.doc_id = m.doc_id AND d.deleted_at IS NULL
        LEFT JOIN entity_categories c ON c.category_id = e.category_id
        WHERE m.deleted_at IS NULL GROUP BY d.doc_id, c.name ORDER BY d.doc_id""")]


def _category_chart(rows) -> figures.Chart:
    t = i18n.t
    top = [dict(r) for r in rows[:8]]
    if len(rows) > 8:
        top.append({"category": "Other", "mentions": sum(r["mentions"] for r in rows[8:])})
    data = [{"category": i18n.category(r["category"]), "key": r["category"], "mentions": r["mentions"]} for r in top]
    return figures.Chart("barh", data, x="mentions", y="category", colour_field="key", by_category=True,
                         colours=charts.category_colours([r["key"] for r in data]), labels=charts.category_labels([r["key"] for r in data]),
                         title=t("dash.chart.title"), x_title=t("dash.chart.mentions"), y_title="",
                         note=t("chart.note", scope=t("scope.active")))


def _document_chart(rows) -> figures.Chart | None:
    t = i18n.t
    if len({r["doc_id"] for r in rows}) < 1:
        return None
    totals = {}
    for r in rows:
        totals[r["category"]] = totals.get(r["category"], 0) + r["mentions"]
    keep = sorted(totals, key=lambda k: -totals[k])[:7]
    data = []
    for r in rows:
        key = r["category"] if r["category"] in keep else "Other"
        data.append({"document": f"{r['doc_id']} · {r['title']}"[:48], "key": key, "category": i18n.category(key), "mentions": r["mentions"]})
    keys = list(dict.fromkeys([k for k in keep] + (["Other"] if any(d["key"] == "Other" for d in data) else [])))
    return figures.Chart("stacked_barh", data, x="mentions", y="document", colour_field="key", by_category=True,
                         colours=charts.category_colours(keys), labels=charts.category_labels(keys),
                         title=t("dash.chart.by_doc"), x_title=t("dash.chart.mentions"), y_title="",
                         note=t("chart.note", scope=t("scope.active")))


def render() -> None:
    t = i18n.t
    components.page_header("dashboard")
    theme_name = st.session_state.get("theme_mode")
    with db.get_connection() as conn:
        stats = db.database_stats(conn)
        docs = _documents(conn)
        by_cat = _by_category(conn)
        by_doc = _by_document_category(conn)
        review = _review_counts(conn)
        health = data_repair.plan(conn)

    components.metric_row([{"label": t(f"dash.metric.{k}"), "value": stats[k]}
                           for k in ("documents", "passages", "entities", "mentions", "relationships")], per_row=5)

    left, right = st.columns([3, 2], gap="large")
    with left:
        st.subheader(t("dash.recent"))
        if not docs:
            components.empty_state(t("dash.no_documents"))
            nav.link("documents", t("dash.import"), ":material/upload_file:")
        else:
            frame = pd.DataFrame([{t("dash.col.title"): f"{d['doc_id']} · {d['title']}", t("dash.col.language"): d["language"] or "",
                                   t("dash.col.passages"): d["passages"], t("dash.col.mentions"): d["mentions"],
                                   t("dash.col.pending"): d["pending"]} for d in docs])
            num = lambda key: st.column_config.NumberColumn(t(key), format="%d", width="small")
            picked = st.dataframe(frame, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                                  key="dash_docs", column_config={
                                      t("dash.col.title"): st.column_config.TextColumn(t("dash.col.title"), width="medium"),
                                      t("dash.col.language"): st.column_config.TextColumn(t("dash.col.language"), width="small"),
                                      t("dash.col.passages"): num("dash.col.passages"), t("dash.col.mentions"): num("dash.col.mentions"),
                                      t("dash.col.pending"): num("dash.col.pending")})
            st.caption(t("dash.open_hint"))
            rows = picked.selection.rows if picked and getattr(picked, "selection", None) else []
            if rows:
                st.session_state.selected_doc = docs[rows[0]]["doc_id"]
                nav.switch("reader")
        if by_cat:
            st.subheader(t("dash.chart.title"))
            charts.show(_category_chart(by_cat), "dash_categories", file_name="anvaya_mentions_by_category")
        if by_doc and len({r["doc_id"] for r in by_doc}) > 1:
            st.subheader(t("dash.chart.by_doc"))
            charts.show(_document_chart(by_doc), "dash_documents", file_name="anvaya_mentions_by_document")

    with right:
        st.subheader(t("dash.waiting"))
        pending = review.get("pending", 0)
        done = review.get("accepted", 0) + review.get("rejected", 0)
        with st.container(border=True):
            if pending:
                st.markdown(f"**{t('dash.pending', count=i18n.num(pending))}**")
                for d in [d for d in docs if d["pending"]][:4]:
                    st.caption(f"{d['doc_id']} · {d['title']}: {i18n.num(d['pending'])}")
                nav.link("review", t("dash.open_review"), ":material/fact_check:")
            else:
                st.markdown(t("dash.no_pending"))
            if pending + done:
                st.progress(done / (pending + done), text=t("dash.reviewed", done=i18n.num(done), total=i18n.num(pending + done)))
        with st.container(border=True):
            st.markdown(f"**{t('dash.health')}**")
            if data_repair.is_clean(health):
                st.caption(t("dash.health.clean"))
            else:
                st.warning(t("dash.health.found"))
                for line in data_repair.describe(health):
                    st.markdown(f"- {line}")
                st.caption(t("dash.health.note"))
                ok = st.checkbox(t("dash.health.confirm"), key="health_repair_ok")
                if st.button(t("dash.health.repair"), type="primary", disabled=not ok, key="health_repair"):
                    try:
                        backup = db.create_safe_backup()
                        with db.get_connection() as conn:
                            done_ = data_repair.apply(conn, data_repair.plan(conn))
                        st.session_state["textencode_latest_backup"] = backup
                        st.success(t("dash.health.done", renamed=done_["renamed"], returned=done_["returned"], restored=done_["restored"]))
                    except Exception as exc:
                        st.error(t("dash.health.failed", error=exc))
        with st.expander(t("dash.backup")):
            st.caption(t("dash.backup.note"))
            if st.button(t("dash.backup.create"), key="create_safe_database_backup"):
                try:
                    with st.spinner(t("msg.loading")):
                        st.session_state["textencode_latest_backup"] = db.create_safe_backup()
                    st.success(t("dash.backup.done"))
                except Exception as exc:
                    st.error(t("dash.backup.failed", error=exc))
            latest = st.session_state.get("textencode_latest_backup")
            if latest and Path(latest).is_file():
                path = Path(latest)
                st.download_button(t("dash.backup.download"), data=path.read_bytes(), file_name=path.name,
                                   mime="application/x-sqlite3", key="download_latest_database_backup")
