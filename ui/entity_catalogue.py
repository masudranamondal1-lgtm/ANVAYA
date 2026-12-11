"""Entity Catalogue: frequency table, entity profile & editing, variants & merging."""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

from database import db, entity_ops as ops
from modules.bengali_nlp import variants

PAGE_SIZE = 20


def _label(e: dict) -> str:
    return f"{e['canonical_name']}  ·  {e['category_name']}  ·  {e['mentions']} mention(s)  [{e['entity_id']}]"


def _snippet(text: str, start, end, width=90) -> str:
    if start is None or end is None:
        return html.escape(text[: width * 2])
    a, b = max(0, start - width), min(len(text), end + width)
    return ("…" if a else "") + html.escape(text[a:start]) + "<mark>" + html.escape(text[start:end]) + "</mark>" + html.escape(text[end:b]) + ("…" if b < len(text) else "")


# ------------------------------------------------------------------ catalogue tab
def render_catalogue(profile_id: int, categories, documents) -> None:
    category_options = {c["name"]: c["category_id"] for c in categories}
    doc_labels = {"All documents": None}
    doc_labels.update({f"{d['doc_id']} — {d['title'] or 'Untitled'}": d["doc_id"] for d in documents})
    c1, c2, c3, c4 = st.columns([2, 1.2, 1.6, 1.4])
    search = c1.text_input("Search name, alias or written form", key="cat_search")
    cat_filter = c2.selectbox("Category", ["All"] + list(category_options), key="cat_filter")
    doc_label = c3.selectbox("Count mentions in", list(doc_labels), key="cat_doc")
    scope = c4.selectbox("Show", ["Mentioned in these documents", "All entities", "Never mentioned"], key="cat_scope",
                         help="Entities belong to the taxonomy profile, not to a document: entities created for deleted documents stay until you trash them.")
    with db.get_connection() as conn:
        rows = ops.entity_frequency(conn, profile_id, doc_labels[doc_label])
    unmentioned = [r["entity_id"] for r in rows if not r["mentions"]]
    if scope == "Mentioned in these documents":
        rows = [r for r in rows if r["mentions"]]
    elif scope == "Never mentioned":
        rows = [r for r in rows if not r["mentions"]]
    if unmentioned and doc_labels[doc_label] is None:
        with st.expander(f"🧹 {len(unmentioned)} entit{'y has' if len(unmentioned) == 1 else 'ies have'} no mention in any active document"):
            st.caption("Often seed entities or entities from deleted documents. They still steer automatic suggestions.")
            ok = st.checkbox(f"Yes, move all {len(unmentioned)} to Trash", key="cat_trash_unmentioned_ok")
            if st.button("Move unmentioned entities to Trash", disabled=not ok, key="cat_trash_unmentioned"):
                with db.get_connection() as conn:
                    ops.trash_entities(conn, unmentioned)
                st.rerun()
    if search.strip():
        q = search.strip().lower()
        rows = [r for r in rows if q in r["canonical_name"].lower() or q in r["alt_names"].lower() or q in r["variant_summary"].lower()]
    if cat_filter != "All":
        rows = [r for r in rows if r["category_name"] == cat_filter]
    m1, m2, m3 = st.columns(3)
    m1.metric("Entities shown", len(rows))
    m2.metric("Mentions", sum(r["mentions"] for r in rows))
    m3.metric("Never mentioned", sum(1 for r in rows if not r["mentions"]))
    if not rows:
        if scope == "Mentioned in these documents" and not search.strip() and cat_filter == "All":
            st.info("No entity has a linked mention in these documents yet. Entities appear here once you create or link them in "
                    "AI Candidate Review → Review by word (or in Manual Annotation). Choose Show → All entities to see entities without mentions.")
        else:
            st.info("No entities match these filters.")
        return
    frame = pd.DataFrame([{"select": False, "entity_id": r["entity_id"], "name": r["canonical_name"], "category": r["category_name"],
                           "mentions": r["mentions"], "documents": r["documents"], "written forms (frequency)": r["variant_summary"],
                           "aliases": r["alt_names"], "auto-suggest": bool(r["auto_suggest"])} for r in rows])
    edited = st.data_editor(frame, hide_index=True, width="stretch", key="cat_table",
                            disabled=[c for c in frame.columns if c != "select"],
                            column_config={"select": st.column_config.CheckboxColumn("✓", width="small"),
                                           "mentions": st.column_config.NumberColumn(format="%d"),
                                           "written forms (frequency)": st.column_config.TextColumn(width="large")})
    chosen = edited.loc[edited["select"], "entity_id"].tolist()
    top = frame[frame["mentions"] > 0].head(25)
    if not top.empty:
        with st.expander("Frequency chart (top 25)"):
            st.bar_chart(top.set_index("name")["mentions"], horizontal=True)
    st.download_button("Download this table (CSV)", frame.drop(columns=["select"]).to_csv(index=False).encode("utf-8-sig"),
                       "entity_frequency.csv", "text/csv", key="cat_csv")
    st.markdown(f"**Selected: {len(chosen)}**")
    if not chosen:
        st.caption("Tick rows in the ✓ column to merge, re-categorise or move several entities at once.")
        return
    by_id = {r["entity_id"]: r for r in rows}
    a1, a2, a3, a4 = st.columns(4)
    with a4.container(border=True):
        st.markdown("**Automatic suggestion**")
        st.caption("Off = recognition no longer proposes every occurrence of this name (useful for generic words like নদী).")
        on = st.radio("Suggest automatically", ["Off", "On"], horizontal=True, key="cat_bulk_auto")
        if st.button("Apply", key="cat_bulk_auto_btn"):
            with db.get_connection() as conn:
                ops.set_auto_suggest(conn, chosen, on == "On")
            st.rerun()
    with a1.container(border=True):
        st.markdown("**Merge selected**")
        if len(chosen) < 2:
            st.caption("Select two or more.")
        else:
            keep = st.selectbox("Keep as the main entity", chosen, format_func=lambda x: _label(by_id[x]), key="cat_merge_keep")
            st.caption("The others become aliases; their mentions and relationships move to it. Undo is available under Variants & merge.")
            if st.button("Merge", type="primary", key="cat_merge_btn"):
                with db.get_connection() as conn:
                    ops.merge_entities(conn, keep, [x for x in chosen if x != keep])
                st.success("Merged.")
                st.rerun()
    with a2.container(border=True):
        st.markdown("**Change category**")
        new_cat = st.selectbox("New category", list(category_options), key="cat_bulk_cat")
        if st.button("Apply category", key="cat_bulk_cat_btn"):
            with db.get_connection() as conn:
                ops.set_category(conn, chosen, category_options[new_cat])
            st.rerun()
    with a3.container(border=True):
        st.markdown("**Move to Trash**")
        sure = st.checkbox(f"Yes, move {len(chosen)} entit{'y' if len(chosen) == 1 else 'ies'}", key="cat_bulk_trash_ok")
        st.caption("Mentions are kept; restore from Trash & Recovery.")
        if st.button("Move to Trash", disabled=not sure, key="cat_bulk_trash_btn"):
            with db.get_connection() as conn:
                ops.trash_entities(conn, chosen)
            st.rerun()


# ------------------------------------------------------------------ profile tab
def render_profile(profile_id: int, categories) -> None:
    category_options = {c["name"]: c["category_id"] for c in categories}
    with db.get_connection() as conn:
        rows = ops.entity_frequency(conn, profile_id)
    if not rows:
        st.info("No entities yet.")
        return
    by_id = {r["entity_id"]: r for r in rows}
    ids = list(by_id)
    default = st.session_state.get("profile_entity")
    eid = st.selectbox("Entity (type to search)", ids, index=ids.index(default) if default in ids else 0,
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
            if st.button("Return these mentions to the review queue", key=f"profile_return_{eid}",
                         help="Unlinks them and makes their suggestions pending again, so you can decide each word anew."):
                with db.get_connection() as conn:
                    ops.return_mentions_to_review(conn, [mid for b in bad for mid in b["mention_ids"]])
                st.rerun()
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Mentions", e["mentions"])
    m2.metric("Documents", e["documents"])
    m3.metric("Written forms", len(e["variants"]))
    m4.metric("Relationships", len(rels))

    left, right = st.columns([1.2, 1])
    with left:
        with st.form(f"profile_edit_{eid}"):
            st.markdown("**Edit entity**")
            name = st.text_input("Canonical name", value=full["canonical_name"])
            names = list(category_options)
            cat = st.selectbox("Category", names, index=names.index(e["category_name"]) if e["category_name"] in names else 0)
            aliases = st.text_input("Alternative names / variants (comma-separated)", value=full["alt_names"] or "",
                                    help="Every alias is used by recognition as a known form of this entity.")
            translit = st.text_input("Transliteration", value=full["transliteration"] or "")
            desc = st.text_area("Description", value=full["description"] or "")
            notes = st.text_area("Research notes", value=full["notes"] or "")
            if st.form_submit_button("Save changes", type="primary"):
                try:
                    with db.get_connection() as conn:
                        ops.update_entity(conn, eid, canonical_name=name.strip(), category_id=category_options[cat], alt_names=aliases,
                                          transliteration=translit.strip() or None, description=desc.strip() or None, notes=notes.strip() or None)
                    st.success("Saved.")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
        auto = st.toggle("Suggest this entity automatically during recognition", value=bool(e["auto_suggest"]), key=f"profile_auto_{eid}")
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
            st.markdown("**Move to Trash**")
            sure = st.checkbox("Yes, move this entity to Trash", key=f"profile_trash_ok_{eid}")
            if st.button("Move to Trash", disabled=not sure, key=f"profile_trash_{eid}"):
                with db.get_connection() as conn:
                    ops.trash_entities(conn, [eid])
                st.session_state.pop("profile_entity", None)
                st.rerun()
    with right:
        st.markdown("**Written forms in the texts**")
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
            st.caption("No mentions yet.")
        with db.get_connection() as conn:
            place_rec = ops.get_external_data(conn, eid)
        if place_rec:
            with st.expander("🌍 Place data (Wikidata)", expanded=True):
                from ui.place_data_tab import render_record
                render_record(place_rec)
        if per_doc:
            st.markdown("**Per document**")
            st.dataframe(pd.DataFrame(per_doc), hide_index=True, width="stretch")
        if rels:
            st.markdown("**Relationships**")
            st.dataframe(pd.DataFrame(rels), hide_index=True, width="stretch")

    st.subheader("Mentions")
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
    st.markdown("#### Suggested variants")
    st.caption("Pairs in the same category whose names may be one entity: title or honorific added (দেব / দেবদা / দেববাবু), "
               "spelling (শিপ্টন্ / শিপটন), or a short form (দেব / দেবব্রত, only when both occur in the same document). Nothing is merged until you click.")
    if not pairs:
        st.info("No variant suggestions right now.")
    badge = {"same": "🟢 same name", "spelling": "🟡 spelling variant", "short form": "🟠 short form — check"}
    for i, (a, b, strength, reason) in enumerate(pairs[:40]):
        with st.container(border=True):
            st.markdown(f"{badge[strength]} — **{html.escape(a['canonical_name'])}** ({a['mentions']}) ↔ **{html.escape(b['canonical_name'])}** ({b['mentions']})")
            st.caption(reason)
            keep_default = 0 if (a["mentions"], len(a["canonical_name"])) >= (b["mentions"], len(b["canonical_name"])) else 1
            c1, c2, c3 = st.columns([2, 1, 1])
            keep = c1.radio("Keep as main name", [a["entity_id"], b["entity_id"]], index=keep_default, horizontal=True,
                            format_func=lambda x: by_id[x]["canonical_name"], key=f"var_keep_{a['entity_id']}_{b['entity_id']}")
            if c2.button("Merge", type="primary", key=f"var_merge_{a['entity_id']}_{b['entity_id']}"):
                with db.get_connection() as conn:
                    ops.merge_entities(conn, keep, [b["entity_id"] if keep == a["entity_id"] else a["entity_id"]])
                st.rerun()
            if c3.button("Not the same", key=f"var_no_{a['entity_id']}_{b['entity_id']}"):
                with db.get_connection() as conn:
                    ops.dismiss_variant(conn, a["entity_id"], b["entity_id"])
                st.rerun()
    if len(pairs) > 40:
        st.caption(f"{len(pairs) - 40} more suggestion(s) appear as you resolve these.")

    st.markdown("#### Merge manually")
    if len(rows) >= 2:
        ids = list(by_id)
        target = st.selectbox("Main entity (keeps its name and ID)", ids, format_func=lambda x: _label(by_id[x]), key="mm_target")
        sources = st.multiselect("Merge these into it", [x for x in ids if x != target], format_func=lambda x: _label(by_id[x]), key="mm_sources")
        if sources:
            st.caption(f"{sum(by_id[s]['mentions'] for s in sources)} mention(s) will move; the names "
                       + ", ".join(by_id[s]["canonical_name"] for s in sources) + " become aliases.")
        if st.button("Merge selected", type="primary", disabled=not sources, key="mm_btn"):
            with db.get_connection() as conn:
                ops.merge_entities(conn, target, sources)
            st.rerun()
    st.markdown("#### Merge history")
    if not history:
        st.caption("No merges yet.")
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
