"""Claims and Arguments: claims with evidence for and against, the argument they make, and a check of the whole project."""
from __future__ import annotations

import html

import streamlit as st

from database import db
from modules import analysis as an, claims as cl
from ui.workbench_page import DECISION_LABELS, STANCE_LABELS, _quote
from utils import i18n

tr = i18n.tr
KIND_LABELS = {"claim": "Claim", "observation": "Observation", "hypothesis": "Hypothesis", "proposal": "Proposal", "thesis": "Thesis", "question": "Question"}
VOICE_LABELS = {"researcher": "Mine", "author": "The author's", "narrator": "The narrator's", "character": "A character's", "other": "Someone else's"}
RELATION_LABELS = {"supports": "supports", "objects": "objects to", "depends": "depends on", "replies": "replies to"}
UNDER_LABELS = {"supports": "Supported by", "objects": "Objection", "depends": "Rests on", "replies": "Reply"}
CHECK_LABELS = {"quotation": "The quoted words no longer stand at this place", "evidence_gone": "Evidence for this claim is gone",
                "count_changed": "A count used as evidence has changed", "rests_on_rejected": "This accepted claim rests on one you rejected or dispute",
                "bare": "No evidence yet", "no_test": "The hypothesis does not say what would count against it", "one_sided": "Accepted, but no evidence against it is recorded. Did you look?"}


def _form(key: str, c: dict | None = None) -> None:
    c = c or {}
    with st.form(key, clear_on_submit=not c):
        statement = st.text_area(tr("Statement"), value=c.get("statement", ""), height=90)
        a, b, d = st.columns(3)
        kind = a.selectbox(tr("Kind"), list(KIND_LABELS), index=list(KIND_LABELS).index(c.get("kind", "claim")), format_func=lambda k: tr(KIND_LABELS[k]))
        voice = b.selectbox(tr("Whose claim is it"), list(VOICE_LABELS), index=list(VOICE_LABELS).index(c.get("voice", "researcher")), format_func=lambda k: tr(VOICE_LABELS[k]))
        decision = d.selectbox(tr("My decision"), list(DECISION_LABELS), index=list(DECISION_LABELS).index(c.get("decision", "open")), format_func=lambda k: tr(DECISION_LABELS[k]))
        name = st.text_input(tr("Name of the author, narrator or character"), value=c.get("voice_name") or "")
        against = st.text_input(tr("What would count against it"), value=c.get("against_if") or "")
        note = st.text_area(tr("Note (optional)"), value=c.get("note") or "", height=70)
        if st.form_submit_button(tr("Save claim"), type="primary"):
            try:
                with db.get_connection() as conn:
                    new = cl.save(conn, statement=statement, kind=kind, voice=voice, voice_name=name, against_if=against, note=note, decision=decision, claim_id=c.get("claim_id"))
                st.session_state["cl_goto"] = new
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))


def _claims_tab() -> None:
    from ui.deepmap_view import open_in_reader
    with st.expander(tr("Write a new claim")):
        _form("cl_new")
    with db.get_connection() as conn:
        claims_ = {c["claim_id"]: c for c in cl.all_claims(conn)}
    if not claims_:
        st.info(tr("No claims yet. A claim can start from a passage in the Reader or from a pattern in the Workbench."))
        return
    ids = list(claims_)
    goto = st.session_state.pop("cl_goto", None)
    if goto in claims_:
        st.session_state["cl_pick"] = goto
    if st.session_state.get("cl_pick") not in claims_:
        st.session_state["cl_pick"] = ids[0]
    cid = st.selectbox(tr("Claim"), ids, key="cl_pick", format_func=lambda k: f"{tr(KIND_LABELS[claims_[k]['kind']])} · {claims_[k]['statement'][:90]}")
    c = claims_[cid]
    st.markdown(f"### {html.escape(c['statement'])}")
    who = tr(VOICE_LABELS[c["voice"]]) + (f" ({c['voice_name']})" if c["voice_name"] else "")
    st.caption(f"{tr(KIND_LABELS[c['kind']])} · {who} · {tr(DECISION_LABELS[c['decision']])}")
    if c["against_if"]:
        st.markdown(f"*{tr('What would count against it')}:* {html.escape(c['against_if'])}")
    with db.get_connection() as conn:
        ev = cl.evidence(conn, cid)
        pats = an.patterns(conn)
        ls = cl.links(conn)
    left, right = st.columns(2)
    for col, stances, title in ((left, ("for", "context"), tr("For")), (right, ("against",), tr("Against"))):
        with col:
            st.markdown(f"**{title}**")
            rows = [e for e in ev if e["stance"] in stances]
            if not rows:
                st.caption("—")
            for e in rows:
                with st.container(border=True):
                    if e["pattern_id"]:
                        st.markdown(f"{html.escape(e['pattern_name'])}: **{i18n.num(e['count_then'] or 0)}**")
                    else:
                        st.markdown(f"<div lang='bn'>{_quote(e, 40)}</div>", unsafe_allow_html=True)
                        st.caption(f"{e['title']} · {e['passage_id'] or ''}")
                    if e["note"]:
                        st.caption(e["note"])
                    a, b = st.columns(2)
                    if e["passage_id"] and a.button(tr("Open"), key=f"cl_open_{e['evidence_id']}"):
                        open_in_reader(e["doc_id"], e["passage_id"])
                    if b.button(tr("Remove"), key=f"cl_evrm_{e['evidence_id']}"):
                        with db.get_connection() as conn:
                            cl.remove_evidence(conn, e["evidence_id"])
                        st.rerun()
    st.caption(tr("To add a passage, select its words in the Reader and choose Analyse."))
    if pats:
        with st.expander(tr("Add a kept pattern as evidence")):
            names = {q["pattern_id"]: f"{q['name']} · {q['result_count']}" for q in pats}
            q = st.selectbox(tr("Pattern"), list(names), format_func=names.get, key="cl_pat")
            stance = st.radio(tr("It is"), list(STANCE_LABELS), horizontal=True, format_func=lambda k: tr(STANCE_LABELS[k]), key="cl_pst")
            if st.button(tr("Add as evidence"), key="cl_padd"):
                with db.get_connection() as conn:
                    cl.add_evidence(conn, cid, stance, pattern_id=q)
                st.rerun()
    others = [k for k in ids if k != cid]
    if others:
        with st.expander(tr("Join it to another claim")):
            a, b = st.columns([1, 2])
            rel = a.selectbox(tr("This claim"), list(RELATION_LABELS), format_func=lambda k: tr(RELATION_LABELS[k]), key="cl_rel")
            to = b.selectbox(tr("The other claim"), others, format_func=lambda k: claims_[k]["statement"][:90], key="cl_to")
            if st.button(tr("Join"), key="cl_join"):
                try:
                    with db.get_connection() as conn:
                        cl.link(conn, cid, to, rel)
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
            for l in [x for x in ls if cid in (x["source_claim_id"], x["target_claim_id"])]:
                a, b = st.columns([6, 1], vertical_alignment="center")
                a.markdown(f"{html.escape(claims_[l['source_claim_id']]['statement'][:60])} — *{tr(RELATION_LABELS[l['relation']])}* — {html.escape(claims_[l['target_claim_id']]['statement'][:60])}")
                if b.button("✕", key=f"cl_unl_{l['link_id']}"):
                    with db.get_connection() as conn:
                        cl.unlink(conn, l["link_id"])
                    st.rerun()
    with st.expander(tr("Change this claim")):
        _form(f"cl_edit_{cid}", c)
        if st.button(tr("Move to Trash"), key=f"cl_trash_{cid}"):
            with db.get_connection() as conn:
                cl.delete(conn, cid)
            st.session_state["cl_undo"] = cid
            st.rerun()


def _map_tab() -> None:
    with db.get_connection() as conn:
        claims_ = {c["claim_id"]: c for c in cl.all_claims(conn)}
    if not claims_:
        st.info(tr("No claims yet. A claim can start from a passage in the Reader or from a pattern in the Workbench."))
        return
    root = st.selectbox(tr("Begin from"), list(claims_), format_func=lambda k: f"{tr(KIND_LABELS[claims_[k]['kind']])} · {claims_[k]['statement'][:90]}", key="cl_root")
    words = {k: tr(v) for k, v in STANCE_LABELS.items()} | {k: tr(v).lower() for k, v in UNDER_LABELS.items()} | {"bare": tr("No evidence yet"), "against_if": tr("What would count against it")}
    with db.get_connection() as conn:
        rows = cl.tree(conn, root)
        text = cl.report(conn, root, words)
    for depth, relation, c, bare in rows:
        edge = "#9B3B32" if relation == "objects" else "#C08A2E" if bare else "#477354"
        head = f"<b>{html.escape(tr(UNDER_LABELS[relation]))}:</b> " if relation else ""
        state = " · ".join([tr(KIND_LABELS[c["kind"]]), tr(DECISION_LABELS[c["decision"]]), tr("{n_for} for, {n_against} against", n_for=c["n_for"], n_against=c["n_against"])] + ([tr("No evidence yet")] if bare else []))
        st.markdown(f"<div style='margin-left:{min(depth, 8) * 1.6}rem;border-left:4px solid {edge};padding:.35rem .8rem;margin-bottom:.45rem;background:var(--surface)'>{head}{html.escape(c['statement'])}"
                    f"<div class='anv-meta'>{html.escape(state)}</div></div>", unsafe_allow_html=True)
    st.download_button(tr("Download with every passage quoted (Markdown)"), data=text.encode("utf-8"), file_name="anvaya_argument.md", mime="text/markdown", key="cl_report", on_click="ignore")


def _check_tab() -> None:
    from ui.deepmap_view import open_in_reader
    st.caption(tr("Every quotation is compared with its text and every count used as evidence is made again."))
    if not st.toggle(tr("Check the project"), key="cl_check"):
        return
    with db.get_connection() as conn:
        found = cl.check_project(conn)
        n = conn.execute("SELECT (SELECT COUNT(*) FROM mentions WHERE deleted_at IS NULL) + (SELECT COUNT(*) FROM analysis_units WHERE deleted_at IS NULL)").fetchone()[0]
    faults = [f for f in found if f["level"] == "fault"]
    if not faults:
        st.success(tr("{count} places checked. All quotations and counts still hold.", count=n))
    for f in (faults + [x for x in found if x["level"] == "warning"])[:200]:
        with st.container(border=True):
            st.markdown(f"{'🔴' if f['level'] == 'fault' else '🟡'} **{tr(CHECK_LABELS[f['kind']])}**  \n{html.escape(f['detail'])}")
            if f.get("claim") and f["claim"] != f["detail"]:
                st.caption(f["claim"])
            key = f"{f['kind']}_{f['id']}"
            if f.get("passage_id"):
                a, b = st.columns(2)
                if a.button(tr("Open"), key=f"ck_o_{key}"):
                    open_in_reader(f["doc_id"], f["passage_id"])
                if str(f["id"]).startswith("UNT-"):
                    with db.get_connection() as conn:
                        place = an.find_again(conn, f["id"])
                    if place and b.button(tr("Found nearby: move the mark there"), key=f"ck_m_{key}"):
                        with db.get_connection() as conn:
                            an.move_unit(conn, f["id"], *place)
                        st.rerun()
            if f["kind"] == "count_changed" and st.button(tr("I have looked: use the new count"), key=f"ck_c_{key}_{f['detail']}"):
                with db.get_connection() as conn:
                    cl.recount(conn, f["id"])
                st.rerun()


def render() -> None:
    undo = st.session_state.get("cl_undo")
    if undo and st.button(tr("Bring back the claim just moved to Trash"), key="cl_undo_btn", icon=":material/undo:"):
        with db.get_connection() as conn:
            cl.delete(conn, undo, restore=True)
        st.session_state.pop("cl_undo")
        st.session_state["cl_goto"] = undo
        st.rerun()
    tabs = st.tabs([tr("Claims"), tr("Argument map"), tr("Check project")])
    for tab, body in zip(tabs, (_claims_tab, _map_tab, _check_tab)):
        with tab:
            body()
