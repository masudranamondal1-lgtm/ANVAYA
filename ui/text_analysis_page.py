"""Text Analysis: counts, word frequency, n-grams, concordance and where entities occur in the text, with charts."""
from __future__ import annotations

import re

import pandas as pd
import streamlit as st

from database import db
from modules import figures, text_analysis
from ui import charts, components, dh_charts_view
from utils import i18n

_STATS = ("word_count", "unique_words", "sentence_count", "avg_sentence_length", "char_count", "char_count_no_whitespace")


def _doc_label(d) -> str:
    return f"{d['doc_id']} · {d['title']}"


def entity_positions(conn, doc_id: str) -> tuple[list[dict], int]:
    """Every active mention in a document with its passage number; and the number of passages."""
    rows = conn.execute("""SELECT e.entity_id, e.canonical_name, COALESCE(c.name, 'Other') AS category_name, p.sequence
                           FROM mentions m JOIN entities e ON e.entity_id = m.entity_id AND e.deleted_at IS NULL
                           JOIN passages p ON p.passage_id = m.passage_id
                           LEFT JOIN entity_categories c ON c.category_id = e.category_id
                           WHERE m.doc_id = ? AND m.deleted_at IS NULL ORDER BY p.sequence""", (doc_id,)).fetchall()
    total = conn.execute("SELECT COALESCE(MAX(sequence), 0) FROM passages WHERE doc_id = ?", (doc_id,)).fetchone()[0]
    return [dict(r) for r in rows], int(total or 0)


def dispersion_chart(rows: list[dict], total: int, top: int, categories: set | None, title: str, subtitle: str) -> figures.Chart:
    t = i18n.t
    rows = [r for r in rows if not categories or r["category_name"] in categories]
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["entity_id"]] = counts.get(r["entity_id"], 0) + 1
    keep = sorted(counts, key=lambda k: -counts[k])[:top]
    names = {}
    for r in rows:                      # two entities can share a name; keep the labels apart
        if r["entity_id"] in keep and r["entity_id"] not in names:
            label = r["canonical_name"]
            names[r["entity_id"]] = label if label not in names.values() else f"{label} ({r['entity_id'][-4:]})"
    data = [{"passage": r["sequence"], "entity": names[r["entity_id"]], "key": r["category_name"],
             "category": i18n.category(r["category_name"])} for r in rows if r["entity_id"] in keep]
    keys = list(dict.fromkeys(d["key"] for d in data))
    return figures.Chart("strip", data, x="passage", y="entity", colour_field="key", by_category=True,
                         colours=charts.category_colours(keys), labels=charts.category_labels(keys),
                         order=[names[k] for k in keep], x_max=max(total, 1), title=title, subtitle=subtitle,
                         x_title=t("ta.chart.passage"), y_title="")


def segments_chart(rows: list[dict], total: int, parts: int, title: str, subtitle: str) -> figures.Chart:
    t = i18n.t
    parts = max(1, min(parts, total or 1))
    counts: dict[tuple, int] = {}
    totals: dict[str, int] = {}
    for r in rows:
        seg = min(parts, 1 + (max(r["sequence"], 1) - 1) * parts // max(total, 1))
        counts[(seg, r["category_name"])] = counts.get((seg, r["category_name"]), 0) + 1
        totals[r["category_name"]] = totals.get(r["category_name"], 0) + 1
    keys = sorted(totals, key=lambda k: -totals[k])
    data = [{"part": seg, "key": k, "category": i18n.category(k), "mentions": counts.get((seg, k), 0)}
            for seg in range(1, parts + 1) for k in keys]
    return figures.Chart("stacked_bar", data, x="part", y="mentions", colour_field="key", by_category=True,
                         colours=charts.category_colours(keys), labels=charts.category_labels(keys),
                         order=list(range(1, parts + 1)), title=title, subtitle=subtitle,
                         x_title=t("ta.chart.part", parts=parts), y_title=t("dash.chart.mentions"))


def occurrences(texts: list[tuple[str, str]], query: str) -> list[dict]:
    """Where a term occurs: per document, as a percentage of the way through it."""
    pattern = re.compile(re.escape(query), re.IGNORECASE)
    out = []
    for label, text in texts:
        n = max(len(text), 1)
        out += [{"document": label, "position": round(100 * m.start() / n, 2)} for m in pattern.finditer(text)]
    return out


def render(scoped_docs: list, stats_fn, freq_fn, ngram_fn) -> None:
    t = i18n.t
    texts = []
    with db.get_connection() as conn:
        for d in scoped_docs:
            row = db.get_document(conn, d["doc_id"])
            if row:
                texts.append((_doc_label(d), row["source_text"] or ""))
    full_text = "\n\n".join(x for _, x in texts)
    if not full_text.strip():
        st.info(t("ta.no_text"))
        return
    scope_note = t("ta.scope", count=i18n.num(len(scoped_docs)))
    st.caption(scope_note)
    note = t("chart.note", scope=", ".join(d["doc_id"] for d in scoped_docs[:6]) + ("…" if len(scoped_docs) > 6 else ""))
    tabs = st.tabs([t("ta.tab.overview"), t("ta.tab.freq"), t("ta.tab.ngram"), t("ta.tab.kwic"), t("ta.tab.entities"),
                    i18n.tr("Word cloud"), i18n.tr("Words through the text"), i18n.tr("Entities together"), i18n.tr("Style map")])
    with tabs[5]:
        dh_charts_view.cloud(texts, note)
    with tabs[6]:
        dh_charts_view.words(texts, note)
    with tabs[7]:
        dh_charts_view.cooc([d["doc_id"] for d in scoped_docs], note)
    with tabs[8]:
        dh_charts_view.style(texts, note)

    with tabs[0]:
        stats = stats_fn(full_text)
        components.metric_row([{"label": t(f"ta.stat.{k}"), "value": stats[k]} for k in _STATS if k in stats])
        if len(texts) > 1:
            per_doc = [{"document": label[:48], "words": len(text_analysis.tokenize(text))} for label, text in texts]
            charts.show(figures.Chart("barh", per_doc, x="words", y="document", title=t("ta.chart.words_per_doc"),
                                      subtitle=scope_note, x_title=t("ta.stat.word_count"), y_title="", note=note),
                        "ta_words_doc", file_name="anvaya_words_per_document", heading=t("ta.chart.words_per_doc"))

    with tabs[1]:
        c1, c2 = st.columns([2, 3], vertical_alignment="bottom")
        limit = c1.slider(t("ta.top_terms"), 10, 200, 50, 10, key="scoped_freq_limit")
        hide_fw = c2.toggle(t("ta.hide_fw"), value=True, key="scoped_freq_hide")
        values = freq_fn(full_text, limit, hide_fw)
        if values:
            shown = min(len(values), 30)
            charts.show(figures.Chart("barh", [{"term": w, "count": n} for w, n in values[:shown]], x="count", y="term",
                                      title=t("ta.chart.freq", count=i18n.num(shown)), subtitle=scope_note,
                                      x_title=t("ta.col.frequency"), y_title="", note=note),
                        "ta_freq", file_name="anvaya_word_frequency", heading=t("ta.chart.freq", count=i18n.num(shown)))
            with st.expander(t("ta.table", count=i18n.num(len(values))), expanded=False):
                st.dataframe(pd.DataFrame(values, columns=[t("ta.col.term"), t("ta.col.frequency")]), hide_index=True, width="stretch")
        else:
            st.info(t("ta.no_results"))

    with tabs[2]:
        c1, c2 = st.columns([2, 3], vertical_alignment="bottom")
        n = c1.radio(t("ta.ngram_size"), [2, 3, 4], horizontal=True, key="scoped_ngram_size")
        hide_ng = c2.toggle(t("ta.hide_ng"), value=True, key="scoped_ngram_hide")
        values = ngram_fn(full_text, n, 50, hide_ng)
        if values:
            shown = min(len(values), 25)
            charts.show(figures.Chart("barh", [{"ngram": w, "count": c} for w, c in values[:shown]], x="count", y="ngram",
                                      title=t("ta.chart.ngram", n=i18n.num(n), count=i18n.num(shown)), subtitle=scope_note,
                                      x_title=t("ta.col.frequency"), y_title="", note=note),
                        "ta_ngram", file_name=f"anvaya_{n}grams", heading=t("ta.chart.ngram", n=i18n.num(n), count=i18n.num(shown)))
            with st.expander(t("ta.table", count=i18n.num(len(values))), expanded=False):
                st.dataframe(pd.DataFrame(values, columns=[t("ta.col.ngram"), t("ta.col.frequency")]), hide_index=True, width="stretch")
        else:
            st.info(t("ta.no_results"))

    with tabs[3]:
        query = st.text_input(t("ta.search"), key="scoped_kwic_query", placeholder=t("ta.search.placeholder"))
        if query.strip():
            q = query.strip()
            places = occurrences(texts, q)
            if places:
                order = [label[:48] for label, _ in texts if any(p["document"] == label for p in places)]
                data = [{"document": p["document"][:48], "position": p["position"]} for p in places]
                charts.show(figures.Chart("strip", data, x="position", y="document", order=order, x_max=100,
                                          title=t("ta.chart.where", term=q, count=i18n.num(len(places))), subtitle=scope_note,
                                          x_title=t("ta.chart.percent"), y_title="", note=note),
                            "ta_where", file_name="anvaya_where_term_occurs",
                            heading=t("ta.chart.where", term=q, count=i18n.num(len(places))))
                values = text_analysis.get_kwic(full_text, q)
                frame = pd.DataFrame(values)
                cols = [c for c in ["left", "match", "right"] if c in frame.columns]
                st.dataframe(frame[cols].rename(columns={"left": t("ta.col.left"), "match": t("ta.col.match"), "right": t("ta.col.right")}),
                             hide_index=True, width="stretch")
                if len(places) > len(values):
                    st.caption(t("ta.kwic_limit", shown=i18n.num(len(values)), total=i18n.num(len(places))))
            else:
                st.info(t("ta.no_matches"))

    with tabs[4]:
        st.caption(t("ta.entities.about"))
        options = {d["doc_id"]: d for d in scoped_docs}
        c1, c2, c3 = st.columns([3, 1.4, 1.4], vertical_alignment="bottom")
        doc_id = c1.selectbox(t("scope.pick_document"), list(options), format_func=lambda k: _doc_label(options[k]), key="ta_ent_doc")
        top = c2.slider(t("ta.entities.top"), 5, 40, 15, key="ta_ent_top")
        parts = c3.slider(t("ta.entities.parts"), 4, 30, 10, key="ta_ent_parts")
        with db.get_connection() as conn:
            rows, total = entity_positions(conn, doc_id)
        if not rows:
            st.info(t("ta.entities.none"))
            return
        cats = sorted({r["category_name"] for r in rows})
        chosen = st.multiselect(t("reader.categories"), cats, default=[], key="ta_ent_cats", format_func=i18n.category,
                                placeholder=t("reader.categories.all"))
        sub = _doc_label(options[doc_id])
        doc_note = t("chart.note", scope=doc_id)
        disp = dispersion_chart(rows, total, top, set(chosen) or None, t("ta.chart.dispersion", count=i18n.num(top)), sub)
        disp.note = doc_note
        charts.show(disp, "ta_dispersion", file_name=f"anvaya_{doc_id}_entities_through_text", heading=t("ta.chart.dispersion", count=i18n.num(top)))
        seg = segments_chart([r for r in rows if not chosen or r["category_name"] in chosen], total, parts,
                             t("ta.chart.segments"), sub)
        seg.note = doc_note
        charts.show(seg, "ta_segments", file_name=f"anvaya_{doc_id}_categories_through_text", heading=t("ta.chart.segments"))
