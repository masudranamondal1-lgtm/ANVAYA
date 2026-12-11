"""AI Candidate Review: review by word (grouped), and the decisions/corrections panel."""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

from database import db, entity_ops as ops, lexicon
from modules.bengali_nlp import variants
from modules.bengali_nlp.morphology.suffixes import suffix_splits

DECISIONS = ["Create new entity", "Link to existing entity", "Reject (not an entity)", "Reject and never suggest this word again"]


def _mark(text, start, end, width=110):
    a, b = max(0, start - width), min(len(text), end + width)
    return ("…" if a else "") + html.escape(text[a:start]) + "<mark>" + html.escape(text[start:end]) + "</mark>" + html.escape(text[end:b]) + ("…" if b < len(text) else "")


def _span_options(surface: str) -> dict[str, tuple[int, int]]:
    """Ways to shorten the suggestion: whole text, without a suffix, one word of a phrase. Values are (rel_start, rel_end)."""
    opts = {surface: (0, len(surface))}
    for stem, sfx, label, kind in suffix_splits(surface):
        opts.setdefault(stem, (0, len(stem)))
    if surface.endswith("্"):
        opts.setdefault(surface[:-1], (0, len(surface) - 1))
    pos = 0
    words = surface.split(" ")
    if len(words) > 1:
        for i, w in enumerate(words):
            opts.setdefault(w, (pos, pos + len(w)))
            if i < len(words) - 1:
                rest = " ".join(words[i + 1:])
                opts.setdefault(rest, (pos + len(w) + 1, len(surface)))
            pos += len(w) + 1
        opts.setdefault(" ".join(words[:-1]), (0, len(" ".join(words[:-1]))))
    return {k: v for k, v in opts.items() if k.strip()}


def render_grouped(doc_id: str, profile_id: int, categories, min_conf: float) -> None:
    with db.get_connection() as conn:
        groups = ops.pending_groups(conn, doc_id, min_conf)
        entities = [dict(e) for e in db.get_entities(conn, profile_id)]
    if not groups:
        st.info("Nothing pending at this confidence level.")
        return
    cat_name = {c["category_id"]: c["name"] for c in categories}
    st.caption(f"{len(groups)} different word(s), {sum(g['n'] for g in groups)} occurrence(s). One decision applies to every occurrence of the word in this document.")
    with st.expander("Overview of pending words", expanded=False):
        st.dataframe(pd.DataFrame([{"word": g["surface_form"], "occurrences": g["n"], "suggested category": cat_name.get(g["category_id"], "—"),
                                    "confidence": round(g["confidence"] or 0, 2), "method": g["methods"]} for g in groups]),
                     hide_index=True, width="stretch", height=260)
    by_form = {g["surface_form"]: g for g in groups}
    form = st.selectbox("Word to decide (type to search)", list(by_form), key=f"grp_word_{doc_id}",
                        format_func=lambda f: f"{f}  ·  {by_form[f]['n']}×  ·  {cat_name.get(by_form[f]['category_id'], '—')}  ·  {round(by_form[f]['confidence'] or 0, 2)}")
    g = by_form[form]
    with db.get_connection() as conn:
        samples = ops.group_samples(conn, doc_id, form)
    with st.container(border=True):
        st.markdown(f"### {html.escape(form)}  <small>{g['n']} occurrence(s) · {html.escape(g['methods'] or '')}</small>", unsafe_allow_html=True)
        if samples and samples[0]["contextual_evidence"]:
            st.caption(samples[0]["contextual_evidence"])
        for s in samples:
            st.markdown(f"<div style='margin:.2em 0;line-height:1.7'>{_mark(s['plain_text'], s['char_start'], s['char_end'])}</div>", unsafe_allow_html=True)
        if g["n"] > len(samples):
            st.caption(f"… and {g['n'] - len(samples)} more.")
        spans = _span_options(form)
        span = st.selectbox("Text to link (you can drop a suffix — bibhakti / pratyay — or a word)", list(spans), key=f"grp_span_{doc_id}_{form}")
        rel_start, rel_end = spans[span]
        match_id, match_how = variants.match_entity(span, entities)
        decision = st.radio("Decision", DECISIONS, index=1 if match_id else 0, horizontal=True, key=f"grp_dec_{doc_id}_{form}_{match_id}")
        cat_names = [c["name"] for c in categories]
        target = None
        with db.get_connection() as conn:
            lex_entry = lexicon.lookup(conn, profile_id, span)
        if decision == "Create new entity":
            if lex_entry:
                st.caption(f"From the lexicon: {lex_entry['group_label'] or ''} {('· ' + lex_entry['scientific_name']) if lex_entry['scientific_name'] else ''} "
                           f"{('· Wikidata ' + lex_entry['wikidata_id']) if lex_entry['wikidata_id'] else ''}")
            c1, c2 = st.columns([1.4, 1])
            name = c1.text_input("Entity name", value=variants.base_name(span) if g["methods"] and "fused" in g["methods"] else span,
                                 key=f"grp_name_{doc_id}_{form}_{span}")
            default_cat = cat_name.get(g["category_id"])
            cat = c2.selectbox("Category", cat_names, index=cat_names.index(default_cat) if default_cat in cat_names else 0, key=f"grp_cat_{doc_id}_{form}")
            aliases = st.text_input("Other names / variants (comma-separated, optional)", value="" if span == form else form, key=f"grp_alias_{doc_id}_{form}_{span}")
            if match_id:
                st.warning(f"An entity with a matching name exists ({match_how}). Consider linking instead.")
        elif decision == "Link to existing entity":
            ids = [e["entity_id"] for e in entities]
            by_id = {e["entity_id"]: e for e in entities}
            if not ids:
                st.info("No entities yet — choose Create new entity.")
            else:
                target = st.selectbox("Existing entity", ids, index=ids.index(match_id) if match_id in ids else None, placeholder="Choose the entity…",
                                      format_func=lambda x: f"{by_id[x]['canonical_name']} · {by_id[x]['category_name']} [{x}]",
                                      key=f"grp_target_{doc_id}_{form}_{span}")
                if match_id and target == match_id:
                    st.caption(f"Preselected: {match_how}.")
        label = {"Create new entity": f"Create entity and link all {g['n']}", "Link to existing entity": f"Link all {g['n']}",
                 "Reject (not an entity)": f"Reject all {g['n']}", "Reject and never suggest this word again": f"Reject all {g['n']} and stop suggesting '{form}'"}[decision]
        if st.button(label, type="primary", key=f"grp_apply_{doc_id}_{form}"):
            try:
                with db.get_connection() as conn:
                    if decision.startswith("Reject"):
                        n = ops.reject_group(conn, doc_id, form, never_again=decision.endswith("again"))
                        msg = f"Rejected {n} occurrence(s) of '{form}'."
                    else:
                        if decision == "Create new entity":
                            alias_text = ", ".join(a.strip() for a in aliases.split(",") if a.strip() and a.strip() != name.strip()) or None
                            desc = None
                            if lex_entry and (lex_entry["scientific_name"] or lex_entry["wikidata_id"]):
                                desc = "; ".join(x for x in (lex_entry["scientific_name"] and f"Scientific name: {lex_entry['scientific_name']}",
                                                              lex_entry["wikidata_id"] and f"Wikidata: {lex_entry['wikidata_id']}") if x)
                            target = ops.create_entity(conn, profile_id, name, dict((c["name"], c["category_id"]) for c in categories)[cat], alias_text, desc)
                            if lex_entry and lex_entry["wikidata_id"]:
                                db.init_external_authorities(conn)
                                auth = conn.execute("SELECT authority_id FROM external_authorities WHERE namespace = 'wikidata'").fetchone()
                                if auth:
                                    db.add_entity_identifier(conn, target, auth[0], lex_entry["wikidata_id"],
                                                             f"http://www.wikidata.org/entity/{lex_entry['wikidata_id']}", lex_entry["term"],
                                                             researcher_note="From the Wikidata lexicon seed")
                        if not target:
                            raise ValueError("Choose the entity to link to.")
                        linked, skipped = ops.accept_candidates_by_surface(conn, doc_id, form, target, rel_start, rel_end, span)
                        msg = f"Linked {linked} occurrence(s) of '{span}'." + (f" {skipped} left pending." if skipped else "")
                st.session_state["ai_review_flash"] = msg
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))


def render_decisions(doc_id: str, profile_id: int) -> None:
    with db.get_connection() as conn:
        summary = ops.decision_summary(conn, doc_id)
        never = ops.suppressed_forms(conn)
        links = [dict(r) for r in conn.execute("""
            SELECT e.entity_id, e.canonical_name, COUNT(*) AS mentions, COUNT(DISTINCT m.surface_form) AS forms
            FROM mentions m JOIN entities e ON e.entity_id = m.entity_id
            WHERE m.doc_id = ? AND m.deleted_at IS NULL GROUP BY e.entity_id ORDER BY mentions DESC""", (doc_id,))]
        suspicious = {l["entity_id"]: ops.suspicious_links(conn, l["entity_id"]) for l in links}
    st.markdown("#### Links made in this document")
    if not links:
        st.caption("No mentions linked yet.")
    for l in links:
        bad = suspicious[l["entity_id"]]
        c1, c2 = st.columns([3.2, 1.4])
        c1.markdown(f"**{html.escape(l['canonical_name'])}** [{l['entity_id']}] — {l['mentions']} mention(s), {l['forms']} written form(s)"
                    + (f"  ⚠️ **{len(bad)} form(s) unlike its name:** " + ", ".join(html.escape(b['surface_form']) for b in bad[:12]) if bad else ""))
        if bad and c2.button("Return these to review", key=f"dec_ret_{l['entity_id']}",
                             help="Unlinks the mentions whose text shares nothing with this entity's names and puts them back in the queue."):
            with db.get_connection() as conn:
                n = ops.return_mentions_to_review(conn, [mid for b in bad for mid in b["mention_ids"]])
            st.session_state["ai_review_flash"] = f"{n} mention(s) returned to the review queue."
            st.rerun()

    st.markdown("#### Rejected words")
    rejected = [s for s in summary if s["rejected"]]
    if not rejected:
        st.caption("Nothing rejected in this document.")
    else:
        st.caption("A rejection only closes those suggestions. Restore a word to put all its rejected occurrences back in the queue.")
        frame = pd.DataFrame([{"restore": False, "word": s["surface_form"], "rejected": s["rejected"], "accepted": s["accepted"],
                               "pending": s["pending"]} for s in rejected])
        edited = st.data_editor(frame, hide_index=True, width="stretch", key=f"dec_rej_{doc_id}", height=300,
                                disabled=["word", "rejected", "accepted", "pending"],
                                column_config={"restore": st.column_config.CheckboxColumn("↺", width="small")})
        chosen = edited.loc[edited["restore"], "word"].tolist()
        contradictory = [s["surface_form"] for s in rejected if s["accepted"] or s["pending"]]
        b1, b2 = st.columns(2)
        if b1.button(f"Restore {len(chosen)} ticked word(s) to pending", disabled=not chosen, key=f"dec_rest_{doc_id}"):
            with db.get_connection() as conn:
                n = sum(ops.restore_rejected(conn, doc_id, w) for w in chosen)
            st.session_state["ai_review_flash"] = f"{n} suggestion(s) are pending again."
            st.rerun()
        if contradictory and b2.button(f"Restore the {len(contradictory)} word(s) that are partly rejected and partly accepted or pending",
                                       key=f"dec_contra_{doc_id}",
                                       help="Usually a sign that 'Reject all' was used after linking or keeping one occurrence."):
            with db.get_connection() as conn:
                n = sum(ops.restore_rejected(conn, doc_id, w) for w in contradictory)
            st.session_state["ai_review_flash"] = f"{n} suggestion(s) are pending again."
            st.rerun()

    st.markdown("#### Words never to suggest")
    if not never:
        st.caption("Empty. Use 'Reject and never suggest this word again' for words that are never entities.")
    else:
        drop = st.multiselect("Allow these to be suggested again", never, key="dec_never")
        if st.button("Allow again", disabled=not drop, key="dec_never_btn"):
            with db.get_connection() as conn:
                for f in drop:
                    ops.unsuppress_form(conn, f)
            st.rerun()
