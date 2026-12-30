"""Entity Catalogue: frequency table, entity profile & editing, variants & merging."""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

from database import db, entity_ops as ops
from modules.bengali_nlp import variants
from ui import bengali_text, tokens
from modules import figures
from ui import charts
from utils import i18n

PAGE_SIZE = 20


def _label(e: dict) -> str:
    return f"{e['canonical_name']}  ·  {i18n.category(e['category_name'])}  ·  {i18n.t('ent.label.mentions', count=e['mentions'])}  [{e['entity_id']}]"


def _snippet(text: str, start, end, width=90) -> str:
    return bengali_text.snippet_html(text, start, end, width)


# ------------------------------------------------------------------ catalogue tab
def _identifiers(conn, eid) -> list[dict]:
    try:
        return [dict(r) for r in db.get_external_identifiers(conn, eid)]
    except Exception:
        return []


def _open_profile(eid: str, tab_label: str) -> None:
    st.session_state["profile_entity"] = eid
    st.session_state["profile_entity_select"] = eid
    st.session_state["ent_tabs"] = tab_label


def _side_panel(row: dict, theme_name: str, profile_tab_label: str) -> None:
    t = i18n.t
    eid = row["entity_id"]
    with db.get_connection() as conn:
        full = conn.execute("SELECT alt_names, description, latitude, longitude, coordinate_source FROM entities WHERE entity_id = ?", (eid,)).fetchone()
        ids = _identifiers(conn, eid)
        samples = ops.mentions_page(conn, eid, 2, 0, None)
    colour = tokens.category_colour(row["category_name"], theme_name)
    with st.container(border=True):
        st.markdown(f"<div class='anv-word' lang='bn' style='font-size:1.8rem'>{html.escape(row['canonical_name'])}</div>"
                    f"<div class='anv-chips'><span class='anv-chip'><span class='anv-dot' style='background:{colour}'></span>"
                    f"{html.escape(i18n.category(row['category_name']))}</span>"
                    f"<span class='anv-meta'>{html.escape(t('ent.panel.counts', mentions=i18n.num(row['mentions']), docs=i18n.num(row['documents'])))}</span></div>",
                    unsafe_allow_html=True)
        if row["variant_summary"]:
            st.markdown(f"**{t('ent.col.forms')}**  \n{html.escape(row['variant_summary'])}")
        if full and full["alt_names"]:
            st.markdown(f"**{t('ent.col.aliases')}**  \n{html.escape(full['alt_names'])}")
        if full and full["description"]:
            st.caption(full["description"])
        for ident in ids:
            st.markdown(f"[{ident['provider_name']} {ident['external_identifier']}]({ident['external_uri']})")
        if full and full["latitude"] is not None:
            st.caption(t("ent.panel.coords", lat=round(full["latitude"], 4), lon=round(full["longitude"], 4), src=full["coordinate_source"] or "—"))
        for m in samples:
            st.markdown(f"<div class='anv-example' lang='bn' style='font-size:.92rem'>{_snippet(m['plain_text'], m['char_start'], m['char_end'], 60)}</div>",
                        unsafe_allow_html=True)
        st.button(t("ent.panel.open"), key=f"cat_open_{eid}", type="primary", on_click=_open_profile, args=(eid, profile_tab_label))
        with st.expander(t("ent.panel.id")):
            st.code(eid, language=None)


def _bulk_actions(chosen, by_id, category_options) -> None:
    t = i18n.t
    st.markdown(f"**{t('ent.bulk.selected', count=i18n.num(len(chosen)))}**")
    with st.container(border=True):
        st.markdown(f"**{t('ent.bulk.merge')}**")
        keep = st.selectbox(t("ent.bulk.keep"), chosen, format_func=lambda x: by_id[x]["canonical_name"], key="cat_merge_keep")
        st.caption(t("ent.bulk.merge.note"))
        if st.button(t("ent.bulk.merge.go"), type="primary", key="cat_merge_btn"):
            with db.get_connection() as conn:
                ops.merge_entities(conn, keep, [x for x in chosen if x != keep])
            st.rerun()
    with st.container(border=True):
        st.markdown(f"**{t('ent.bulk.category')}**")
        new_cat = st.selectbox(t("ent.bulk.category.new"), list(category_options), key="cat_bulk_cat", format_func=i18n.category)
        if st.button(t("common.apply"), key="cat_bulk_cat_btn"):
            with db.get_connection() as conn:
                ops.set_category(conn, chosen, category_options[new_cat])
            st.rerun()
    with st.container(border=True):
        st.markdown(f"**{t('ent.bulk.auto')}**")
        st.caption(t("ent.bulk.auto.note"))
        on = st.radio(t("ent.bulk.auto"), ["Off", "On"], horizontal=True, key="cat_bulk_auto", label_visibility="collapsed",
                      format_func=lambda v: t(f"ent.bulk.auto.{v.lower()}"))
        if st.button(t("common.apply"), key="cat_bulk_auto_btn"):
            with db.get_connection() as conn:
                ops.set_auto_suggest(conn, chosen, on == "On")
            st.rerun()
    with st.container(border=True):
        st.markdown(f"**{t('ent.bulk.trash')}**")
        sure = st.checkbox(t("ent.bulk.trash.confirm", count=i18n.num(len(chosen))), key="cat_bulk_trash_ok")
        st.caption(t("ent.bulk.trash.note"))
        if st.button(t("ent.bulk.trash"), disabled=not sure, key="cat_bulk_trash_btn"):
            with db.get_connection() as conn:
                ops.trash_entities(conn, chosen)
            st.rerun()


def _identifier_conflicts() -> None:
    """After a merge an entity can hold two identifiers from one authority; only the researcher can say which is right."""
    with db.get_connection() as conn:
        rows = ops.identifier_conflicts(conn)
    if rows:
        st.warning(i18n.tr("Two different identifiers from one authority: {names}. Open the entity and remove the wrong one, or undo the merge.",
                           names="; ".join(f"{r['canonical_name']} ({r['provider_name']}: {r['identifiers']})" for r in rows[:8])))


def render_catalogue(profile_id: int, categories, documents, profile_tab_label: str = "") -> None:
    t = i18n.t
    theme_name = st.session_state.get("theme_mode")
    category_options = {c["name"]: c["category_id"] for c in categories}
    doc_labels = {"All documents": None}
    doc_labels.update({f"{d['doc_id']} — {d['title'] or 'Untitled'}": d["doc_id"] for d in documents})
    scopes = ["Mentioned in these documents", "All entities", "Never mentioned"]
    scope_keys = {"Mentioned in these documents": "mentioned", "All entities": "all", "Never mentioned": "never"}
    c1, c2, c3, c4 = st.columns([2, 1.2, 1.6, 1.4])
    search = c1.text_input(t("ent.search"), key="cat_search")
    cat_filter = c2.selectbox(t("review.category"), ["All"] + list(category_options), key="cat_filter",
                              format_func=lambda v: t("ent.all") if v == "All" else i18n.category(v))
    doc_label = c3.selectbox(t("ent.count_in"), list(doc_labels), key="cat_doc",
                             format_func=lambda v: t("ent.all_docs") if v == "All documents" else v)
    scope = c4.selectbox(t("ent.show"), scopes, key="cat_scope", format_func=lambda v: t(f"ent.scope.{scope_keys[v]}"),
                         help=t("ent.show.help"))
    with db.get_connection() as conn:
        rows = ops.entity_frequency(conn, profile_id, doc_labels[doc_label])
    unmentioned = [r["entity_id"] for r in rows if not r["mentions"]]
    if scope == "Mentioned in these documents":
        rows = [r for r in rows if r["mentions"]]
    elif scope == "Never mentioned":
        rows = [r for r in rows if not r["mentions"]]
    if search.strip():
        q = search.strip().lower()
        rows = [r for r in rows if q in r["canonical_name"].lower() or q in r["alt_names"].lower() or q in r["variant_summary"].lower()]
    if cat_filter != "All":
        rows = [r for r in rows if r["category_name"] == cat_filter]
    m1, m2, m3 = st.columns(3)
    m1.metric(t("ent.metric.shown"), len(rows))
    m2.metric(t("ent.metric.mentions"), sum(r["mentions"] for r in rows))
    m3.metric(t("ent.metric.never"), sum(1 for r in rows if not r["mentions"]))
    if unmentioned and doc_labels[doc_label] is None:
        with st.expander(t("ent.unmentioned", count=i18n.num(len(unmentioned)))):
            st.caption(t("ent.unmentioned.note"))
            ok = st.checkbox(t("ent.bulk.trash.confirm", count=i18n.num(len(unmentioned))), key="cat_trash_unmentioned_ok")
            if st.button(t("ent.unmentioned.go"), disabled=not ok, key="cat_trash_unmentioned"):
                with db.get_connection() as conn:
                    ops.trash_entities(conn, unmentioned)
                st.rerun()
    if not rows:
        if scope == "Mentioned in these documents" and not search.strip() and cat_filter == "All":
            st.info(t("ent.empty.mentioned"))
        else:
            st.info(t("msg.no_results"))
        return
    cols = {"name": t("ent.col.name"), "category": t("review.category"), "mentions": t("ent.col.mentions"), "documents": t("ent.col.documents"),
            "forms": t("ent.col.forms"), "auto": t("ent.col.auto")}
    frame = pd.DataFrame([{"entity_id": r["entity_id"], cols["name"]: r["canonical_name"], cols["category"]: i18n.category(r["category_name"]),
                           cols["mentions"]: r["mentions"], cols["documents"]: r["documents"], cols["forms"]: r["variant_summary"],
                           cols["auto"]: bool(r["auto_suggest"])} for r in rows])
    colour_of = {i18n.category(r["category_name"]): tokens.category_colour(r["category_name"], theme_name) for r in rows}
    styled = frame.style.map(lambda v: f"color: {colour_of.get(v, 'inherit')}; font-weight: 500", subset=[cols["category"]])
    left, right = st.columns([2.4, 1.25], gap="medium")
    with left:
        picked = st.dataframe(styled, hide_index=True, width="stretch", key="cat_table", on_select="rerun", selection_mode="multi-row",
                              height=min(38 + 35 * len(rows), 560),
                              column_order=[cols[k] for k in ("name", "category", "mentions", "documents", "forms", "auto")],
                              column_config={cols["name"]: st.column_config.TextColumn(width="medium"),
                                             cols["mentions"]: st.column_config.NumberColumn(format="%d", width="small"),
                                             cols["documents"]: st.column_config.NumberColumn(format="%d", width="small"),
                                             cols["forms"]: st.column_config.TextColumn(width="large"),
                                             cols["auto"]: st.column_config.CheckboxColumn(width="small")})
        st.caption(t("ent.select_hint"))
        d1, d2 = st.columns([1, 1])
        with d1.popover(t("ent.chart"), width="stretch"):
            ranked = sorted((r for r in rows if r["mentions"]), key=lambda r: -r["mentions"])[:25]
            keys = list(dict.fromkeys(r["category_name"] for r in ranked))
            charts.show(figures.Chart("barh", [{"entity": r["canonical_name"], "key": r["category_name"], "mentions": r["mentions"],
                                                 "category": i18n.category(r["category_name"])} for r in ranked],
                                      x="mentions", y="entity", colour_field="key", by_category=True,
                                      colours=charts.category_colours(keys), labels=charts.category_labels(keys),
                                      title=t("ent.chart.title", count=i18n.num(len(ranked))), x_title=t("ent.col.mentions"), y_title=""),
                        "cat_top", file_name="anvaya_most_mentioned_entities")
        d2.download_button(t("ent.csv"), frame.to_csv(index=False).encode("utf-8-sig"), "entity_frequency.csv", "text/csv",
                           key="cat_csv", width="stretch")
    selected_rows = list(getattr(getattr(picked, "selection", None), "rows", []) or [])
    chosen = [rows[i]["entity_id"] for i in selected_rows if i < len(rows)]
    by_id = {r["entity_id"]: r for r in rows}
    with right:
        if not chosen:
            st.markdown(f"<div class='anv-muted' style='padding:1rem 0'>{html.escape(t('ent.panel.empty'))}</div>", unsafe_allow_html=True)
        elif len(chosen) == 1:
            _side_panel(by_id[chosen[0]], theme_name, profile_tab_label)
        else:
            _bulk_actions(chosen, by_id, category_options)
    from ui import corrections_view
    corrections_view.catalogue_editor(profile_id, categories, [r["entity_id"] for r in rows])
    corrections_view.partial_marks_panel("catalogue")


# ------------------------------------------------------------------ profile tab
def appearance_rows(conn, entity_id: str) -> list[dict]:
    """Each mention of an entity as a position (0–100 %) through its document."""
    rows = conn.execute("""SELECT d.doc_id, d.title, p.sequence,
                                  (SELECT MAX(sequence) FROM passages p2 WHERE p2.doc_id = d.doc_id) AS last
                           FROM mentions m JOIN passages p ON p.passage_id = m.passage_id
                           JOIN documents d ON d.doc_id = m.doc_id AND d.deleted_at IS NULL
                           WHERE m.entity_id = ? AND m.deleted_at IS NULL ORDER BY d.doc_id, p.sequence""", (entity_id,)).fetchall()
    return [{"document": f"{r['doc_id']} · {r['title']}"[:48], "position": round(100 * r["sequence"] / max(r["last"] or 1, 1), 1)}
            for r in rows]


def _where_it_appears(eid: str, e: dict) -> None:
    t = i18n.t
    with db.get_connection() as conn:
        data = appearance_rows(conn, eid)
    if not data:
        return
    with st.expander(t("ent.where.title"), expanded=True):
        charts.show(figures.Chart("strip", data, x="position", y="document", x_max=100,
                                  colour=tokens.category_colour(e["category_name"], "Warm Ivory"),
                                  title=t("ent.where.chart", name=e["canonical_name"]),
                                  subtitle=f"{i18n.category(e['category_name'])} · {t('ent.panel.counts', mentions=i18n.num(e['mentions']), docs=i18n.num(e['documents']))}",
                                  x_title=t("ta.chart.percent"), y_title=""),
                    f"ent_where_{eid}", file_name=f"anvaya_{eid}_where_it_appears")


def render_profile(profile_id: int, categories) -> None:
    category_options = {c["name"]: c["category_id"] for c in categories}
    with db.get_connection() as conn:
        rows = ops.entity_frequency(conn, profile_id)
    if not rows:
        st.info(i18n.t("ent.none"))
        return
    by_id = {r["entity_id"]: r for r in rows}
    ids = list(by_id)
    default = st.session_state.get("profile_entity")
    eid = st.selectbox(i18n.t("ent.profile.pick"), ids, index=ids.index(default) if default in ids else 0,
                       format_func=lambda x: _label(by_id[x]), key="profile_entity_select")
    st.session_state["profile_entity"] = eid
    e = by_id[eid]
    with db.get_connection() as conn:
        per_doc = ops.mentions_per_document(conn, eid)
        rels = ops.relationships_for_entity(conn, eid)
        full = conn.execute("SELECT * FROM entities WHERE entity_id = ?", (eid,)).fetchone()
    with db.get_connection() as conn:
        bad = ops.suspicious_links(conn, eid)
        history = ops.entity_edit_history(conn, eid)
    if bad:
        with st.container(border=True):
            st.warning(f"⚠️ {sum(b['mentions'] for b in bad)} mention(s) in {len(bad)} written form(s) share nothing with this entity's names — "
                       "probably linked here by mistake: " + ", ".join(b["surface_form"] for b in bad[:20]))
            if st.button(i18n.t("ent.profile.return"), key=f"profile_return_{eid}",
                         help="Unlinks them and makes their suggestions pending again, so you can decide each word anew."):
                with db.get_connection() as conn:
                    ops.return_mentions_to_review(conn, [mid for b in bad for mid in b["mention_ids"]])
                st.rerun()
    m1, m2, m3, m4 = st.columns(4)
    m1.metric(i18n.t("ent.metric.mentions"), e["mentions"])
    m2.metric(i18n.t("ent.col.documents"), e["documents"])
    m3.metric(i18n.t("ent.profile.forms"), len(e["variants"]))
    m4.metric(i18n.t("dash.metric.relationships"), len(rels))
    _where_it_appears(eid, e)

    left, right = st.columns([1.2, 1])
    with left:
        with st.form(f"profile_edit_{eid}"):
            st.markdown(f"**{i18n.t('ent.profile.edit')}**")
            name = st.text_input(i18n.t("ent.profile.name"), value=full["canonical_name"])
            names = list(category_options)
            cat = st.selectbox(i18n.t("review.category"), names, format_func=i18n.category, index=names.index(e["category_name"]) if e["category_name"] in names else 0)
            aliases = st.text_input(i18n.t("ent.profile.aliases"), value=full["alt_names"] or "",
                                    help=i18n.t("ent.profile.aliases.help"))
            translit = st.text_input(i18n.t("ent.profile.translit"), value=full["transliteration"] or "")
            desc = st.text_area(i18n.t("ent.add.description"), value=full["description"] or "")
            notes = st.text_area(i18n.t("ent.profile.notes"), value=full["notes"] or "")
            if st.form_submit_button(i18n.t("common.save"), type="primary"):
                try:
                    with db.get_connection() as conn:
                        ops.update_entity(conn, eid, canonical_name=name.strip(), category_id=category_options[cat], alt_names=aliases,
                                          transliteration=translit.strip() or None, description=desc.strip() or None, notes=notes.strip() or None)
                    st.success(i18n.t("msg.saved"))
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
        auto = st.toggle(i18n.t("ent.profile.auto"), value=bool(e["auto_suggest"]), key=f"profile_auto_{eid}")
        if auto != bool(e["auto_suggest"]):
            with db.get_connection() as conn:
                ops.set_auto_suggest(conn, [eid], auto)
            st.rerun()
        if history:
            with st.expander(f"Edit history ({len(history)})"):
                for h in history:
                    c1, c2 = st.columns([4, 1])
                    before = ", ".join(f"{k}: {v}" for k, v in h["old"].items() if h["new"].get(k) != v)
                    after = ", ".join(f"{k}: {v}" for k, v in h["new"].items() if h["old"].get(k) != v)
                    c1.markdown(f"<small>{h['timestamp'][:16]}</small><br>before — {html.escape(before or '(no change)')}<br>after — {html.escape(after or '(no change)')}",
                                unsafe_allow_html=True)
                    if c2.button("Restore 'before'", key=f"hist_{h['log_id']}"):
                        with db.get_connection() as conn:
                            ops.restore_entity_version(conn, eid, h["log_id"])
                        st.rerun()
        with st.container(border=True):
            st.markdown(f"**{i18n.t('ent.bulk.trash')}**")
            sure = st.checkbox(i18n.t("ent.profile.trash.confirm"), key=f"profile_trash_ok_{eid}")
            if st.button(i18n.t("ent.bulk.trash"), disabled=not sure, key=f"profile_trash_{eid}"):
                with db.get_connection() as conn:
                    ops.trash_entities(conn, [eid])
                st.session_state.pop("profile_entity", None)
                st.rerun()
    with right:
        st.markdown(f"**{i18n.t('ent.profile.forms_in_texts')}**")
        if e["variants"]:
            st.markdown(" · ".join(f"{html.escape(form)} **×{n}**" for form, n in e["variants"]))
            others_forms = [f for f, _ in e["variants"] if f != full["canonical_name"]]
            if others_forms:
                with st.expander("Rename to one of these forms"):
                    pick = st.selectbox("New canonical name", others_forms, key=f"canon_pick_{eid}")
                    if st.button("Rename (old name becomes an alias)", key=f"canon_{eid}"):
                        with db.get_connection() as conn:
                            ops.make_canonical(conn, eid, pick)
                        st.rerun()
            unlisted = [f for f, _ in e["variants"] if f != full["canonical_name"] and f not in [a.strip() for a in (full["alt_names"] or "").split(",")]]
            if unlisted and st.button(f"Add {len(unlisted)} written form(s) as aliases", key=f"alias_all_{eid}"):
                with db.get_connection() as conn:
                    ops.add_aliases(conn, eid, unlisted)
                st.rerun()
        else:
            st.caption(i18n.t("ent.profile.no_mentions"))
        with db.get_connection() as conn:
            place_rec = ops.get_external_data(conn, eid)
        if place_rec:
            with st.expander("🌍 Place data (Wikidata)", expanded=True):
                from ui.place_data_tab import render_record
                render_record(place_rec)
        if per_doc:
            st.markdown(f"**{i18n.t('ent.tab.documents')}**")
            st.dataframe(pd.DataFrame(per_doc), hide_index=True, width="stretch")
        if rels:
            st.markdown(f"**{i18n.t('dash.metric.relationships')}**")
            st.dataframe(pd.DataFrame(rels), hide_index=True, width="stretch")

    st.subheader(i18n.t("ent.metric.mentions"))
    forms = ["All forms"] + [f for f, _ in e["variants"]]
    fc1, fc2 = st.columns([2, 1])
    form = fc1.selectbox("Show", forms, key=f"mention_form_{eid}")
    pages = max(1, -(-(e["mentions"] if form == "All forms" else dict(e["variants"]).get(form, 0)) // PAGE_SIZE))
    page = fc2.number_input("Page", 1, pages, 1, key=f"mention_page_{eid}")
    with db.get_connection() as conn:
        mentions = ops.mentions_page(conn, eid, PAGE_SIZE, (page - 1) * PAGE_SIZE, None if form == "All forms" else form)
    others = [x for x in ids if x != eid]
    for m in mentions:
        with st.container(border=True):
            st.markdown(f"<small>{m['mention_id']} · {m['doc_id']} · {m['passage_id']}</small><br>{_snippet(m['plain_text'], m['char_start'], m['char_end'])}",
                        unsafe_allow_html=True)
            b1, b2, b3 = st.columns([2.5, 1, 1])
            target = b1.selectbox("Move this mention to", others, format_func=lambda x: _label(by_id[x]), key=f"mv_{m['mention_id']}",
                                  label_visibility="collapsed") if others else None
            if others and b2.button("Move", key=f"mvb_{m['mention_id']}"):
                with db.get_connection() as conn:
                    ops.reassign_mention(conn, m["mention_id"], target)
                st.rerun()
            if b3.button("Unlink", key=f"ul_{m['mention_id']}", help="Moves the mention to Trash; the text is unchanged."):
                with db.get_connection() as conn:
                    ops.trash_mention(conn, m["mention_id"])
                st.rerun()
    st.caption(f"Page {page} of {pages}.")


# ------------------------------------------------------------------ variants & merge tab
def render_variants(profile_id: int) -> None:
    with db.get_connection() as conn:
        rows = ops.entity_frequency(conn, profile_id)
        dismissed = ops.dismissed_variants(conn)
        cache = {}

        def shared(a, b):
            if (a, b) not in cache:
                cache[(a, b)] = ops.shared_document_count(conn, a, b)
            return cache[(a, b)]
        pairs = variants.suggest_groups(rows, shared_docs=shared)
        history = ops.merge_history(conn)
    by_id = {r["entity_id"]: r for r in rows}
    pairs = [p for p in pairs if tuple(sorted((p[0]["entity_id"], p[1]["entity_id"]))) not in dismissed]
    st.markdown(f"#### {i18n.t('ent.var.suggested')}")
    st.caption("Pairs in the same category whose names may be one entity: title or honorific added (দেব / দেবদা / দেববাবু), "
               "spelling (শিপ্টন্ / শিপটন), or a short form (দেব / দেবব্রত, only when both occur in the same document). Nothing is merged until you click.")
    if not pairs:
        st.info(i18n.t("ent.var.none"))
    badge = {"same": "🟢 same name", "spelling": "🟡 spelling variant", "short form": "🟠 short form — check"}
    for i, (a, b, strength, reason) in enumerate(pairs[:40]):
        with st.container(border=True):
            st.markdown(f"{badge[strength]} — **{html.escape(a['canonical_name'])}** ({a['mentions']}) ↔ **{html.escape(b['canonical_name'])}** ({b['mentions']})")
            st.caption(reason)
            keep_default = 0 if (a["mentions"], len(a["canonical_name"])) >= (b["mentions"], len(b["canonical_name"])) else 1
            c1, c2, c3 = st.columns([2, 1, 1])
            keep = c1.radio(i18n.t("ent.var.keep"), [a["entity_id"], b["entity_id"]], index=keep_default, horizontal=True,
                            format_func=lambda x: by_id[x]["canonical_name"], key=f"var_keep_{a['entity_id']}_{b['entity_id']}")
            if c2.button("Merge", type="primary", key=f"var_merge_{a['entity_id']}_{b['entity_id']}"):
                with db.get_connection() as conn:
                    ops.merge_entities(conn, keep, [b["entity_id"] if keep == a["entity_id"] else a["entity_id"]])
                st.rerun()
            if c3.button(i18n.t("ent.var.different"), key=f"var_no_{a['entity_id']}_{b['entity_id']}"):
                with db.get_connection() as conn:
                    ops.dismiss_variant(conn, a["entity_id"], b["entity_id"])
                st.rerun()
    if len(pairs) > 40:
        st.caption(f"{len(pairs) - 40} more suggestion(s) appear as you resolve these.")

    st.markdown(f"#### {i18n.t('ent.var.manual')}")
    if len(rows) >= 2:
        ids = list(by_id)
        target = st.selectbox(i18n.t("ent.var.main"), ids, format_func=lambda x: _label(by_id[x]), key="mm_target")
        sources = st.multiselect(i18n.t("ent.var.sources"), [x for x in ids if x != target], format_func=lambda x: _label(by_id[x]), key="mm_sources")
        if sources:
            st.caption(f"{sum(by_id[s]['mentions'] for s in sources)} mention(s) will move; the names "
                       + ", ".join(by_id[s]["canonical_name"] for s in sources) + " become aliases.")
        if st.button(i18n.t("ent.bulk.merge.go"), type="primary", disabled=not sources, key="mm_btn"):
            with db.get_connection() as conn:
                ops.merge_entities(conn, target, sources)
            st.rerun()
    _identifier_conflicts()
    st.markdown(f"#### {i18n.t('ent.var.history')}")
    if not history:
        st.caption(i18n.t("ent.var.no_history"))
    for h in history:
        c1, c2 = st.columns([4, 1])
        c1.markdown(f"{h['timestamp'][:16]} — **{html.escape(h['source_name'])}** → **{html.escape(h['target_name'])}** ({h['mentions']} mention(s))"
                    + (" · *undone*" if h["undone"] else ""))
        if not h["undone"] and c2.button("Undo", key=f"undo_{h['log_id']}"):
            try:
                with db.get_connection() as conn:
                    ops.undo_merge(conn, h["log_id"])
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
