"""Digital Humanities charts for Text Analysis: word cloud, word dispersion and trend, entity co-occurrence, style map.
Each has PNG and JPEG downloads, like the other charts."""
from __future__ import annotations

import streamlit as st

from database import db
from modules import dh_charts, figures, text_analysis
from ui import charts
from utils import i18n

tr = i18n.tr


def cloud(texts, note: str) -> None:
    full = "\n\n".join(x for _, x in texts)
    c1, c2 = st.columns(2)
    n = c1.slider(tr("Number of words"), 20, 100, 60, 5, key="dh_cloud_n")
    stop = c2.checkbox(tr("Leave out common function words"), value=True, key="dh_cloud_stop")
    pairs = (text_analysis.get_filtered_word_frequency(full, limit=n, remove_stopwords=True) if stop else text_analysis.get_word_frequency(full, limit=n))
    if not pairs:
        st.caption(i18n.t("chart.empty"))
        return
    title = tr("Most frequent words")
    if figures.available():
        st.image(figures.word_cloud(pairs, title="", note=note, dpi=110, limit=n), width="stretch")
        charts.downloads(lambda fmt: figures.word_cloud(pairs, title=title, note=note, fmt=fmt, limit=n), "anvaya_word_cloud", "dh_cloud")


def words(texts, note: str) -> None:
    raw = st.text_input(tr("Words to follow (separate with commas)"), key="dh_words", placeholder=tr("e.g. ইছামতী, নদী, বনগাঁ"))
    c1, c2 = st.columns(2)
    parts = c1.slider(tr("Parts of the text"), 4, 30, 10, key="dh_parts")
    endings = c2.checkbox(tr("Include forms with case endings (ইছামতীর, ইছামতীকে …)"), value=True, key="dh_endings")
    ws = dh_charts.split_words(raw)
    if not ws:
        st.caption(tr("Type one or more words to see where they stand and how their frequency changes."))
        return
    ticks = dh_charts.dispersion(texts, ws, endings)
    charts.show(figures.Chart("strip", ticks, x="position", y="word", order=ws, x_max=100, title=tr("Where the words stand in the text"),
                              x_title=i18n.t("ta.chart.percent"), y_title="", note=note), "dh_dispersion", file_name="anvaya_word_dispersion",
                heading=tr("Where the words stand in the text"))
    rows = dh_charts.trend(texts, ws, parts, endings)
    charts.show(figures.Chart("line", rows, x="segment", y="per_1000", colour_field="word", order=[str(i) for i in range(1, parts + 1)],
                              title=tr("How often the words occur, part by part"), x_title=tr("Part of the text"),
                              y_title=tr("Per 1,000 words"), note=note), "dh_trend", file_name="anvaya_word_trend",
                heading=tr("How often the words occur, part by part"))


def cooc(doc_ids, note: str) -> None:
    top = st.slider(tr("Number of entities"), 5, 30, 15, key="dh_cooc_n")
    with db.get_connection() as conn:
        cells, names = dh_charts.cooccurrence(conn, doc_ids, top)
    if not cells or not any(c["together"] for c in cells):
        st.caption(tr("No two entities are marked in the same paragraph yet."))
        return
    charts.show(figures.Chart("heat", cells, x="a", y="b", value="together", order=names, title=tr("Entities marked in the same paragraph"),
                              note=note), "dh_cooc", file_name="anvaya_entity_cooccurrence", heading=tr("Entities marked in the same paragraph"))


def style(texts, note: str) -> None:
    c1, c2 = st.columns(2)
    size = c1.slider(tr("Words per chunk"), 300, 2000, 800, 100, key="dh_style_chunk")
    k = c2.slider(tr("Most frequent words used"), 30, 200, 100, 10, key="dh_style_k")
    pts, (v1, v2) = dh_charts.style_map(texts, size, k)
    if not pts:
        st.caption(tr("The text is too short for this chunk size; choose smaller chunks."))
        return
    st.caption(tr("Each dot is one chunk of text; chunks that sit close together use the most frequent words in similar proportions."))
    charts.show(figures.Chart("scatter", pts, x="pc1", y="pc2", colour_field="document", title=tr("Style map of the text"),
                              x_title=f"PC1 ({v1:.0%})", y_title=f"PC2 ({v2:.0%})", note=note), "dh_style", file_name="anvaya_style_map",
                heading=tr("Style map of the text"))
