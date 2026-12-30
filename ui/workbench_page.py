"""Analysis Workbench: mark, review, count, sample and compare at every level of a text."""
from __future__ import annotations

import html
import json
import math

import pandas as pd
import streamlit as st

from database import db
from modules import analysis as an, claims as cl, figures, methods as mt, versions
from utils import i18n
from utils.search_form import context, find_all

tr = i18n.tr
LEVEL_LABELS = {"word": "Word", "phrase": "Phrase", "clause": "Clause", "sentence": "Sentence", "line": "Line of verse", "paragraph": "Paragraph", "section": "Section", "text": "Whole text"}
DECISION_LABELS = {"open": "Not decided", "accepted": "Accepted", "disputed": "Disputed", "rejected": "Rejected"}
BY_LABELS = {"you": "you", "rule": "a rule", "count": "counted", "model": "a model"}
GROUP_LABELS = {"document": "Text", "author": "Author", "corpus": "Corpus", "section": "First-level section", "value": "Value"}
BASE_LABELS = {"words": "per 1,000 words", "sentences": "per 1,000 sentences"}
STANCE_LABELS = {"for": "For", "against": "Against", "context": "Context"}
CHANGE_LABELS = {"same": "Same", "punctuation": "Only punctuation or spacing", "changed": "Changed", "added": "Only in the second", "removed": "Only in the first"}
PAGE = 15


def _lang() -> str:
    return i18n.current_language()


def _methods() -> dict:
    ms, notes = mt.load_all()
    for n in notes:
        st.warning(tr("A method file could not be used: {note}", note=n))
    return ms


def _pick_method(ms: dict, key: str, only=None) -> dict:
    ids = [k for k in ms if only is None or only(ms[k])]
    return ms[st.selectbox(tr("Method"), ids, format_func=lambda k: mt.label(ms[k]["name"], _lang()), key=key)]


def _pick_category(m: dict, key: str, level: str | None = None) -> dict | None:
    cats = [c for c in m["categories"] if level is None or level in c["levels"]]
    if not cats:
        return None
    k = st.selectbox(tr("What to mark"), [c["key"] for c in cats], format_func=lambda x: mt.label(mt.category(m, x)["name"], _lang()), key=f"{key}_{m['id']}_{level}")
    return mt.category(m, k)


def _value_input(m: dict, c: dict, key: str) -> str:
    if c.get("guide"):
        st.caption(mt.label(c["guide"], _lang()))
    key = f"{key}_{m['id']}_{c['key']}"
    if c.get("free"):
        with db.get_connection() as conn:
            used = [r[0] for r in conn.execute("SELECT value FROM analysis_features WHERE method_id=? AND category=? AND deleted_at IS NULL GROUP BY value ORDER BY COUNT(*) DESC LIMIT 300",
                                               (m["id"], c["key"]))]
        return st.selectbox(tr("Value"), used, index=None, key=key, accept_new_options=True, placeholder=tr("Write a value, or choose one used before")) or ""
    vals = {v["key"]: mt.label(v["name"], _lang()) for v in c["values"]}
    return st.selectbox(tr("Value"), list(vals), format_func=vals.get, key=key)


def _value(ms: dict, f: dict) -> str:
    m = ms.get(f["method_id"])
    c = mt.category(m, f["category"]) if m else None
    return f"{mt.label(c['name'], _lang()) if c else f['category']}: {mt.value_label(m, f['category'], f['value'], _lang())}"


def _quote(f: dict, width: int = 60) -> str:
    text, s, e = f.get("plain_text") or "", f.get("char_start"), f.get("char_end")
    if s is None:
        return html.escape(text[:220] + ("…" if len(text) > 220 else "")) or html.escape(f.get("title") or "")
    if s == e:
        return html.escape(text)
    left, right = context(text, s, e, width)
    return html.escape(left) + f"<mark>{html.escape(text[s:e])}</mark>" + html.escape(right)


def _show(f: dict) -> None:
    st.markdown(f"<div class='anv-example' lang='bn'>{_quote(f)}</div>", unsafe_allow_html=True)


# ---------------------------------------------------------------- marking
def _evidence_form(doc_id, level, pid, start, end, key) -> None:
    with db.get_connection() as conn:
        claims_ = cl.all_claims(conn)
    if not claims_:
        st.caption(tr("Write a claim first, on the page Claims and Arguments. Then passages can be added to it here."))
        return
    names = {c["claim_id"]: c["statement"][:90] for c in claims_}
    c1, c2 = st.columns([3, 1])
    cid = c1.selectbox(tr("Claim"), list(names), format_func=names.get, key=f"{key}_claim")
    stance = c2.selectbox(tr("This passage is"), list(STANCE_LABELS), format_func=lambda k: tr(STANCE_LABELS[k]), key=f"{key}_stance")
    note = st.text_input(tr("Why (optional)"), key=f"{key}_why")
    if st.button(tr("Add as evidence"), key=f"{key}_ev"):
        with db.get_connection() as conn:
            uid = an.get_unit(conn, doc_id=doc_id, level=level, passage_id=pid, start=start, end=end)
            cl.add_evidence(conn, cid, stance, unit_id=uid, note=note)
        st.toast(tr("Added to the claim."))


def _mark_form(ms, doc_id, level, pid, start, end, key) -> None:
    m = _pick_method(ms, f"{key}_m", only=lambda m: any(level in c["levels"] for c in m["categories"]))
    c = _pick_category(m, f"{key}_c", level)
    if c is None:
        return
    value = _value_input(m, c, f"{key}_v")
    note = st.text_input(tr("Note (optional)"), key=f"{key}_note")
    if st.button(tr("Save mark"), type="primary", key=f"{key}_save", disabled=not value):
        try:
            with db.get_connection() as conn:
                uid = an.get_unit(conn, doc_id=doc_id, level=level, passage_id=pid, start=start, end=end)
                an.add_feature(conn, uid, m, c["key"], value, note=(note or "").strip() or None)
            st.toast(tr("Mark saved."))
        except ValueError as exc:
            st.error(str(exc))


def _marks_here(ms, pid, key) -> None:
    with db.get_connection() as conn:
        rows = [f for f in an.features(conn, passage_id=pid) if f["decided_at"]]
    if not rows:
        return
    st.markdown("**" + tr("Marks in this passage") + "**")
    for f in rows:
        a, b = st.columns([7, 1], vertical_alignment="center")
        words = f["surface_form"][:60] if f["char_start"] is not None else tr(LEVEL_LABELS[f["level"]])
        a.markdown(f"{html.escape(words)} · **{html.escape(_value(ms, f))}**" + (f" · {html.escape(f['note'])}" if f["note"] else ""))
        if b.button("✕", key=f"{key}_del_{f['feature_id']}", help=tr("Remove this mark")):
            with db.get_connection() as conn:
                an.remove_feature(conn, f["feature_id"])
            st.rerun()


def mark_selection(doc_id: str, pid: str, start: int, end: int) -> None:
    """The Reader's dialog: analyse exactly the words selected there."""
    ms = _methods()
    with db.get_connection() as conn:
        one_word = (start, end) in an.spans(conn, pid, "word")
    level = st.radio(tr("The selection is a"), list(an.SPAN_LEVELS), index=0 if one_word else 1, horizontal=True, format_func=lambda k: tr(LEVEL_LABELS[k]), key="ra_level")
    _mark_form(ms, doc_id, level, pid, start, end, "ra")
    with st.expander(tr("Use as evidence for a claim")):
        _evidence_form(doc_id, level, pid, start, end, "ra")
    _marks_here(ms, pid, "ra")


def _mark_tab(ms, docs) -> None:
    labels = {d["doc_id"]: f"{d['doc_id']} · {d['title']}" for d in docs}
    c1, c2 = st.columns([3, 2])
    doc_id = c1.selectbox(tr("Text"), list(labels), format_func=labels.get, key="wb_doc")
    level = c2.selectbox(tr("Level"), list(LEVEL_LABELS), index=3, format_func=lambda k: tr(LEVEL_LABELS[k]), key="wb_level")
    pid = start = end = None
    if level != "text":
        with db.get_connection() as conn:
            ps = [dict(p) for p in db.get_passages(conn, doc_id) if (p["passage_type"] == "heading") == (level == "section")]
        if not ps:
            st.info(tr("This text has no headings, so it has no sections to mark.") if level == "section" else tr("This text has no passages."))
            return
        ids = [p["passage_id"] for p in ps]
        key = f"wb_pid_{doc_id}_{level == 'section'}"
        want = st.session_state.pop("wb_goto", None)
        if want in ids:
            st.session_state[key] = want
        by = {p["passage_id"]: p for p in ps}

        def step(n):
            st.session_state[key] = ids[max(0, min(len(ids) - 1, ids.index(st.session_state[key]) + n))]
        a, b, c = st.columns([1, 6, 1], vertical_alignment="bottom")
        pid = b.selectbox(tr("Passage"), ids, format_func=lambda k: f"{by[k]['sequence']} · {by[k]['plain_text'][:70]}", key=key)
        a.button("←", key="wb_prev", on_click=step, args=(-1,), disabled=pid == ids[0], width="stretch", help=tr("Previous passage"))
        c.button("→", key="wb_next", on_click=step, args=(1,), disabled=pid == ids[-1], width="stretch", help=tr("Next passage"))
        text = by[pid]["plain_text"]
        if level in an.SPAN_LEVELS:
            if level == "phrase":
                typed = st.text_input(tr("Words of the phrase, copied from the passage"), key=f"wb_phrase_{pid}")
                spans = find_all(text, typed.strip()) if typed.strip() else []
                if typed.strip() and not spans:
                    st.warning(tr("These words do not stand in the passage."))
            else:
                with db.get_connection() as conn:
                    spans = an.spans(conn, pid, level)
            if spans:
                n = st.selectbox(tr(LEVEL_LABELS[level]), range(len(spans)), format_func=lambda i: f"{i + 1} · {text[slice(*spans[i])][:110]}", key=f"wb_span_{pid}_{level}_{len(spans)}")
                start, end = spans[n]
        st.markdown(f"<div class='anv-example' lang='bn'>{_quote({'plain_text': text, 'char_start': start or 0, 'char_end': end or 0}, len(text))}</div>", unsafe_allow_html=True)
        if level in an.SPAN_LEVELS and start is None:
            st.caption(tr("You can also select words in the Reader and choose Analyse."))
            _marks_here(ms, pid, "wb")
            return
    _mark_form(ms, doc_id, level, pid, start, end, "wb")
    with st.expander(tr("Use as evidence for a claim")):
        _evidence_form(doc_id, level, pid, start, end, "wb")
    if pid:
        _marks_here(ms, pid, "wb")


# ---------------------------------------------------------------- suggestions
def _suggest_tab(ms, docs) -> None:
    st.caption(tr("Rules propose, you decide. Verb forms and sentence types are read from endings and joining words, so expect mistakes."))
    doc_ids = [d["doc_id"] for d in docs]
    m = _pick_method(ms, "wb_sm", only=lambda m: any(c.get("suggest") for c in m["categories"]))
    c1, c2 = st.columns(2)
    if c1.button(tr("Run the rules on {count} text(s)", count=len(docs)), type="primary", key="wb_run"):
        bar = st.progress(0.0)
        total = 0
        for i, d in enumerate(doc_ids):
            with db.get_connection() as conn:                   # one text at a time, so stopping keeps what is done
                total += sum(an.run_suggestions(conn, m, [d]).values())
            bar.progress((i + 1) / len(doc_ids))
        bar.empty()
        st.toast(tr("{count} new suggestions.", count=total))
    if c2.button(tr("Clear the suggestions nobody has decided on"), key="wb_clear"):
        with db.get_connection() as conn:
            n = an.clear_open_suggestions(conn, m["id"], doc_ids)
        st.toast(tr("{count} removed.", count=n))
    with db.get_connection() as conn:
        counts = conn.execute("""SELECT f.category, f.value, COUNT(*) AS n FROM analysis_features f JOIN analysis_units u ON u.unit_id=f.unit_id AND u.deleted_at IS NULL
                                 WHERE f.method_id=? AND f.decision='open' AND f.deleted_at IS NULL AND u.doc_id IN (SELECT value FROM json_each(?))
                                 GROUP BY f.category, f.value ORDER BY f.category, n DESC""", (m["id"], json.dumps(doc_ids))).fetchall()
        accuracy = [r for r in an.rule_accuracy(conn, m["id"], doc_ids) if r["checked"]]
    if accuracy:
        with st.expander(tr("How often the rules were right"), expanded=False):
            st.dataframe(pd.DataFrame([{tr("What to mark"): mt.label((mt.category(m, r["category"]) or {}).get("name", r["category"]), _lang()), tr("Checked"): r["checked"],
                                        tr("Right"): f"{100 * r['share']:.0f}%", tr("Likely range"): f"{100 * r['low']:.0f}–{100 * r['high']:.0f}%"} for r in accuracy]),
                         hide_index=True, width="stretch")
            st.caption(tr("The range holds only if what you checked is a fair sample, not just the doubtful cases."))
    if not counts:
        st.info(tr("No suggestions are waiting for this method."))
        return
    options = [(r["category"], r["value"]) for r in counts]
    n_of = {(r["category"], r["value"]): r["n"] for r in counts}
    pick = st.selectbox(tr("Suggestions to review"), options, format_func=lambda k: f"{_value(ms, {'method_id': m['id'], 'category': k[0], 'value': k[1]})} ({i18n.num(n_of[k])})", key=f"wb_pick_{m['id']}")
    pages = max(1, math.ceil(n_of[pick] / PAGE))
    page = st.number_input(tr("Page (of {pages})", pages=pages), 1, pages, key=f"wb_rp_{m['id']}_{pick}_{pages}") if pages > 1 else 1
    with db.get_connection() as conn:
        rows = an.features(conn, doc_ids=doc_ids, method_id=m["id"], category=pick[0], value=pick[1], decisions=("open",), limit=PAGE, offset=(page - 1) * PAGE)

    def settle(ids, decision):
        with db.get_connection() as conn:
            an.decide(conn, ids, decision)
    for f in rows:
        a, b, c = st.columns([6, 1, 1], vertical_alignment="center")
        with a:
            _show(f)
            st.caption(f"{f['doc_id']} · {f['reason'] or ''}")
        b.button(tr("Right"), key=f"wb_ok_{f['feature_id']}", on_click=settle, args=([f["feature_id"]], "accepted"), width="stretch")
        c.button(tr("Wrong"), key=f"wb_no_{f['feature_id']}", on_click=settle, args=([f["feature_id"]], "rejected"), width="stretch")
    a, b = st.columns(2)
    every = [f["feature_id"] for f in rows]
    a.button(tr("All {count} here are right", count=len(rows)), key="wb_all_ok", on_click=settle, args=(every, "accepted"))
    b.button(tr("All {count} here are wrong", count=len(rows)), key="wb_all_no", on_click=settle, args=(every, "rejected"))


# ---------------------------------------------------------------- patterns
def _patterns_tab(ms, docs) -> None:
    from ui import charts
    from ui.deepmap_view import open_in_reader
    any_ = tr("Any value")
    c1, c2, c3 = st.columns(3)
    with c1:
        m = _pick_method(ms, "wb_pm")
    with c2:
        cat = _pick_category(m, "wb_pc")
    with db.get_connection() as conn:
        used = [r[0] for r in conn.execute("SELECT DISTINCT value FROM analysis_features WHERE method_id=? AND category=? AND deleted_at IS NULL ORDER BY value", (m["id"], cat["key"]))]
    value = c3.selectbox(tr("Value"), [None] + used, format_func=lambda v: any_ if v is None else mt.value_label(m, cat["key"], v, _lang()), key=f"wb_pv_{m['id']}_{cat['key']}")
    c1, c2, c3 = st.columns(3)
    group = c1.selectbox(tr("Compare by"), list(GROUP_LABELS), format_func=lambda k: tr(GROUP_LABELS[k]), key="wb_pg")
    base = c2.selectbox(tr("Rate"), list(BASE_LABELS), format_func=lambda k: tr(BASE_LABELS[k]), key="wb_pb")
    decisions = c3.multiselect(tr("Count what is"), list(DECISION_LABELS), default=["accepted"], format_func=lambda k: tr(DECISION_LABELS[k]), key="wb_pd")
    near = None
    if st.toggle(tr("Only where another mark stands in the same place"), key="wb_near"):
        a, b, c = st.columns(3)
        with a:
            m2 = _pick_method(ms, "wb_nm")
        with b:
            cat2 = _pick_category(m2, "wb_nc")
        with db.get_connection() as conn:
            used2 = [r[0] for r in conn.execute("SELECT DISTINCT value FROM analysis_features WHERE method_id=? AND category=? AND deleted_at IS NULL ORDER BY value", (m2["id"], cat2["key"]))]
        v2 = c.selectbox(tr("Value"), [None] + used2, format_func=lambda v: any_ if v is None else mt.value_label(m2, cat2["key"], v, _lang()), key=f"wb_nv_{m2['id']}_{cat2['key']}")
        near = {"method_id": m2["id"], "category": cat2["key"], "value": v2}
    spec = {"method_id": m["id"], "category": cat["key"], "value": value, "doc_ids": [d["doc_id"] for d in docs], "decisions": decisions or ["accepted"], "group": group, "base": base, "near": near}
    with db.get_connection() as conn:
        r = an.pattern(conn, spec)
    if not r["total"]:
        st.info(tr("Nothing is marked this way yet. Suggestions count only if you also choose Not decided."))
    else:
        st.markdown("**" + tr("{count} places", count=r["total"]) + "**")
        if r["by_rule"]:
            st.warning(tr("{count} of these come from rules and have not been checked by you.", count=r["by_rule"]))
        name = lambda g: mt.value_label(m, cat["key"], g, _lang()) if group == "value" else g
        table = [{tr(GROUP_LABELS[group]): name(x["group"]), tr("Places"): x["count"], tr("Size"): x["size"], tr(BASE_LABELS[base]): round(x["rate"], 2)} for x in r["rows"]]
        if len(r["rows"]) > 1:
            title = _value(ms, {"method_id": m["id"], "category": cat["key"], "value": value}) if value else mt.label(cat["name"], _lang())
            charts.show(figures.Chart("barh", [{"group": name(x["group"])[:48], "rate": round(x["rate"], 2)} for x in r["rows"][:25]], x="rate", y="group", title=title,
                                      subtitle=tr("{count} places", count=r["total"]), x_title=tr(BASE_LABELS[base]), y_title=""), "wb_pattern", file_name="anvaya_pattern", heading=title)
        st.dataframe(pd.DataFrame(table), hide_index=True, width="stretch")
        with st.expander(tr("The places themselves")):
            pages = max(1, math.ceil(r["total"] / PAGE))
            page = st.number_input(tr("Page (of {pages})", pages=pages), 1, pages, key=f"wb_pp_{pages}") if pages > 1 else 1
            for f in r["hits"][(page - 1) * PAGE:page * PAGE]:
                a, b = st.columns([6, 1], vertical_alignment="center")
                with a:
                    _show(f)
                    st.caption(f"{f['title']} · {mt.value_label(m, f['category'], f['value'], _lang())} · {tr(BY_LABELS[f['produced_by']])}")
                if f["passage_id"] and b.button(tr("Open"), key=f"wb_open_{f['feature_id']}"):
                    open_in_reader(f["doc_id"], f["passage_id"])
        out = pd.DataFrame([{k: f[k] for k in ("doc_id", "title", "author", "passage_id", "level", "surface_form", "category", "value", "produced_by", "tool", "decision", "method_id", "method_version", "note")} for f in r["hits"]])
        st.download_button(tr("Download the places (CSV)"), data=out.to_csv(index=False).encode("utf-8-sig"), file_name="anvaya_pattern.csv", mime="text/csv", key="wb_pcsv", on_click="ignore")
        c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
        title = c1.text_input(tr("Name, to keep this pattern as evidence"), key="wb_pname")
        if c2.button(tr("Keep pattern"), key="wb_psave", disabled=not title.strip()):
            with db.get_connection() as conn:
                an.save_pattern(conn, title, spec)
            st.toast(tr("Pattern kept. Use it on the page Claims and Arguments."))
    with db.get_connection() as conn:
        kept = an.patterns(conn)
    if kept:
        with st.expander(tr("Kept patterns")):
            for q in kept:
                a, b, c = st.columns([5, 1.4, 1], vertical_alignment="center")
                a.markdown(f"**{html.escape(q['name'])}** · {i18n.num(q['result_count'] or 0)}")
                if b.button(tr("Count again"), key=f"wb_re_{q['pattern_id']}"):
                    with db.get_connection() as conn:
                        old, now = an.rerun_pattern(conn, q["pattern_id"])
                    st.toast(f"{q['name']}: {old} → {now}")
                if c.button(tr("Remove"), key=f"wb_rm_{q['pattern_id']}"):
                    with db.get_connection() as conn:
                        an.delete_pattern(conn, q["pattern_id"])
                    st.rerun()


# ---------------------------------------------------------------- samples
def _sample_tab(ms, docs) -> None:
    st.caption(tr("A large corpus cannot be marked by hand. Draw a random sample, mark it, and see what it says about the whole and how sure that is."))
    with st.expander(tr("Draw a new sample")), st.form("wb_draw"):
        c1, c2, c3, c4 = st.columns([3, 2, 1.5, 1.5])
        name = c1.text_input(tr("Name"))
        level = c2.selectbox(tr("Made of"), ["sentence", "paragraph"], format_func=lambda k: tr(LEVEL_LABELS[k]))
        size = c3.number_input(tr("How many"), 5, 2000, 100, 5)
        seed = c4.number_input(tr("Number to repeat it by"), 0, 999999, 1)
        if st.form_submit_button(tr("Draw"), type="primary"):
            try:
                with db.get_connection() as conn:
                    an.draw_sample(conn, name, [d["doc_id"] for d in docs], level, int(size), int(seed))
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
    with db.get_connection() as conn:
        ss = {s["sample_id"]: s for s in an.samples(conn)}
    if not ss:
        return
    s = ss[st.selectbox(tr("Sample"), list(ss), format_func=lambda k: f"{ss[k]['name']} · {len(ss[k]['items'])}", key="wb_sample")]
    m = _pick_method(ms, "wb_ssm", only=lambda m: any(s["level"] in c["levels"] for c in m["categories"]))
    c = _pick_category(m, "wb_ssc", s["level"])
    with db.get_connection() as conn:
        r = an.sample_result(conn, s, m["id"], c["key"])
        u = an.unit(conn, r["next"]) if r["next"] else None
    st.progress(r["marked"] / max(1, r["size"]), text=tr("{marked} of {size} marked, drawn from {population}", marked=r["marked"], size=r["size"], population=r["population"]))
    if r["missing"]:
        st.warning(tr("{count} places of the sample are gone from the text.", count=r["missing"]))
    if u:
        with st.container(border=True):
            _show(u)
            st.caption(f"{u['title']} · {u['passage_id']}")
            value = _value_input(m, c, "wb_sv")
            if st.button(tr("Save and go to the next"), type="primary", key=f"wb_snext_{u['unit_id']}", disabled=not value):
                with db.get_connection() as conn:
                    an.add_feature(conn, u["unit_id"], m, c["key"], value)
                st.rerun()
    if r["rows"]:
        st.dataframe(pd.DataFrame([{tr("Value"): mt.value_label(m, c["key"], x["value"], _lang()), tr("Places"): x["count"], tr("Share"): f"{100 * x['share']:.0f}%",
                                    tr("Likely range in the whole"): f"{100 * x['low']:.0f}–{100 * x['high']:.0f}%"} for x in r["rows"]]), hide_index=True, width="stretch")
        if r["marked"] < r["size"]:
            st.caption(tr("The sample is not finished, so these shares may still change."))


# ---------------------------------------------------------------- versions
_COLOUR = {"added": "var(--anv-green-soft, #E3EBDF)", "removed": "#F3E1DD", "reworded": "#F4E6C8", "spelling": "#E4E9EE"}


def _changes_html(changes, side: int) -> str:
    out = []
    for ch in changes:
        words = ch[1 + side]
        if words:
            out.append(html.escape(words) if ch[0] == "same" else f"<span style='background:{_COLOUR[ch[0]]};color:#2B2A26;border-radius:2px;padding:0 2px'>{html.escape(words)}</span>")
    return " ".join(out)


def _versions_tab() -> None:
    with db.get_connection() as conn:
        docs = {d["doc_id"]: f"{d['doc_id']} · {d['title']}" for d in db.list_documents(conn)}
    if len(docs) < 2:
        st.info(tr("Import both versions as separate texts first."))
        return
    ids = list(docs)
    c1, c2 = st.columns(2)
    a = c1.selectbox(tr("First version"), ids, format_func=docs.get, key="wb_va")
    b = c2.selectbox(tr("Second version"), [i for i in ids if i != a], format_func=docs.get, key="wb_vb")
    kind = st.radio(tr("These are"), ["Two editions", "A text and its translation"], horizontal=True, format_func=i18n.tr, key="wb_vk")
    if not st.toggle(tr("Compare"), key=f"wb_vgo_{a}_{b}"):
        return
    with db.get_connection() as conn:
        if kind == "Two editions":
            r = versions.compare_editions(conn, a, b)
        else:
            rows = versions.align_translation(conn, a, b)
    if kind == "Two editions":
        st.markdown(" · ".join(f"{tr(CHANGE_LABELS[k])}: **{i18n.num(n)}**" for k, n in r["counts"].items() if n))
        st.caption(tr("Green: added. Red: removed. Yellow: reworded. Blue: spelling."))
        rows = [x for x in r["rows"] if x["kind"] not in ("same",)] if st.toggle(tr("Only what differs"), value=True, key="wb_vd") else r["rows"]
        table = pd.DataFrame([{"change": x["kind"], "first": x["a"]["plain_text"] if x["a"] else "", "second": x["b"]["plain_text"] if x["b"] else "",
                               "first_passage": x["a"]["passage_id"] if x["a"] else "", "second_passage": x["b"]["passage_id"] if x["b"] else ""} for x in r["rows"]])
    else:
        st.caption(tr("Passages are paired by section and order, not by meaning. A different number of sentences shows where to look."))
        table = pd.DataFrame([{"first": x["a"]["plain_text"] if x["a"] else "", "second": x["b"]["plain_text"] if x["b"] else ""} for x in rows])
    pages = max(1, math.ceil(len(rows) / PAGE))
    page = st.number_input(tr("Page (of {pages})", pages=pages), 1, pages, key=f"wb_vp_{pages}") if pages > 1 else 1
    for x in rows[(page - 1) * PAGE:page * PAGE]:
        l, m = st.columns(2)
        for col, p, side in ((l, x["a"], 0), (m, x["b"], 1)):
            with col, st.container(border=True):
                if p is None:
                    st.caption("∅")
                    continue
                body = _changes_html(x["changes"], side) if x.get("changes") else html.escape(p["plain_text"])
                st.markdown(f"<div lang='bn'>{body}</div>", unsafe_allow_html=True)
                extra = f" · {tr('{count} sentences', count=x['sentences'][side])}" if x.get("sentences") else f" · {tr(CHANGE_LABELS[x['kind']])}"
                st.caption(p["passage_id"] + extra)
    st.download_button(tr("Download the comparison (CSV)"), data=table.to_csv(index=False).encode("utf-8-sig"), file_name=f"anvaya_{a}_{b}.csv", mime="text/csv", key="wb_vcsv", on_click="ignore")


# ---------------------------------------------------------------- methods
def _methods_tab(ms) -> None:
    st.caption(tr("A method is a file. Download one, change its categories, give it a new id or version, and add it here."))
    m = _pick_method(ms, "wb_mm")
    st.markdown(f"**{html.escape(mt.label(m['name'], _lang()))}** · {html.escape(str(m['version']))}" + (f" · {tr('yours')}" if m.get("mine") else ""))
    if m.get("description"):
        st.write(mt.label(m["description"], _lang()))
    st.dataframe(pd.DataFrame([{tr("What to mark"): mt.label(c["name"], _lang()), tr("Level"): ", ".join(tr(LEVEL_LABELS[x]) for x in c["levels"]),
                                tr("Values"): tr("your own words") if c.get("free") else ", ".join(mt.label(v["name"], _lang()) for v in c["values"]),
                                tr("Suggested by a rule"): "✓" if c.get("suggest") else ""} for c in m["categories"]]), hide_index=True, width="stretch")
    st.download_button(tr("Download this method"), data=json.dumps({k: v for k, v in m.items() if k != "mine"}, ensure_ascii=False, indent=1).encode("utf-8"),
                       file_name=f"{m['id']}.json", mime="application/json", key="wb_mdl", on_click="ignore")
    up = st.file_uploader(tr("Add a method file"), type=["json"], key="wb_mup")
    if up is not None and st.button(tr("Add method"), key="wb_madd"):
        try:
            new = mt.save_user_method(up.getvalue())
            st.success(tr("The method '{name}' can now be used.", name=mt.label(new["name"], _lang())))
        except (ValueError, UnicodeDecodeError) as exc:
            st.error(str(exc))


def render(docs: list) -> None:
    ms = _methods()
    tabs = st.tabs([tr("Mark"), tr("Suggestions"), tr("Patterns"), tr("Sample"), tr("Compare versions"), tr("Methods")])
    for tab, body in zip(tabs, (lambda: _mark_tab(ms, docs), lambda: _suggest_tab(ms, docs), lambda: _patterns_tab(ms, docs), lambda: _sample_tab(ms, docs), _versions_tab, lambda: _methods_tab(ms))):
        with tab:
            body()
