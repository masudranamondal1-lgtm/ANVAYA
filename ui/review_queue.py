"""Candidate Review: review by word (grouped), and the decisions/corrections panel."""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

from database import db, entity_ops as ops, lexicon
from ui import components, bengali_text, tokens, corrections_view
from utils import i18n
from modules import wikidata_lookup
from modules.bengali_nlp import variants
from modules.bengali_nlp.morphology.suffixes import suffix_splits

DECISIONS = ["Create new entity", "Link to existing entity", "Reject (not an entity)", "Reject and never suggest this word again"]


def _mark(text, start, end, width=110):
    return bengali_text.snippet_html(text, start, end, width)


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


DECISION_KEYS = {"Create new entity": "create", "Link to existing entity": "link", "Reject (not an entity)": "reject",
                 "Reject and never suggest this word again": "never"}


def _method_tags(methods: str | None) -> list[str]:
    tags = []
    for m in (methods or "").split(","):
        m = m.strip()
        if not m:
            continue
        if m.startswith(("dictionary", "lexicon")):
            tag = i18n.term("dictionary_based", first_use=False)
        elif m.startswith(("karaka_", "grammar_")):
            tag = i18n.term("grammar_based", first_use=False)
        elif m == "returned_for_review":
            tag = i18n.t("review.method.returned")
        else:
            tag = i18n.term("rule_based", first_use=False)
        if tag not in tags:
            tags.append(tag)
    return tags


def _chip(text: str, colour: str | None = None, cls: str = "anv-chip") -> str:
    dot = f"<span class='anv-dot' style='background:{colour}'></span>" if colour else ""
    return f"<span class='{cls}'>{dot}{html.escape(text)}</span>"


def _parse_point(coord: str):
    """'Point(88.9 22.6)' -> (lat, lon)"""
    try:
        lon, lat = coord.strip()[len("Point("):-1].split()
        return float(lat), float(lon)
    except (ValueError, AttributeError):
        return None


def attach_wikidata(conn, entity_id: str, item: dict, note: str = "Matched in Candidate Review") -> None:
    """Record the Wikidata identifier on an entity; add coordinates only if it has none."""
    db.init_external_authorities(conn)
    auth = conn.execute("SELECT authority_id FROM external_authorities WHERE namespace = 'wikidata'").fetchone()
    if auth:
        db.add_entity_identifier(conn, entity_id, auth[0], item["qid"], f"http://www.wikidata.org/entity/{item['qid']}",
                                 item.get("label_bn") or item.get("label_en") or item["qid"], researcher_note=note)
    point = _parse_point(item.get("coord") or "")
    if point:
        from modules import locations
        try:            # the main location if the place has none; otherwise a candidate to compare in Spatial Analysis
            locations.add_geometry(conn, entity_id, locations.point(point[0], point[1]), role="site", source=f"Wikidata {item['qid']} (P625)",
                                   source_id=item["qid"], certainty="Authority", only_if_unlocated=True)
        except ValueError:
            pass


def _wikidata_panel(doc_id: str, groups, cat_name) -> None:
    """Look up pending words on Wikidata (on request) and offer the ones that agree for bulk acceptance."""
    t = i18n.t
    words = [g["surface_form"] for g in groups]
    found = wikidata_lookup.cached(words)
    missing = [w for w in words if w not in found]
    with st.container(border=True):
        c1, c2 = st.columns([3, 1.4], vertical_alignment="center")
        matched = [w for w in words if wikidata_lookup.useful_items(found.get(w))]
        c1.markdown(f"**Wikidata** · {t('review.wd.status', looked=i18n.num(len(found)), total=i18n.num(len(words)), matched=i18n.num(len(matched)))}")
        c1.caption(t("review.wd.privacy"))
        if missing and c2.button(t("review.wd.lookup", count=i18n.num(len(missing))), key=f"wd_lookup_{doc_id}", width="stretch"):
            run_lookup(missing)
            st.rerun()
        agreeing = []
        for g in groups:
            entry = found.get(g["surface_form"])
            items = wikidata_lookup.useful_items(entry)
            if items:
                agreeing.append((g, {**entry, "items": items}, wikidata_lookup.agrees(items[0], cat_name.get(g["category_id"]))))
        if agreeing:
            with st.expander(t("review.wd.bulk.title", count=i18n.num(len(agreeing))), expanded=True):
                _bulk_accept(doc_id, agreeing, cat_name)


def run_lookup(words) -> None:
    t = i18n.t
    bar = st.progress(0.0, text=t("review.wd.looking"))
    try:
        wikidata_lookup.lookup(words, progress=lambda d, n: bar.progress(d / n if n else 1.0, text=t("review.wd.looking")))
        enriched = {"confirmed": 0, "categorised": 0}
        doc_id = st.session_state.get("selected_doc")
        if doc_id:
            with db.get_connection() as conn:
                enriched = wikidata_lookup.enrich_candidates(conn, doc_id, db.get_categories(conn, st.session_state.get("active_profile_id")))
        st.session_state["ai_review_flash"] = t("review.wd.done", count=i18n.num(len(words))) + (
            " " + i18n.tr("Wikidata confirmed {confirmed} rule-based suggestion(s) and categorised {categorised}.", **enriched)
            if enriched["confirmed"] or enriched["categorised"] else "")
    except Exception as exc:  # network errors are reported briefly, never fatal
        import logging
        logging.getLogger(__name__).warning("Wikidata lookup failed: %s", exc)
        st.session_state["ai_review_flash_error"] = t("review.wd.failed")
    finally:
        bar.empty()


def _bulk_accept(doc_id, agreeing, cat_name) -> None:
    t = i18n.t
    profile_id = st.session_state.get("active_profile_id")
    with db.get_connection() as conn:
        entities = [dict(e) for e in db.get_entities(conn, profile_id)]
    rows, plans = [], []
    for g, entry, fits in agreeing:
        item, form = entry["items"][0], entry.get("form") or g["surface_form"]
        match_id, _how = variants.match_entity(form, entities)
        by_id = {e["entity_id"]: e for e in entities}
        action = t("review.wd.bulk.link", name=by_id[match_id]["canonical_name"]) if match_id else t("review.wd.bulk.create", name=form)
        plans.append({"g": g, "item": item, "form": form, "match": match_id})
        rows.append({t("review.wd.col.use"): fits, i18n.tr("Reject"): False, i18n.tr("Category agrees"): fits, t("review.wd.col.word"): g["surface_form"], t("review.wd.col.times"): g["n"],
                     t("review.wd.col.item"): f"{item.get('label_bn') or item.get('label_en')} ({item['qid']})",
                     t("review.wd.col.desc"): item.get("description") or "", t("review.wd.col.action"): action})
    frame = pd.DataFrame(rows)
    st.caption(i18n.tr("Tick Use to accept or Reject to refuse; the buttons below apply to every ticked row."))
    b1, b2, b3 = st.columns(3)
    bulk_key = f"wd_bulk_v_{doc_id}"
    for col, label, use, rej in ((b1, i18n.tr("Use all"), True, False), (b2, i18n.tr("Reject all"), False, True),
                                 (b3, i18n.tr("Clear all"), False, False)):
        if col.button(label, key=f"wd_all_{label}_{doc_id}", width="stretch"):
            st.session_state[bulk_key] = (st.session_state.get(bulk_key, (0,))[0] + 1, use, rej)
    v = st.session_state.get(bulk_key)
    if v and len(v) == 3:
        frame[t("review.wd.col.use")], frame[i18n.tr("Reject")] = v[1], v[2]
    edited = st.data_editor(frame, hide_index=True, width="stretch", key=f"wd_bulk_{doc_id}_{v[0] if v else 0}",
                            disabled=[c for c in frame.columns if c not in (t("review.wd.col.use"), i18n.tr("Reject"))])
    refuse = edited[i18n.tr("Reject")].tolist()
    chosen = [p for p, use, no in zip(plans, edited[t("review.wd.col.use")].tolist(), refuse) if use and not no]
    corrections_view.wikidata_reject(doc_id, plans, refuse)
    st.caption(t("review.wd.bulk.note"))
    ok = st.checkbox(t("review.wd.bulk.confirm", count=i18n.num(len(chosen))), key=f"wd_bulk_ok_{doc_id}")
    if st.button(t("review.wd.bulk.apply", count=i18n.num(len(chosen))), type="primary", disabled=not (ok and chosen), key=f"wd_bulk_go_{doc_id}"):
        linked = 0
        with db.get_connection() as conn:
            for p in chosen:
                g, item, form = p["g"], p["item"], p["form"]
                target = p["match"] or ops.create_entity(conn, profile_id, form, g["category_id"], None,
                                                         f"Wikidata {item['qid']}: {item.get('description') or ''}".strip(": "))
                attach_wikidata(conn, target, item, "Matched on Wikidata in Candidate Review (bulk)")
                rel = (0, len(form)) if g["surface_form"].startswith(form) else (None, None)
                n, _skipped = ops.accept_candidates_by_surface(conn, doc_id, g["surface_form"], target, rel[0], rel[1], form if rel[0] is not None else None)
                linked += n
        st.session_state["ai_review_flash"] = t("review.wd.bulk.done", words=i18n.num(len(chosen)), count=i18n.num(linked))
        st.rerun()


def _go(key: str, value: str) -> None:
    st.session_state[key] = value


def _example(text: str, start: int, end: int, width: int = 45) -> str:
    """A short plain-text context with the word in [brackets], for the table."""
    a = bengali_text.cluster_start(text, max(0, start - width))
    b = bengali_text.cluster_end(text, min(len(text), end + width))
    s, e = bengali_text.display_span(text, start, end)
    return ("…" if a else "") + text[a:s] + "[" + text[s:e] + "]" + text[e:b] + ("…" if b < len(text) else "")


DECIDE = ["", "accept", "reject", "never"]


def render_table(doc_id: str, profile_id: int, categories, min_conf: float) -> None:
    """All pending words at once: decide, edit the text to link, the name and the category, then apply together."""
    t = i18n.t
    with db.get_connection() as conn:
        groups = ops.pending_groups(conn, doc_id, min_conf)
        entities = [dict(e) for e in db.get_entities(conn, profile_id)]
        firsts = {g["surface_form"]: ops.group_samples(conn, doc_id, g["surface_form"], limit=1) for g in groups}
    if not groups:
        st.info(t("review.none"))
        return
    st.session_state["active_profile_id"] = profile_id
    cat_name = {c["category_id"]: c["name"] for c in categories}
    cat_by_label = {i18n.category(c["name"]): c["category_id"] for c in categories}
    by_id = {e["entity_id"]: e for e in entities}
    _wikidata_panel(doc_id, groups, cat_name)
    found = wikidata_lookup.cached([g["surface_form"] for g in groups])
    st.caption(t("table.hint"))

    rows, meta = [], []
    for g in groups:
        form = g["surface_form"]
        sample = (firsts.get(form) or [None])[0]
        match_id, _how = variants.match_entity(form, entities)
        if not match_id:
            for stem, *_ in suffix_splits(form)[:1]:
                match_id, _how = variants.match_entity(stem, entities)
        useful = wikidata_lookup.useful_items(found.get(form))
        agree = useful[0] if useful and wikidata_lookup.agrees(useful[0], cat_name.get(g["category_id"])) else None
        suggested_text = form
        name = by_id[match_id]["canonical_name"] if match_id else form
        rows.append({
            "decision": "", "word": form, "times": g["n"],
            "example": _example(sample["plain_text"], sample["char_start"], sample["char_end"]) if sample else "",
            "text": suggested_text, "name": name,
            "category": i18n.category(by_id[match_id]["category_name"]) if match_id else i18n.category(cat_name.get(g["category_id"])),
            "links_to": by_id[match_id]["canonical_name"] if match_id else t("table.new"),
            "wikidata": f"✓ {agree.get('label_bn') or agree.get('label_en')} ({agree['qid']})" if agree else "",
            "method": ", ".join(_method_tags(g["methods"])),
        })
        meta.append({"g": g, "match": match_id, "agree": agree})
    frame = pd.DataFrame(rows)
    labels = {"": "—", "accept": t("table.accept"), "reject": t("table.reject"), "never": t("table.never")}
    a1, a2 = st.columns([3, 1.3], vertical_alignment="bottom")
    every = a1.selectbox(i18n.tr("Set the same decision for every word in the table"), list(labels), format_func=labels.get, key=f"tbl_every_{doc_id}")
    if a2.button(i18n.tr("Fill the Decision column"), key=f"tbl_every_go_{doc_id}", width="stretch"):
        st.session_state[f"tbl_all_{doc_id}"] = every
        st.session_state[f"tbl_v_{doc_id}"] = st.session_state.get(f"tbl_v_{doc_id}", 0) + 1
    frame["decision"] = st.session_state.get(f"tbl_all_{doc_id}", "")
    frame["decision"] = frame["decision"].map(labels)
    version = st.session_state.get(f"tbl_v_{doc_id}", 0)
    edited = st.data_editor(
        frame, hide_index=True, width="stretch", height=min(40 + 35 * len(rows), 620), key=f"tbl_{doc_id}_{min_conf}_{version}",
        disabled=["word", "times", "example", "links_to", "wikidata", "method"],
        column_order=["decision", "word", "times", "text", "name", "category", "links_to", "example", "wikidata", "method"],
        column_config={
            "decision": st.column_config.SelectboxColumn(t("table.col.decision"), options=list(labels.values()), required=True, width=120),
            "word": st.column_config.TextColumn(t("review.col.word"), width=140),
            "times": st.column_config.NumberColumn(t("review.col.times"), format="%d", width=60),
            "text": st.column_config.TextColumn(t("table.col.text"), help=t("table.col.text.help"), width=140),
            "name": st.column_config.TextColumn(t("review.name"), help=t("table.col.name.help"), width=140),
            "category": st.column_config.SelectboxColumn(t("review.category"), options=sorted(cat_by_label), width=150),
            "links_to": st.column_config.TextColumn(t("table.col.links"), width=130),
            "example": st.column_config.TextColumn(t("review.examples"), width=420),
            "wikidata": st.column_config.TextColumn("Wikidata", width="small"),
            "method": st.column_config.TextColumn(t("review.col.method"), width="small")})
    back = {v: k for k, v in labels.items()}
    chosen = [(m, r) for m, r in zip(meta, edited.to_dict("records")) if back.get(r["decision"], "")]
    c1, c2 = st.columns([1.4, 3], vertical_alignment="center")
    go = c1.button(t("table.apply", count=i18n.num(len(chosen))), type="primary", disabled=not chosen, key=f"tbl_go_{doc_id}")
    c2.caption(t("table.apply.note"))
    if not go:
        return
    done = {"linked": 0, "created": 0, "rejected": 0, "words": 0}
    problems = []
    with db.get_connection() as conn:
        live = [dict(e) for e in db.get_entities(conn, profile_id)]
        for m, r in chosen:
            g, form, decision = m["g"], m["g"]["surface_form"], back[r["decision"]]
            try:
                if decision in ("reject", "never"):
                    done["rejected"] += ops.reject_group(conn, doc_id, form, never_again=decision == "never")
                    done["words"] += 1
                    continue
                text = (r["text"] or "").strip() or form
                rel = form.find(text)
                if rel < 0:
                    raise ValueError(t("table.err.text", word=form, text=text))
                name = (r["name"] or "").strip() or text
                target, _how = variants.match_entity(name, live)
                if not target:
                    cat_id = cat_by_label.get(r["category"]) or g["category_id"]
                    target = ops.create_entity(conn, profile_id, name, cat_id)
                    live.append({"entity_id": target, "canonical_name": name, "alt_names": "", "category_name": cat_name.get(cat_id)})
                    done["created"] += 1
                if m["agree"]:
                    attach_wikidata(conn, target, m["agree"], "Matched on Wikidata in Candidate Review (table)")
                linked, _skipped = ops.accept_candidates_by_surface(conn, doc_id, form, target, rel, rel + len(text), text)
                done["linked"] += linked
                done["words"] += 1
            except ValueError as exc:
                problems.append(str(exc))
    st.session_state[f"tbl_v_{doc_id}"] = version + 1
    st.session_state["ai_review_flash"] = t("table.done", words=i18n.num(done["words"]), linked=i18n.num(done["linked"]),
                                            created=i18n.num(done["created"]), rejected=i18n.num(done["rejected"]))
    if problems:
        st.session_state["ai_review_flash_error"] = " ".join(problems)
    st.rerun()


def render_grouped(doc_id: str, profile_id: int, categories, min_conf: float) -> None:
    t = i18n.t
    with db.get_connection() as conn:
        groups = ops.pending_groups(conn, doc_id, min_conf)
        entities = [dict(e) for e in db.get_entities(conn, profile_id)]
    if not groups:
        st.info(t("review.none"))
        return
    theme_name = st.session_state.get("theme_mode")
    cat_name = {c["category_id"]: c["name"] for c in categories}
    st.session_state["active_profile_id"] = profile_id
    _wikidata_panel(doc_id, groups, cat_name)
    st.caption(t("review.summary", words=i18n.num(len(groups)), count=i18n.num(sum(g["n"] for g in groups))))
    with st.expander(t("review.overview")):
        st.dataframe(pd.DataFrame([{t("review.col.word"): g["surface_form"], t("review.col.times"): g["n"],
                                    t("review.col.category"): i18n.category(cat_name.get(g["category_id"])),
                                    t("review.col.confidence"): round(g["confidence"] or 0, 2), t("review.col.method"): ", ".join(_method_tags(g["methods"]))}
                                   for g in groups]), hide_index=True, width="stretch", height=260)
    by_form = {g["surface_form"]: g for g in groups}
    forms = list(by_form)
    word_key = f"grp_word_{doc_id}"
    if st.session_state.get(word_key) not in by_form:
        st.session_state.pop(word_key, None)
    pending_next = st.session_state.pop(f"_grp_next_{doc_id}", None)
    if pending_next in by_form:
        st.session_state[word_key] = pending_next
    form = st.selectbox(t("review.word"), forms, key=word_key,
                        format_func=lambda f: f"{f}  ·  {by_form[f]['n']}×  ·  {i18n.category(cat_name.get(by_form[f]['category_id']))}")
    pos = forms.index(form)
    g = by_form[form]
    with db.get_connection() as conn:
        samples = ops.group_samples(conn, doc_id, form, limit=12)
        lex_entry = None
    wd = wikidata_lookup.cached([form]).get(form)
    suggested = cat_name.get(g["category_id"])

    with st.container(border=True):
        chips = [_chip(i18n.category(suggested), tokens.category_colour(suggested, theme_name))] + [_chip(m, None, "anv-tag") for m in _method_tags(g["methods"])]
        st.markdown(f"<div class='anv-card-head'><span class='anv-state'>{html.escape(t('review.state.pending'))} · "
                    f"{html.escape(t('review.position', pos=i18n.num(pos + 1), total=i18n.num(len(forms))))}</span>"
                    f"<div class='anv-word' lang='bn'>{html.escape(form)}</div>"
                    f"<div class='anv-chips'>{''.join(chips)}<span class='anv-meta'>{html.escape(t('review.meta', count=i18n.num(g['n']), conf=round(g['confidence'] or 0, 2)))}</span></div></div>",
                    unsafe_allow_html=True)
        if samples and samples[0]["contextual_evidence"]:
            st.caption(samples[0]["contextual_evidence"])
        for s_ in samples[:2]:
            st.markdown(f"<div class='anv-example' lang='bn'>{_mark(s_['plain_text'], s_['char_start'], s_['char_end'])}</div>", unsafe_allow_html=True)
        if len(samples) > 2:
            with st.expander(t("review.more", count=i18n.num(min(len(samples), g["n"]) - 2))):
                for s_ in samples[2:]:
                    st.markdown(f"<div class='anv-example' lang='bn'>{_mark(s_['plain_text'], s_['char_start'], s_['char_end'])}</div>", unsafe_allow_html=True)
        if g["n"] > len(samples):
            st.caption(t("review.and_more", count=i18n.num(g["n"] - len(samples))))
        st.markdown("<div class='anv-subhead'></div>", unsafe_allow_html=True)
        chosen_item = None
        useful = wikidata_lookup.useful_items(wd)
        if wd is not None:
            if useful:
                options = ["none"] + [it["qid"] for it in useful]
                by_q = {it["qid"]: it for it in useful}
                default = 1 if wikidata_lookup.agrees(useful[0], suggested) else 0

                def _fmt(q):
                    if q == "none":
                        return t("review.wd.none")
                    it = by_q[q]
                    agree = " ✓" if wikidata_lookup.agrees(it, suggested) else ""
                    return f"{it.get('label_bn') or it.get('label_en')} · {it.get('description') or ', '.join(it['types'][:2])} ({q}){agree}"
                pick = st.radio(t("review.wd.match"), options, index=default, format_func=_fmt, key=f"grp_wd_{doc_id}_{form}",
                                help=t("review.wd.match.help"))
                chosen_item = by_q.get(pick)
            else:
                st.caption(t("review.wd.nomatch"))
        spans = _span_options(form)
        span = st.selectbox(t("review.span"), list(spans), key=f"grp_span_{doc_id}_{form}")
        rel_start, rel_end = spans[span]
        match_id, match_how = variants.match_entity(span, entities)
        decision = st.radio(t("review.decision"), list(DECISION_KEYS), index=1 if match_id else 0, horizontal=True,
                            key=f"grp_dec_{doc_id}_{form}_{match_id}", format_func=lambda d: t(f"review.decision.{DECISION_KEYS[d]}"))
        target = None
        with db.get_connection() as conn:
            lex_entry = lexicon.lookup(conn, profile_id, span)
        if decision == "Create new entity":
            if lex_entry:
                st.caption(t("review.lexicon", group=lex_entry["group_label"] or "", sci=lex_entry["scientific_name"] or "",
                             qid=lex_entry["wikidata_id"] or ""))
            name = st.text_input(t("review.name"), value=variants.base_name(span) if g["methods"] and "fused" in g["methods"] else span,
                                 key=f"grp_name_{doc_id}_{form}_{span}")
            cat_choice = components.category_picker(categories, suggested, key=f"grp_cat_{doc_id}_{form}", label=t("review.category"))
            aliases = st.text_input(t("review.aliases"), value="" if span == form else form, key=f"grp_alias_{doc_id}_{form}_{span}")
            if match_id:
                st.warning(t("review.exists", how=match_how))
        elif decision == "Link to existing entity":
            ids = [e["entity_id"] for e in entities]
            by_id = {e["entity_id"]: e for e in entities}
            if not ids:
                st.info(t("review.no_entities"))
            else:
                target = st.selectbox(t("review.existing"), ids, index=ids.index(match_id) if match_id in ids else None,
                                      placeholder=t("reader.annotate.choose"),
                                      format_func=lambda x: f"{by_id[x]['canonical_name']} · {by_id[x]['category_name']}",
                                      key=f"grp_target_{doc_id}_{form}_{span}")
                if match_id and target == match_id:
                    st.caption(t("reader.annotate.preselected", how=match_how))
        label = t(f"review.apply.{DECISION_KEYS[decision]}", count=i18n.num(g["n"]), word=form)
        apply = st.button(label, type="primary", key=f"grp_apply_{doc_id}_{form}")
        if apply:
            try:
                with db.get_connection() as conn:
                    if decision.startswith("Reject"):
                        n = ops.reject_group(conn, doc_id, form, never_again=decision.endswith("again"))
                        msg = t("review.done.rejected", count=i18n.num(n), word=form)
                    else:
                        if decision == "Create new entity":
                            alias_text = ", ".join(a.strip() for a in aliases.split(",") if a.strip() and a.strip() != name.strip()) or None
                            desc = None
                            if lex_entry and (lex_entry["scientific_name"] or lex_entry["wikidata_id"]):
                                desc = "; ".join(x for x in (lex_entry["scientific_name"] and f"Scientific name: {lex_entry['scientific_name']}",
                                                              lex_entry["wikidata_id"] and f"Wikidata: {lex_entry['wikidata_id']}") if x)
                            elif chosen_item and chosen_item.get("description"):
                                desc = f"Wikidata {chosen_item['qid']}: {chosen_item['description']}"
                            target = ops.create_entity(conn, profile_id, name, components.resolve_category(conn, profile_id, cat_choice), alias_text, desc)
                            if lex_entry and lex_entry["wikidata_id"]:
                                db.init_external_authorities(conn)
                                auth = conn.execute("SELECT authority_id FROM external_authorities WHERE namespace = 'wikidata'").fetchone()
                                if auth:
                                    db.add_entity_identifier(conn, target, auth[0], lex_entry["wikidata_id"],
                                                             f"http://www.wikidata.org/entity/{lex_entry['wikidata_id']}", lex_entry["term"],
                                                             researcher_note="From the Wikidata lexicon seed")
                        if not target:
                            raise ValueError(t("review.choose_target"))
                        if chosen_item:
                            attach_wikidata(conn, target, chosen_item)
                        linked, skipped = ops.accept_candidates_by_surface(conn, doc_id, form, target, rel_start, rel_end, span)
                        msg = t("review.done.linked", count=i18n.num(linked), word=span) + (" " + t("review.done.skipped", count=i18n.num(skipped)) if skipped else "")
                st.session_state["ai_review_flash"] = msg
                rest = [f for f in forms if f != form]
                if rest:
                    st.session_state[f"_grp_next_{doc_id}"] = rest[min(pos, len(rest) - 1)]   # move on to the next word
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
