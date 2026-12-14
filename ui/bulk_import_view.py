"""Documents → Bulk import: entities, relationships and places from one Excel or CSV file, linked to a document, corpus or project."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from database import db
from modules import bulk_import as bi
from utils import i18n

tr = i18n.tr
SCOPE_LABELS = {"doc": "One document", "corpus": "A whole corpus", "project": "A whole project"}


def _scope_docs() -> tuple[list[str], str]:
    with db.get_connection() as conn:
        docs = [dict(d) for d in db.list_documents(conn)]
        corpora = [dict(c) for c in conn.execute("SELECT corpus_id, project_id, name FROM corpora ORDER BY name")]
        projects = [dict(p) for p in conn.execute("SELECT project_id, name FROM projects ORDER BY name")]
    scope = st.radio(tr("Link to"), list(SCOPE_LABELS), format_func=lambda k: tr(SCOPE_LABELS[k]), horizontal=True, key="bi_scope")
    if scope == "doc":
        pick = st.selectbox(tr("Document"), [d["doc_id"] for d in docs], format_func=lambda x: next(f"{d['doc_id']} — {d['title']}" for d in docs if d["doc_id"] == x), key="bi_doc")
        return ([pick] if pick else []), pick or ""
    if scope == "corpus":
        pick = st.selectbox(tr("Corpus"), [c["corpus_id"] for c in corpora], format_func=lambda x: next(c["name"] for c in corpora if c["corpus_id"] == x), key="bi_corpus")
        return [d["doc_id"] for d in docs if d["corpus_id"] == pick], f"corpus {pick}"
    pick = st.selectbox(tr("Project"), [p["project_id"] for p in projects], format_func=lambda x: next(p["name"] for p in projects if p["project_id"] == x), key="bi_project")
    ok = {c["corpus_id"] for c in corpora if c["project_id"] == pick}
    return [d["doc_id"] for d in docs if d["corpus_id"] in ok], f"project {pick}"


def render(profile) -> None:
    if not profile:
        st.info(tr("Create a taxonomy profile first."))
        return
    pid = profile["profile_id"]
    st.caption(tr("One Excel file (sheets Entities, Relationships, Places) or CSV files with the same columns. Nothing is saved until you press Import."))
    with db.get_connection() as conn:
        template, current = bi.export_workbook(conn, pid, template=True), bi.export_workbook(conn, pid)
    d1, d2 = st.columns(2)
    d1.download_button(tr("Download a template (Excel)"), template, "anvaya_import_template.xlsx", key="bi_tpl", width="stretch")
    d2.download_button(tr("Download your current data in this layout"), current, "anvaya_entities_relationships_places.xlsx", key="bi_cur", width="stretch")
    if st.session_state.get("bi_done"):
        st.success(tr("Imported: {entities} entities, {relationships} relationships, {places} places; {links} names marked in the text.", **st.session_state.pop("bi_done")))
    review_panel(expanded=True)
    files = st.file_uploader(tr("Excel or CSV file(s)"), type=["xlsx", "csv", "tsv"], accept_multiple_files=True, key="bi_files")
    doc_ids, label = _scope_docs()
    if not files:
        return
    if st.button(tr("Check the file"), type="primary", key="bi_check"):
        tables, notes = bi.read_tables([(f.name, f.getvalue()) for f in files])
        with db.get_connection() as conn:
            st.session_state["bi_plan"] = {"plan": bi.plan(conn, pid, tables, doc_ids), "notes": notes, "docs": doc_ids}
    cur = st.session_state.get("bi_plan")
    if not cur or cur["docs"] != doc_ids:
        return
    pl = cur["plan"]
    for n in cur["notes"]:
        (st.warning if ("skipped" in n or "only .xlsx" in n) else st.caption)(n)
    if pl.get("new_categories"):
        st.info(tr("These categories do not exist yet and will be created when you import: {names}", names=", ".join(pl["new_categories"])))
    new_e = [e for e in pl["entities"] if e["action"] == "create"]
    new_r = [r for r in pl["relationships"] if r["action"] == "create"]
    c = st.columns(4)
    c[0].metric(tr("New entities"), len(new_e))
    c[1].metric(tr("New relationships"), len(new_r))
    c[2].metric(tr("Places with coordinates"), len(pl["places"]))
    c[3].metric(tr("Names found in the text"), sum(pl["links"].values()))
    if pl["problems"]:
        with st.expander(tr("{count} row(s) cannot be imported", count=len(pl["problems"])), expanded=True):
            for p in pl["problems"]:
                st.write("• " + p)
    for title, rows, cols in ((tr("Entities"), pl["entities"], ["name", "category", "aliases", "action"]),
                              (tr("Relationships"), pl["relationships"], ["source", "type", "target", "action", "new_type"]),
                              (tr("Places"), pl["places"], ["name", "lat", "lon", "action"])):
        if rows:
            with st.expander(f"{title} ({len(rows)})"):
                st.dataframe(pd.DataFrame(rows)[cols], hide_index=True, width="stretch")
    if pl["links"]:
        with st.expander(tr("Where the names stand in the text")):
            st.dataframe(pd.DataFrame([{tr("Name"): k, tr("Not yet marked in {scope}", scope=label): v} for k, v in pl["links"].items()]), hide_index=True, width="stretch")
    todo = len(new_e) + len(new_r) + len(pl["places"]) + sum(pl["links"].values())
    sure = st.checkbox(tr("I have checked the preview"), key="bi_sure")
    if st.button(tr("Import"), type="primary", disabled=not (sure and todo), key="bi_go"):
        try:
            with db.get_connection() as conn:
                done = bi.apply(conn, pid, pl, doc_ids)
            st.session_state.pop("bi_plan", None)
            st.session_state["bi_done"] = {k: v for k, v in done.items() if k != "batch"}
            st.rerun()
        except Exception as exc:
            st.error(str(exc))


def review_panel(expanded: bool = False) -> None:
    """What the latest imports brought in, with how many places each name is marked in the text. Shown in Entity Catalogue and Candidate Review."""
    with db.get_connection() as conn:
        found = bi.batches(conn, 5)
    if not found:
        return
    with st.expander(tr("Imported from a file - review"), expanded=expanded):
        pick = st.selectbox(tr("Import"), range(len(found)), format_func=lambda i: f"{found[i]['when'][:16]} - {len(found[i]['entities'])} " + tr("entities"), key="bi_rev_pick")
        batch = found[pick]
        with db.get_connection() as conn:
            rows = bi.review_rows(conn, batch)
        if not rows:
            st.caption(tr("None of these entities is active any more."))
            return
        unmarked = [r for r in rows if r["marks"] == 0]
        c = st.columns(3)
        c[0].metric(tr("Entities"), len(rows))
        c[1].metric(tr("Marked in the text"), len(rows) - len(unmarked))
        c[2].metric(tr("Not found in the text"), len(unmarked))
        df = pd.DataFrame([{tr("Name"): r["name"], tr("Category"): r["category"], tr("Marks in the text"): r["marks"],
                            tr("Relationships"): r["relationships"], tr("Place"): "yes" if r["has_place"] else ""} for r in rows])
        st.dataframe(df, hide_index=True, width="stretch")
        if unmarked:
            st.caption(tr("Names with no marks may be spelt differently in the text; add the text's spelling as an alias in the Entity Catalogue."))
        if st.button(tr("Mark names in the text again"), key="bi_relink"):
            with db.get_connection() as conn:
                n = bi.relink(conn, batch)
            st.success(tr("{count} new marks added.", count=n))
