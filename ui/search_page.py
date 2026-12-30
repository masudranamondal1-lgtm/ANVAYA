"""Corpus Search: every occurrence with its context, and a way to the passage."""
from __future__ import annotations

import html
import math

import pandas as pd
import streamlit as st

from database import db
from modules import corpus_search
from utils import i18n

tr = i18n.tr
PAGE = 25
MODE_LABELS = {"start": "Beginning of a word (finds ইছামতীর too)", "word": "Whole word", "anywhere": "Anywhere"}


def render(docs: list) -> None:
    from ui.deepmap_view import open_in_reader
    c1, c2 = st.columns([3, 2], vertical_alignment="bottom")
    query = c1.text_input(tr("Word or phrase"), key="cs_query")
    mode = c2.selectbox(tr("Match"), list(MODE_LABELS), format_func=lambda k: tr(MODE_LABELS[k]), key="cs_mode")
    if not query.strip():
        return
    doc_ids = [d["doc_id"] for d in docs]
    state = (query, mode, tuple(doc_ids))
    if st.session_state.get("cs_state") != state:                # a new search starts at its first page
        st.session_state["cs_state"] = state
        st.session_state["cs_page"] = 1
    page = int(st.session_state.get("cs_page", 1))
    with db.get_connection() as conn:
        r = corpus_search.search(conn, query, mode=mode, doc_ids=doc_ids, offset=(page - 1) * PAGE, limit=PAGE)
    if not r["total"]:
        st.info(tr("Nothing was found in these texts."))
        return
    st.markdown("**" + tr("{total} places in {passages} passages of {texts} texts", total=r["total"], passages=r["passages"], texts=len(r["documents"])) + "**")
    if len(r["documents"]) > 1:
        with st.expander(tr("How often in each text")):
            st.dataframe(pd.DataFrame([{tr("Text"): f"{d} · {t}", tr("Places"): n} for d, t, n in r["documents"]]), hide_index=True, width="stretch")
    for i, h in enumerate(r["hits"]):
        a, b = st.columns([6, 1], vertical_alignment="center")
        a.markdown(f"<div class='anv-example' lang='bn'>{html.escape(h['left'])}<mark>{html.escape(h['match'])}</mark>{html.escape(h['right'])}</div>"
                   f"<div class='anv-meta'>{html.escape(h['title'])} · {html.escape(h['passage_id'])}</div>", unsafe_allow_html=True)
        if b.button(tr("Open"), key=f"cs_open_{page}_{i}", icon=":material/menu_book:"):
            open_in_reader(h["doc_id"], h["passage_id"])
    pages = math.ceil(r["total"] / PAGE)
    c1, c2 = st.columns([1, 3], vertical_alignment="bottom")
    if pages > 1:
        c1.number_input(tr("Page (of {pages})", pages=pages), 1, pages, key="cs_page")

    def everything() -> bytes:
        with db.get_connection() as conn:
            full = corpus_search.search(conn, query, mode=mode, doc_ids=doc_ids, limit=None)["hits"]
        return pd.DataFrame(full).to_csv(index=False).encode("utf-8-sig")
    c2.download_button(tr("Download all places (CSV)"), data=everything, file_name="anvaya_search.csv", mime="text/csv", key="cs_csv", on_click="ignore")
