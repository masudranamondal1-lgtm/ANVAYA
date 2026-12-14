"""Relationship management: create, suggest from co-occurrence, browse/edit/delete, manage types."""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

from database import db, entity_ops as ops
from utils import i18n

ASSESSMENTS = ["unassessed", "tentative", "supported", "strong", "contested", "rejected"]
VERIFICATION = ["unverified", "checked", "corroborated", "contested", "rejected"]


def _entity_picker(label, rows, key, categories, default=None, exclude=None):
    cats = ["All categories"] + sorted({r["category_name"] for r in rows})
    c1, c2 = st.columns([1, 2.2])
    cat = c1.selectbox(i18n.tr('{label}: category', label=label), cats, key=f"{key}_cat",
                       format_func=lambda c: i18n.tr("All categories") if c == "All categories" else i18n.category(c))
    pool = [r for r in rows if (cat == "All categories" or r["category_name"] == cat) and r["entity_id"] != exclude]
    if not pool:
        c2.info(i18n.tr('No entity in this category.'))
        return None
    ids = [r["entity_id"] for r in pool]
    by_id = {r["entity_id"]: r for r in pool}
    idx = ids.index(default) if default in ids else 0
    return c2.selectbox(label, ids, index=idx, key=key,
                        format_func=lambda x: f"{by_id[x]['canonical_name']} · {by_id[x]['category_name']} · {by_id[x]['mentions']}× [{x}]")


def profile_id_for(conn, entity_id):
    return conn.execute("SELECT profile_id FROM entities WHERE entity_id = ?", (entity_id,)).fetchone()[0]


def _doc_options(documents):
    opts = {"🌐 Not tied to one document": None}
    opts.update({f"{d['doc_id']} — {d['title'] or 'Untitled'}": d["doc_id"] for d in documents})
    return opts


def render(profile_id: int, documents) -> None:
    with db.get_connection() as conn:
        rows = ops.entity_frequency(conn, profile_id)
        types = ops.relationship_type_usage(conn, profile_id)
    tab_add, tab_suggest, tab_browse, tab_types, tab_all = st.tabs([i18n.tr('➕ Add relationship'), i18n.tr('💡 Suggestions (co-occurrence)'), i18n.tr('📋 Browse, edit & delete'), i18n.tr('🏷️ Relationship types'), i18n.tr('All relationships')])
    with tab_all:
        _render_all()
    with tab_types:
        _render_types(profile_id, types)
    if len(rows) < 2:
        for t in (tab_add, tab_suggest, tab_browse):
            with t:
                st.info(i18n.tr('Register at least two entities in the Entity Catalogue first.'))
        return
    if not types:
        for t in (tab_add, tab_suggest, tab_browse):
            with t:
                st.info(i18n.tr('Create a relationship type first (tab 🏷️ Relationship types).'))
        return
    with tab_add:
        _render_add(rows, types, documents)
    with tab_suggest:
        _render_suggestions(profile_id, types, documents)
    with tab_browse:
        _render_browse(rows, types, documents)


def _render_all() -> None:
    """Every active relationship in one read-only table, with a count per type and a download."""
    import pandas as pd
    with db.get_connection() as conn:
        rels = [dict(r) for r in db.get_relationships(conn)]
    if not rels:
        st.info(i18n.tr('No relationships yet. Add one in ➕ Add relationship or 💡 Suggestions.'))
        return
    df = pd.DataFrame([{i18n.tr("Source"): r["source_name"], i18n.tr("Type"): r["type_name"], i18n.tr("Target"): r["target_name"],
                        i18n.tr("Document"): r["doc_id"] or "", i18n.tr("Confidence"): r["confidence"] or "", i18n.tr("Description"): r["description"] or ""} for r in rels])
    st.metric(i18n.tr("Relationships"), len(df))
    counts = df[i18n.tr("Type")].value_counts()
    st.caption(" · ".join(f"{k}: {v}" for k, v in counts.items()))
    q = st.text_input(i18n.tr("Search"), key="ra_all_q")
    if q.strip():
        df = df[df.apply(lambda row: q.strip().lower() in " ".join(map(str, row.values)).lower(), axis=1)]
    st.dataframe(df, hide_index=True, width="stretch")
    st.download_button(i18n.tr("Download as CSV"), df.to_csv(index=False).encode("utf-8-sig"), "anvaya_relationships.csv", mime="text/csv", key="ra_all_dl")


# ------------------------------------------------------------------ add
def _render_add(rows, types, documents):
    type_by_id = {t["type_id"]: t for t in types}
    st.caption(i18n.tr('Entities are listed most-mentioned first. Choose a category to narrow the list.'))
    src = _entity_picker(i18n.tr("Source entity"), rows, "ra_src", None)
    tgt = _entity_picker(i18n.tr("Target entity"), rows, "ra_tgt", None, exclude=src)
    NEW = "__new__"
    type_ids = sorted(type_by_id, key=lambda t: ((type_by_id[t]["group_name"] or "").lower(), type_by_id[t]["name"]))
    type_id = st.selectbox(i18n.tr('Relationship type'), type_ids + [NEW], key="ra_type",
                           format_func=lambda t: "➕ New relationship type…" if t == NEW else
                           f"{type_by_id[t]['group_name'] or 'General'} › {type_by_id[t]['name']}" + ("" if type_by_id[t]["directed"] else " (undirected)")
                           + (f" — {type_by_id[t]['description']}" if type_by_id[t]["description"] else ""))
    new_type = None
    if type_id == NEW:
        n1, n2, n3 = st.columns([1.3, 1, 0.8])
        new_type = (n1.text_input(i18n.tr('Type name'), key="ra_newtype_name", placeholder=i18n.tr('e.g. spouse_of, works_for')),
                    n2.text_input(i18n.tr('Group'), value="General", key="ra_newtype_group"),
                    n3.checkbox(i18n.tr('Directed'), value=True, key="ra_newtype_dir"))
    if src and tgt and type_id != NEW:
        names = {r["entity_id"]: r["canonical_name"] for r in rows}
        arrow = "→" if type_by_id[type_id]["directed"] else "↔"
        st.markdown(f"**{html.escape(names[src])}** {arrow} *{html.escape(type_by_id[type_id]['name'])}* {arrow} **{html.escape(names[tgt])}**")
    desc = st.text_area(i18n.tr('Description / interpretation'), key="ra_desc")
    c1, c2 = st.columns(2)
    assessment = c1.selectbox(i18n.tr('Research assessment'), ASSESSMENTS, key="ra_asmt")
    doc_opts = _doc_options(documents)
    doc_label = c2.selectbox(i18n.tr('Document'), list(doc_opts), key="ra_doc")
    evidence_pid = None
    if src and tgt and src != tgt:
        with db.get_connection() as conn:
            shared = ops.shared_passages(conn, src, tgt, doc_opts[doc_label])
        if shared:
            choices = [None] + [p["passage_id"] for p in shared]
            text_of = {p["passage_id"]: p for p in shared}
            evidence_pid = st.selectbox(i18n.tr('Evidence passage ({n_shared} passage(s) mention both)', n_shared=len(shared)), choices, key="ra_ev",
                                        format_func=lambda x: "— none —" if x is None else f"{text_of[x]['doc_id']} · {text_of[x]['plain_text'][:110]}…")
        else:
            st.caption(i18n.tr('No passage mentions both entities yet; you can attach evidence later in Browse, edit & delete.'))
    if st.button(i18n.tr('Save relationship'), type="primary", key="ra_save"):
        if not src or not tgt:
            st.error(i18n.tr('Choose both entities.'))
        elif src == tgt:
            st.error(i18n.tr('Source and target must be different entities.'))
        else:
            try:
                with db.get_connection() as conn:
                    if type_id == NEW:
                        from database import taxonomy_packs
                        type_id = taxonomy_packs.create_relationship_type(conn, profile_id_for(conn, src), new_type[0], new_type[1], new_type[2])
                    rid = ops.create_relationship(conn, src, tgt, type_id, desc.strip(), doc_id=doc_opts[doc_label],
                                                  assessment=assessment, evidence_passage_id=evidence_pid)
                st.success(i18n.tr('Saved {rid}.', rid=rid))
            except ValueError as exc:
                st.error(str(exc))


# ------------------------------------------------------------------ suggestions
def _render_suggestions(profile_id, types, documents):
    st.caption(i18n.tr('Entities mentioned together in the same passage. A suggestion is only a pointer: you choose the type, and the shared passage is attached as evidence.'))
    doc_opts = {i18n.t("ent.all_docs"): None}
    doc_opts.update({f"{d['doc_id']} — {d['title'] or i18n.tr('Untitled')}": d["doc_id"] for d in documents})
    c1, c2 = st.columns([2, 1])
    doc_label = c1.selectbox(i18n.tr('Where'), list(doc_opts), key="rs_doc")
    min_count = c2.number_input(i18n.tr('Together in at least … passages'), 1, 500, 2, key="rs_min")
    with db.get_connection() as conn:
        pairs = ops.cooccurrence_pairs(conn, profile_id, doc_opts[doc_label], int(min_count), limit=40)
    if not pairs:
        st.info(i18n.tr('No unrelated co-occurring pairs at this threshold. Link more mentions in Candidate Review, or lower the threshold.'))
        return
    type_by_id = {t["type_id"]: t for t in types}
    default_type = next((t["type_id"] for t in types if t["name"] in ("connected_to", "associated_with")), types[0]["type_id"])
    for p in pairs:
        key = f"{p['a']}_{p['b']}"
        with st.container(border=True):
            st.markdown(f"**{html.escape(p['a_name'])}** <small>({p['a_category']})</small> & **{html.escape(p['b_name'])}** "
                        f"<small>({p['b_category']})</small> — together in **{p['passages']}** passage(s)", unsafe_allow_html=True)
            with db.get_connection() as conn:
                sample = conn.execute("SELECT plain_text FROM passages WHERE passage_id = ?", (p["sample"],)).fetchone()
            if sample:
                st.caption(sample["plain_text"][:260] + ("…" if len(sample["plain_text"]) > 260 else ""))
            c1, c2, c3, c4 = st.columns([1.6, 1.2, 1, 1])
            t = c1.selectbox(i18n.tr('Type'), list(type_by_id), index=list(type_by_id).index(default_type), key=f"rs_t_{key}",
                             format_func=lambda x: type_by_id[x]["name"], label_visibility="collapsed")
            flip = c2.checkbox(i18n.tr('{b_name} is the source', b_name=p['b_name']), key=f"rs_f_{key}")
            if c3.button(i18n.tr('Create'), type="primary", key=f"rs_c_{key}"):
                s, g = (p["b"], p["a"]) if flip else (p["a"], p["b"])
                try:
                    with db.get_connection() as conn:
                        ops.create_relationship(conn, s, g, t, "", doc_id=doc_opts[doc_label], assessment="tentative", evidence_passage_id=p["sample"])
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
            if c4.button(i18n.tr('Not related'), key=f"rs_d_{key}"):
                with db.get_connection() as conn:
                    ops.dismiss_cooccurrence(conn, p["a"], p["b"])
                st.rerun()


# ------------------------------------------------------------------ browse / edit / delete
def _render_browse(rows, types, documents):
    with db.get_connection() as conn:
        relations = [dict(r) for r in db.list_relationships(conn, scope="all")]
    if not relations:
        st.info(i18n.tr('No relationships yet. Add one in ➕ Add relationship or 💡 Suggestions.'))
        return
    names = {r["entity_id"]: r["canonical_name"] for r in rows}
    type_names = sorted({r["type_name"] for r in relations})
    c1, c2, c3, c4 = st.columns([1.6, 1.2, 1.2, 1.4])
    q = c1.text_input(i18n.tr('Search entity or description'), key="rb_q")
    tf = c2.selectbox(i18n.tr('Type'), ["All"] + type_names, key="rb_type")
    af = c3.selectbox(i18n.tr('Assessment'), ["All"] + ASSESSMENTS, key="rb_asmt")
    doc_opts = {"All": "__all__", "Not tied to a document": None}
    doc_opts.update({d["doc_id"]: d["doc_id"] for d in documents})
    df_ = c4.selectbox(i18n.tr('Document'), list(doc_opts), key="rb_doc")
    view = [r for r in relations
            if (not q.strip() or q.strip().lower() in f"{r['source_name']} {r['target_name']} {r['description'] or ''}".lower())
            and (tf == "All" or r["type_name"] == tf)
            and (af == "All" or (r["research_assessment"] or "unassessed") == af)
            and (doc_opts[df_] == "__all__" or r["doc_id"] == doc_opts[df_])]
    st.caption(i18n.tr('{n_view} of {n_relations} relationship(s).', n_view=len(view), n_relations=len(relations)))
    if not view:
        return
    frame = pd.DataFrame([{"select": False, "id": r["relationship_id"], "source": r["source_name"], "type": r["type_name"],
                           "target": r["target_name"], "assessment": r["research_assessment"] or "unassessed",
                           "evidence": r["evidence_count"], "document": r["doc_id"] or "—", "description": r["description"] or ""} for r in view])
    edited = st.data_editor(frame, hide_index=True, width="stretch", key="rb_table",
                            disabled=[c for c in frame.columns if c != "select"],
                            column_config={"select": st.column_config.CheckboxColumn("✓", width="small")})
    chosen = edited.loc[edited["select"], "id"].tolist()
    st.download_button(i18n.tr('Download (CSV)'), frame.drop(columns=["select"]).to_csv(index=False).encode("utf-8-sig"), "relationships.csv", "text/csv", key="rb_csv")
    if chosen:
        b1, b2 = st.columns(2)
        with b1.container(border=True):
            new_a = st.selectbox(i18n.tr('Set assessment of {n_chosen} selected', n_chosen=len(chosen)), ASSESSMENTS, key="rb_bulk_a")
            if st.button(i18n.tr('Apply assessment'), key="rb_bulk_a_btn"):
                with db.get_connection() as conn:
                    ops.bulk_set_assessment(conn, chosen, new_a)
                st.rerun()
        with b2.container(border=True):
            sure = st.checkbox(i18n.tr('Yes, move {n_chosen} relationship(s) to Trash', n_chosen=len(chosen)), key="rb_bulk_t_ok")
            if st.button(i18n.tr('Move to Trash'), disabled=not sure, key="rb_bulk_t_btn"):
                with db.get_connection() as conn:
                    ops.bulk_trash_relationships(conn, chosen)
                st.rerun()

    st.markdown(i18n.tr('#### Edit one relationship'))
    by_rel = {r["relationship_id"]: r for r in view}
    rid = st.selectbox(i18n.tr('Relationship'), list(by_rel), key="rb_edit_sel",
                       format_func=lambda x: f"{by_rel[x]['source_name']} —{by_rel[x]['type_name']}→ {by_rel[x]['target_name']} [{x}]")
    rel = by_rel[rid]
    ids = [r["entity_id"] for r in rows]
    ent_label = lambda x: f"{names[x]} [{x}]"
    type_by_id = {t["type_id"]: t for t in types}
    cur_type = next((t["type_id"] for t in types if t["name"] == rel["type_name"]), types[0]["type_id"])
    doc_assign = _doc_options(documents)
    cur_doc = next((k for k, v in doc_assign.items() if v == rel["doc_id"]), list(doc_assign)[0])
    with st.form(f"rb_edit_{rid}"):
        c1, c2 = st.columns(2)
        e_src = c1.selectbox(i18n.tr('Source'), ids, index=ids.index(rel["source_entity_id"]) if rel["source_entity_id"] in ids else 0, format_func=ent_label)
        e_tgt = c2.selectbox(i18n.tr('Target'), ids, index=ids.index(rel["target_entity_id"]) if rel["target_entity_id"] in ids else 0, format_func=ent_label)
        c3, c4, c5 = st.columns(3)
        e_type = c3.selectbox(i18n.tr('Type'), list(type_by_id), index=list(type_by_id).index(cur_type), format_func=lambda t: type_by_id[t]["name"])
        asmt = rel["research_assessment"] if rel["research_assessment"] in ASSESSMENTS else "unassessed"
        e_asmt = c4.selectbox(i18n.tr('Assessment'), ASSESSMENTS, index=ASSESSMENTS.index(asmt))
        e_doc = c5.selectbox(i18n.tr('Document'), list(doc_assign), index=list(doc_assign).index(cur_doc))
        e_desc = st.text_area(i18n.tr('Description / interpretation'), value=rel["description"] or "")
        if st.form_submit_button(i18n.tr('Save changes'), type="primary"):
            if e_src == e_tgt:
                st.error(i18n.tr('Source and target must differ.'))
            else:
                try:
                    with db.get_connection() as conn:
                        dup = ops.relationship_exists(conn, e_src, e_tgt, e_type, exclude=rid)
                        if dup:
                            raise ValueError(f"The same relationship already exists ({dup}).")
                        db.update_relationship(conn, rid, e_src, e_tgt, e_type, e_desc.strip(), doc_id=doc_assign[e_doc], research_assessment=e_asmt)
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
    c1, c2, c3 = st.columns(3)
    if c1.button(i18n.tr('⇄ Swap direction'), key=f"rb_swap_{rid}"):
        with db.get_connection() as conn:
            ops.swap_direction(conn, rid)
        st.rerun()
    sure = c2.checkbox(i18n.tr('Confirm move to Trash'), key=f"rb_tr_ok_{rid}")
    if c3.button(i18n.tr('Move to Trash'), disabled=not sure, key=f"rb_tr_{rid}"):
        with db.get_connection() as conn:
            db.soft_delete_relationship(conn, rid)
        st.rerun()

    st.markdown(i18n.tr('##### Evidence'))
    with db.get_connection() as conn:
        evidence = [dict(r) for r in db.get_evidence_for_relationship(conn, rid)]
        shared = ops.shared_passages(conn, rel["source_entity_id"], rel["target_entity_id"])
    for item in evidence:
        with st.container(border=True):
            st.markdown(f"**{item['evidence_domain']}** · `{item.get('verification_status') or 'unverified'}`")
            st.write(item["source_text"])
            meta = [str(x) for x in (item.get("author"), item.get("source_title"), item.get("publication_year"), item.get("page_reference"), item.get("url")) if x]
            if meta:
                st.caption("📖 " + " | ".join(meta))
            if item.get("researcher_note"):
                st.caption(i18n.tr('Note: {researcher_note}', researcher_note=item['researcher_note']))
            v1, v2, v3 = st.columns([1.5, 1, 1])
            cur_v = item.get("verification_status") if item.get("verification_status") in VERIFICATION else "unverified"
            nv = v1.selectbox(i18n.tr('Verification'), VERIFICATION, index=VERIFICATION.index(cur_v), key=f"ev_v_{item['evidence_id']}", label_visibility="collapsed")
            if v2.button(i18n.tr('Update'), key=f"ev_u_{item['evidence_id']}"):
                with db.get_connection() as conn:
                    db.update_evidence_bundle(conn, item["evidence_id"], verification_status=nv)
                st.rerun()
            if v3.button(i18n.tr('Remove'), key=f"ev_d_{item['evidence_id']}"):
                with db.get_connection() as conn:
                    db.soft_delete_evidence(conn, item["evidence_id"])
                st.rerun()
    have = {e.get("source_identifier") for e in evidence}
    fresh = [p for p in shared if p["passage_id"] not in have]
    if fresh:
        pick = st.selectbox(i18n.tr('Attach a passage that mentions both'), [p["passage_id"] for p in fresh], key=f"ev_pick_{rid}",
                            format_func=lambda x: next(f"{p['doc_id']} · {p['plain_text'][:110]}…" for p in fresh if p["passage_id"] == x))
        if st.button(i18n.tr('Attach passage as evidence'), key=f"ev_pick_btn_{rid}"):
            p = next(p for p in fresh if p["passage_id"] == pick)
            with db.get_connection() as conn:
                db.add_evidence_bundle(conn, rid, "Literary", p["plain_text"], f"Passage {p['passage_id']} ({p['doc_id']})",
                                       source_type="passage", source_identifier=p["passage_id"])
            st.rerun()
    with st.expander(i18n.tr('Add other evidence (historical, geographical, external source)')):
        with st.form(f"ev_add_{rid}"):
            dom = st.selectbox(i18n.tr('Domain'), ["Literary", "Historical", "Geographical", "Ecological", "Oral / field"], format_func=i18n.tr)
            stxt = st.text_area(i18n.tr('Evidence text *'))
            ctx = st.text_input(i18n.tr('Context'))
            a1, a2 = st.columns(2)
            author = a1.text_input(i18n.tr('Author'))
            title = a1.text_input(i18n.tr('Title'))
            year = a2.text_input(i18n.tr('Year'))
            pages = a2.text_input(i18n.tr('Pages'))
            url = st.text_input(i18n.tr('URL'))
            ver = st.selectbox(i18n.tr('Verification'), VERIFICATION)
            note = st.text_area(i18n.tr('Researcher note'))
            if st.form_submit_button(i18n.tr('Attach evidence'), type="primary"):
                if not stxt.strip():
                    st.error(i18n.tr('Evidence text is required.'))
                else:
                    with db.get_connection() as conn:
                        db.add_evidence_bundle(conn, rid, dom, stxt.strip(), ctx.strip(), author=author.strip() or None, source_title=title.strip() or None,
                                               publication_year=year.strip() or None, page_reference=pages.strip() or None, url=url.strip() or None,
                                               verification_status=ver, researcher_note=note.strip() or None)
                    st.rerun()


# ------------------------------------------------------------------ types
def _render_types(profile_id, types):
    if types:
        st.dataframe(pd.DataFrame([{"type": t["name"], "group": t["group_name"], "directed": bool(t["directed"]),
                                    "in use": t["in_use"], "description": t["description"] or ""} for t in types]),
                     hide_index=True, width="stretch")
    with st.form("rt_add"):
        st.markdown(i18n.tr('**Add a type**'))
        c1, c2 = st.columns(2)
        name = c1.text_input(i18n.tr('Name (e.g. kin_of, lives_in, flows_through, member_of)'))
        group = c2.text_input(i18n.tr('Group'), value="General")
        desc = st.text_input(i18n.tr('Description'))
        directed = st.checkbox(i18n.tr('Directed (A → B differs from B → A)'), value=True)
        if st.form_submit_button(i18n.tr('Add type'), type="primary"):
            if not name.strip():
                st.error(i18n.tr('Name is required.'))
            elif any(t["name"] == name.strip() for t in types):
                st.error(i18n.tr('A type with this name exists.'))
            else:
                with db.get_connection() as conn:
                    db.save_relationship_type(conn, profile_id=profile_id, group_name=group.strip() or "General", name=name.strip(),
                                              description=desc.strip(), directed=1 if directed else 0)
                st.rerun()
    if not types:
        return
    st.markdown(i18n.tr('**Edit or delete a type**'))
    by_id = {t["type_id"]: t for t in types}
    tid = st.selectbox(i18n.tr('Type'), list(by_id), format_func=lambda x: f"{by_id[x]['name']} ({by_id[x]['in_use']} in use)", key="rt_sel")
    t = by_id[tid]
    with st.form(f"rt_edit_{tid}"):
        c1, c2 = st.columns(2)
        n = c1.text_input(i18n.tr('Name'), value=t["name"])
        g = c2.text_input(i18n.tr('Group'), value=t["group_name"] or "General")
        d = st.text_input(i18n.tr('Description'), value=t["description"] or "")
        dr = st.checkbox(i18n.tr('Directed'), value=bool(t["directed"]))
        if st.form_submit_button(i18n.tr('Save type')):
            try:
                with db.get_connection() as conn:
                    ops.update_relationship_type(conn, tid, name=n, description=d.strip(), directed=dr, group_name=g.strip())
                st.rerun()
            except Exception as exc:
                st.error(str(exc))
    if st.button(i18n.tr('Delete this type'), disabled=bool(t["in_use"]), key=f"rt_del_{tid}",
                 help=i18n.tr('Only types that no relationship uses can be deleted.')):
        try:
            with db.get_connection() as conn:
                ops.delete_relationship_type(conn, tid)
            st.rerun()
        except ValueError as exc:
            st.error(str(exc))
