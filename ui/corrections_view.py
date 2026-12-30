"""Corrections in the interface: fix an annotation where it is read, correct or comment on the text
with a stated reason, undo and redo, manage categories, and refuse Wikidata suggestions for good."""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

from database import db, entity_ops
from modules import corrections as cx, spatial
from utils import i18n

tr = i18n.tr

EDIT_KIND_LABELS = {"ocr": "OCR error", "typo": "Typographical error", "normalise": "Spelling normalised",
                    "emend": "Editorial emendation", "restore": "Restored reading", "other": "Other"}
SCOPE_LABELS = {"here": "Only here", "doc": "Everywhere in this document", "corpus": "Everywhere in this corpus"}


def _kind_and_reason(key: str):
    kind = st.selectbox(tr("Kind of change"), list(EDIT_KIND_LABELS), format_func=lambda k: tr(EDIT_KIND_LABELS[k]), key=f"{key}_kind")
    reason = st.text_area(tr("Reason and evidence (required)"), key=f"{key}_reason", height=80,
                          placeholder=tr("e.g. the printed edition reads ইছামতী; the scan misread the conjunct"))
    return kind, reason


def _flash(msg: str) -> None:
    st.session_state["reader_flash"] = msg
    st.rerun()


# ---------------------------------------------------------------- Reader: text correction and comment on a selection
def correct_selection(doc_id: str, pid: str, text: str, start: int, end: int) -> None:
    surface = text[start:end]
    new = st.text_input(tr("Replace with"), value=surface, key=f"cx_new_{pid}_{start}")
    scope = st.radio(tr("Where"), list(SCOPE_LABELS), format_func=lambda k: tr(SCOPE_LABELS[k]), horizontal=True, key="cx_scope")
    hits = None
    if scope != "here":
        with db.get_connection() as conn:
            corpus = conn.execute("SELECT corpus_id FROM documents WHERE doc_id=?", (doc_id,)).fetchone()["corpus_id"]
            hits = cx.find_word(conn, surface, doc_id=doc_id if scope == "doc" else None, corpus_id=corpus if scope == "corpus" else None)
        st.caption(tr("{count} occurrence(s) of the word will change.", count=len(hits)))
        with st.expander(tr("Preview")):
            st.dataframe(pd.DataFrame([{"#": h["passage_id"], "": h["context"]} for h in hits[:200]]), hide_index=True, width="stretch")
    kind, reason = _kind_and_reason("cx_sel")
    if st.button(tr("Apply correction"), type="primary", key="cx_apply", disabled=new == surface or not reason.strip()):
        try:
            with db.get_connection() as conn:
                if hits is None:
                    cx.edit_text(conn, pid, start, surface, new, kind=kind, reason=reason)
                    n = 1
                else:
                    _b, n, problems = cx.replace_all(conn, hits, surface, new, kind=kind, reason=reason)
                    if problems:
                        st.session_state["reader_flash_problems"] = problems
            _flash(tr("{count} correction(s) made. Undo them under Documents → Corrections.", count=n))
        except ValueError as exc:
            st.error(str(exc))
    with st.expander(tr("Edit the whole paragraph")):
        whole = st.text_area(tr("Paragraph"), value=text, height=200, key=f"cx_para_{pid}")
        kind2, reason2 = _kind_and_reason("cx_para")
        if st.button(tr("Save paragraph"), key="cx_para_save", disabled=whole == text or not reason2.strip()):
            try:
                with db.get_connection() as conn:
                    cx.edit_passage(conn, pid, whole, kind=kind2, reason=reason2)
                _flash(tr("{count} correction(s) made. Undo them under Documents → Corrections.", count=1))
            except ValueError as exc:
                st.error(str(exc))


def comment_selection(pid: str, start: int, end: int) -> None:
    body = st.text_area(tr("Comment"), key=f"cx_com_{pid}_{start}", height=100)
    reason = st.text_input(tr("Motive (optional)"), key="cx_com_reason")
    if st.button(tr("Save comment"), type="primary", key="cx_com_save", disabled=not body.strip()):
        with db.get_connection() as conn:
            cx.add_comment(conn, pid, start, end, body, reason)
        _flash(tr("Comment saved."))


def same_name_elsewhere(doc_id: str, surface: str) -> list[dict]:
    """Checkbox with preview, shown before saving an annotation. Returns the occurrences to mark too."""
    with db.get_connection() as conn:
        hits = cx.occurrences(conn, doc_id, surface)
    if not hits:
        return []
    use = st.checkbox(tr("Also mark the same name in {count} other place(s) in this document", count=len(hits)), value=True,
                      key=f"cx_same_{surface}")
    with st.expander(tr("Preview")):
        frame = pd.DataFrame([{"use": True, "": h["context"]} for h in hits])
        edited = st.data_editor(frame, hide_index=True, width="stretch", disabled=[""], key=f"cx_same_tbl_{surface}")
    return [h for h, keep in zip(hits, edited["use"].tolist()) if keep] if use else []


# ---------------------------------------------------------------- Reader: fix a clicked annotation
def fix_annotation(doc_id: str, mention_id: str) -> None:
    with db.get_connection() as conn:
        m = conn.execute("""SELECT m.*, p.plain_text, e.profile_id, e.canonical_name, COALESCE(c.name,'') AS category FROM mentions m
                            JOIN passages p ON p.passage_id=m.passage_id JOIN entities e ON e.entity_id=m.entity_id
                            LEFT JOIN entity_categories c ON c.category_id=e.category_id WHERE m.mention_id=?""", (mention_id,)).fetchone()
        entities = [dict(e) for e in db.get_entities(conn, m["profile_id"])] if m else []
    if m is None or m["deleted_at"]:
        st.info(tr("This annotation no longer exists."))
        return
    text, s0, e0 = m["plain_text"], m["char_start"], m["char_end"]
    st.markdown(f"**{m['canonical_name']}** · {i18n.category(m['category'])}")
    c1, c2 = st.columns(2)
    s = c1.number_input(tr("Starts at"), 0, len(text) - 1, s0, key=f"fx_s_{mention_id}")
    e = c2.number_input(tr("Ends at"), 1, len(text), e0, key=f"fx_e_{mention_id}")
    st.markdown(f"<div lang='bn'>…{html.escape(text[max(0, s - 30):s])}<mark>{html.escape(text[s:e]) if s < e else ''}</mark>{html.escape(text[e:e + 30])}…</div>",
                unsafe_allow_html=True)
    ids = [x["entity_id"] for x in entities]
    by_id = {x["entity_id"]: x for x in entities}
    target = st.selectbox(tr("Points to"), ids, index=ids.index(m["entity_id"]) if m["entity_id"] in ids else 0, key=f"fx_t_{mention_id}",
                          format_func=lambda x: f"{by_id[x]['canonical_name']} · {by_id[x]['category_name']}")
    b1, b2, b3 = st.columns(3)
    if b1.button(tr("Save fix"), type="primary", key=f"fx_save_{mention_id}", disabled=(s, e, target) == (s0, e0, m["entity_id"])):
        try:
            with db.get_connection() as conn:
                if (s, e) != (s0, e0):
                    cx.set_mention_span(conn, mention_id, int(s), int(e))
                if target != m["entity_id"]:
                    entity_ops.reassign_mention(conn, mention_id, target)
            _flash(tr("Annotation fixed."))
        except (ValueError, db.OffsetValidationError) as exc:
            st.error(str(exc))
    never = st.checkbox(tr("Never suggest '{word}' again", word=m["surface_form"]), key=f"fx_never_{mention_id}")
    if b2.button(tr("Delete annotation"), key=f"fx_del_{mention_id}"):
        with db.get_connection() as conn:
            entity_ops.trash_mention(conn, mention_id)
            if never:
                entity_ops.suppress_form(conn, m["surface_form"])
        _flash(tr("Annotation moved to Trash; the text is unchanged."))
    if spatial.is_place(m["category"]) and b3.button(tr("Show on map"), key=f"fx_map_{mention_id}"):
        st.session_state["reader_open_place"] = m["entity_id"]
        st.rerun()


# ---------------------------------------------------------------- Documents → Corrections
def partial_marks_panel(where: str) -> None:
    """Find marks that stop inside a longer word (আম in আমি, আমার) and move the chosen ones to the trash."""
    key = f"pm_{where}"
    with st.expander(tr("Marks that stop inside a longer word"), expanded=False):
        st.caption(tr("A name such as আম is sometimes marked inside other words (আমি, আমার). Look for them, untick any that are right, and remove the rest."))
        if st.button(tr("Look for them"), key=f"{key}_scan"):
            with db.get_connection() as conn:
                st.session_state[f"{key}_rows"] = cx.partial_marks(conn)
        rows = st.session_state.get(f"{key}_rows")
        if rows is None:
            return
        if not rows:
            st.success(tr("No such marks found."))
            return
        names = sorted({r["entity"] for r in rows})
        pick = st.selectbox(tr("Entity"), [""] + names, format_func=lambda n: n or tr("All"), key=f"{key}_pick")
        shown = [r for r in rows if not pick or r["entity"] == pick]
        st.caption(tr("{count} marks", count=i18n.num(len(shown))))
        frame = pd.DataFrame([{"remove": True, "id": r["mention_id"], tr("Entity"): r["entity"], tr("Marked"): r["marked"], tr("Whole word"): r["word"],
                               tr("Document"): r["doc_id"]} for r in shown[:2000]])
        edited = st.data_editor(frame, hide_index=True, width="stretch", disabled=[c for c in frame.columns if c != "remove"], key=f"{key}_tbl",
                                column_config={"remove": st.column_config.CheckboxColumn(tr("Remove")), "id": None})
        ids = [str(r["id"]) for _i, r in edited.iterrows() if r["remove"]]
        if st.button(tr("Remove {count} marks", count=i18n.num(len(ids))), type="primary", disabled=not ids, key=f"{key}_go"):
            with db.get_connection() as conn:
                cx.remove_marks(conn, ids)
            st.session_state.pop(f"{key}_rows", None)
            st.success(tr("{count} marks moved to the trash.", count=i18n.num(len(ids))))


def documents_tab(documents) -> None:
    partial_marks_panel("docs")
    docs = {d["doc_id"]: d["title"] for d in documents}
    if not docs:
        return
    doc_id = st.selectbox(tr("Document"), list(docs), format_func=lambda d: docs[d], key="cx_doc")
    with db.get_connection() as conn:
        corpus = conn.execute("SELECT corpus_id FROM documents WHERE doc_id=?", (doc_id,)).fetchone()["corpus_id"]
    st.markdown("**" + tr("Find and correct a word") + "**")
    c1, c2 = st.columns(2)
    find = c1.text_input(tr("Find"), key="cx_find")
    repl = c2.text_input(tr("Replace with"), key="cx_repl")
    scope = st.radio(tr("Where"), ["doc", "corpus"], format_func=lambda k: tr(SCOPE_LABELS[k]), horizontal=True, key="cx_bulk_scope")
    if find:
        with db.get_connection() as conn:
            hits = cx.find_word(conn, find, doc_id=doc_id if scope == "doc" else None, corpus_id=corpus if scope == "corpus" else None)
        frame = pd.DataFrame([{"use": True, "doc": docs.get(h["doc_id"], h["doc_id"]), "": h["context"]} for h in hits])
        st.caption(tr("{count} occurrence(s) of the word will change.", count=len(hits)))
        chosen = hits
        if hits:
            edited = st.data_editor(frame, hide_index=True, width="stretch", disabled=["doc", ""], key="cx_bulk_tbl")
            chosen = [h for h, keep in zip(hits, edited["use"].tolist()) if keep]
        kind, reason = _kind_and_reason("cx_bulk")
        if st.button(tr("Replace {count}", count=len(chosen)), type="primary", key="cx_bulk_go",
                     disabled=not (chosen and repl != find and reason.strip())):
            with db.get_connection() as conn:
                _b, n, problems = cx.replace_all(conn, chosen, find, repl, kind=kind, reason=reason)
            st.success(tr("{count} correction(s) made. Undo them under Documents → Corrections.", count=n))
            for p in problems:
                st.warning(p)

    st.markdown("**" + tr("Corrections made (newest first)") + "**")
    with db.get_connection() as conn:
        rows = cx.edits(conn, doc_id)
    if not rows:
        st.caption(tr("No corrections yet."))
    for r in rows[:100]:
        c1, c2 = st.columns([5, 1], vertical_alignment="center")
        state = tr("undone") if r["undone_at"] else ""
        c1.markdown(f"`{r['passage_id']}` **{r['old_text'] or '∅'} → {r['new_text'] or '∅'}** · {tr(EDIT_KIND_LABELS.get(r['kind'], 'Other'))}"
                    f" · {r['reason']} · {r['created_at'][:16]} {state}")
        label, fn = (tr("Redo"), cx.redo_edit) if r["undone_at"] else (tr("Undo"), cx.undo_edit)
        if c2.button(label, key=f"cx_ud_{r['edit_id']}"):
            try:
                with db.get_connection() as conn:
                    fn(conn, r["edit_id"])
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
    batches = sorted({r["batch_id"] for r in rows if r["batch_id"]})
    if batches:
        b = st.selectbox(tr("A bulk correction"), batches, key="cx_batch",
                         format_func=lambda x: next(f"{r['old_text']} → {r['new_text']} ({r['created_at'][:16]})" for r in rows if r["batch_id"] == x))
        u1, u2 = st.columns(2)
        for col, label, fn in ((u1, tr("Undo all"), cx.undo_batch), (u2, tr("Redo all"), cx.redo_batch)):
            if col.button(label, key=f"cx_batch_{label}"):
                try:
                    with db.get_connection() as conn:
                        fn(conn, b)
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
    if rows:
        st.download_button(tr("Download the corrections (CSV)"), pd.DataFrame(rows).to_csv(index=False).encode("utf-8-sig"),
                           f"corrections_{doc_id}.csv", "text/csv", key="cx_csv")

    st.markdown("**" + tr("Comments") + "**")
    with db.get_connection() as conn:
        notes = cx.comments(conn, doc_id)
    if not notes:
        st.caption(tr("No comments yet. Select text in the Reader to comment on it."))
    for n in notes:
        c1, c2 = st.columns([5, 1], vertical_alignment="center")
        c1.markdown(f"`{n['passage_id']}` «{n['quoted']}» — {n['body']}" + (f" ({n['reason']})" if n["reason"] else ""))
        if c2.button(tr("Delete"), key=f"cx_cd_{n['comment_id']}"):
            with db.get_connection() as conn:
                cx.delete_comment(conn, n["comment_id"])
            st.rerun()
    if notes:
        st.download_button(tr("Download the comments (CSV)"), pd.DataFrame(notes).to_csv(index=False).encode("utf-8-sig"),
                           f"comments_{doc_id}.csv", "text/csv", key="cx_ccsv")


# ---------------------------------------------------------------- Taxonomy → categories
def category_editor(profile_id: int) -> None:
    with db.get_connection() as conn:
        cats = cx.category_usage(conn, profile_id)
    if not cats:
        return
    by_id = {c["category_id"]: c for c in cats}
    with st.expander("✎ " + tr("Rename, merge or remove categories"), expanded=True):
        cid = st.selectbox(tr("Category"), list(by_id), key="cx_cat", format_func=lambda x: f"{by_id[x]['name']} ({by_id[x]['entities']})")
        c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
        name = c1.text_input(tr("New name"), value=by_id[cid]["name"], key=f"cx_cat_name_{cid}")
        if c2.button(tr("Rename"), key="cx_cat_rename", disabled=name.strip() == by_id[cid]["name"]):
            try:
                with db.get_connection() as conn:
                    cx.rename_category(conn, cid, name)
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
        others = [x for x in by_id if x != cid]
        target = st.selectbox(tr("Move its entities into"), others, key="cx_cat_target", format_func=lambda x: by_id[x]["name"])
        sure = st.checkbox(tr("Merge '{a}' into '{b}' and remove '{a}'. Entities keep their annotations, links and identifiers.",
                              a=by_id[cid]["name"], b=by_id[target]["name"] if target else ""), key="cx_cat_sure")
        if st.button(tr("Merge and remove"), key="cx_cat_merge", disabled=not (sure and target)):
            with db.get_connection() as conn:
                n = cx.merge_categories(conn, [cid], target)
            st.success(tr("{count} entities moved.", count=n))
            st.rerun()


# ---------------------------------------------------------------- Candidate Review → Wikidata
def wikidata_reject(doc_id: str, plans: list[dict], chosen_flags: list[bool]) -> None:
    """Refuse the ticked suggestions so they are never offered again."""
    picked = [(p["g"]["surface_form"], p["item"]["qid"]) for p, f in zip(plans, chosen_flags) if f]
    everywhere = st.checkbox(tr("Refuse these Wikidata items for every word, not only for these words"), key=f"wd_rej_all_{doc_id}")
    if st.button(tr("Reject {count} suggestion(s) for good", count=len(picked)), disabled=not picked, key=f"wd_rej_{doc_id}"):
        cx.reject_wikidata(picked, everywhere)
        st.session_state["ai_review_flash"] = tr("{count} suggestion(s) rejected; they will not be suggested again.", count=len(picked))
        st.rerun()


# ---------------------------------------------------------------- Entity Catalogue → edit in a table
def catalogue_editor(profile_id: int, categories, entity_ids) -> None:
    """Correct spellings (Ocan → Ocean) and categories of the listed entities in one table.
    Mentions, relationships and identifiers stay attached; the text itself is not changed."""
    if not entity_ids:
        return
    cat_label = {c["category_id"]: i18n.category(c["name"]) for c in categories}
    label_cat = {v: k for k, v in cat_label.items()}
    with db.get_connection() as conn:
        ents = {e["entity_id"]: dict(e) for e in db.get_entities(conn, profile_id)}
    ids = [i for i in entity_ids if i in ents]
    with st.expander(tr("Edit names and categories in a table ({count})", count=len(ids))):
        frame = pd.DataFrame([{"id": i, "name": ents[i]["canonical_name"], "category": cat_label.get(ents[i]["category_id"], ""), "trash": False}
                              for i in ids])
        edited = st.data_editor(frame, hide_index=True, width="stretch", disabled=["id"], key="cx_cat_tbl",
                                column_config={"name": st.column_config.TextColumn(tr("Canonical name"), required=True),
                                               "category": st.column_config.SelectboxColumn(tr("Category"), options=list(label_cat), required=True),
                                               "trash": st.column_config.CheckboxColumn(tr("Move to trash"))})
        doomed = [r["id"] for _i, r in edited.iterrows() if r["trash"]]
        if doomed:
            sure = st.checkbox(tr("Move {count} entities to the trash (they can be restored)", count=i18n.num(len(doomed))), key="cx_cat_tbl_trash_ok")
            if st.button(tr("Move ticked entities to the trash"), disabled=not sure, key="cx_cat_tbl_trash"):
                with db.get_connection() as conn:
                    entity_ops.trash_entities(conn, doomed)
                st.rerun()
        changes = [(r["id"], r["name"].strip(), label_cat.get(r["category"])) for _i, r in edited.iterrows()
                   if r["name"].strip() != ents[r["id"]]["canonical_name"] or label_cat.get(r["category"]) != ents[r["id"]]["category_id"]]
        if st.button(tr("Save {count} change(s)", count=len(changes)), type="primary", disabled=not changes, key="cx_cat_tbl_go"):
            try:
                with db.get_connection() as conn:
                    for eid, name, cid in changes:
                        old = ents[eid]["canonical_name"]
                        entity_ops.update_entity(conn, eid, canonical_name=name, category_id=cid)
                        if name != old:
                            entity_ops.add_aliases(conn, eid, [old])
                st.success(tr("{count} entities updated. The old spelling is kept as a variant.", count=len(changes)))
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))


# ---------------------------------------------------------------- Taxonomy → relationship types
def relationship_type_editor(profile_id: int) -> None:
    with db.get_connection() as conn:
        types = [dict(r) for r in conn.execute("""SELECT t.*, (SELECT COUNT(*) FROM relationships r WHERE r.type_id=t.type_id
                                                   AND r.deleted_at IS NULL) AS used FROM relationship_types t WHERE t.profile_id=? ORDER BY t.name""",
                                                (profile_id,))]
    if not types:
        return
    by_id = {r["type_id"]: r for r in types}
    with st.expander("✎ " + tr("Edit, merge or remove relationship types"), expanded=True):
        tid = st.selectbox(tr("Relationship type"), list(by_id), key="cx_rt", format_func=lambda x: f"{by_id[x]['name']} ({by_id[x]['used']})")
        cur = by_id[tid]
        c1, c2 = st.columns(2)
        name = c1.text_input(tr("New name"), value=cur["name"], key=f"cx_rt_name_{tid}")
        group = c2.text_input(tr("Group"), value=cur["group_name"] or "General", key=f"cx_rt_group_{tid}")
        desc = st.text_input(tr("Description"), value=cur["description"] or "", key=f"cx_rt_desc_{tid}")
        directed = st.checkbox(tr("Directed"), value=bool(cur["directed"]), key=f"cx_rt_dir_{tid}")
        changed = (name.strip(), group.strip(), desc.strip(), int(directed)) != (cur["name"], cur["group_name"] or "General", cur["description"] or "", cur["directed"])
        if st.button(tr("Save changes"), type="primary", key="cx_rt_save", disabled=not changed):
            try:
                with db.get_connection() as conn:
                    if conn.execute("SELECT 1 FROM relationship_types WHERE profile_id=? AND name=? AND type_id<>?", (profile_id, name.strip(), tid)).fetchone():
                        raise ValueError(tr("Another type already has this name; merge them instead."))
                    entity_ops.update_relationship_type(conn, tid, name=name, description=desc.strip(), directed=directed, group_name=group.strip())
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
        others = [x for x in by_id if x != tid]
        if others:
            target = st.selectbox(tr("Move its relationships into"), others, key="cx_rt_target", format_func=lambda x: by_id[x]["name"])
            sure = st.checkbox(tr("Merge '{a}' into '{b}' and remove '{a}'. The relationships themselves are kept.",
                                  a=cur["name"], b=by_id[target]["name"]), key="cx_rt_sure")
            if st.button(tr("Merge and remove"), key="cx_rt_merge", disabled=not sure):
                with db.get_connection() as conn:
                    n = cx.merge_relationship_types(conn, [tid], target)
                st.success(tr("{count} relationships moved.", count=n))
                st.rerun()
