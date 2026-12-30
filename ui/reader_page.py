"""Reader: a centred book page with paragraph numbers, highlights by category,
hover cards, and select-to-annotate."""
from __future__ import annotations

import math

import streamlit as st

from database import db, entity_ops
from modules.bengali_nlp import variants as name_variants
from ui import nav, components, reader_view, tokens, corrections_view, workbench_page
from modules import spatial, figures, corrections as corrections_lib
from utils import app_settings, i18n

PAGE_SIZE = 25


@st.cache_data(show_spinner=False, max_entries=8)
def _paragraph_numbers(db_path: str, doc_id: str, passage_count: int) -> dict[str, int]:
    """Paragraph number for every paragraph passage of a document (headings get none)."""
    with db.get_connection(db_path) as conn:
        rows = conn.execute("SELECT passage_id, passage_type FROM passages WHERE doc_id=? ORDER BY sequence", (doc_id,)).fetchall()
    numbers, n = {}, 0
    for r in rows:
        if r["passage_type"] != "heading":
            n += 1
            numbers[r["passage_id"]] = n
    return numbers


def _mentions(conn, doc_id):
    return [dict(r) for r in conn.execute("""
        SELECT m.mention_id, m.passage_id, m.char_start, m.char_end, m.entity_id,
               e.canonical_name, COALESCE(c.name, '') AS category, COALESCE(t.total, 0) AS total
        FROM mentions m JOIN entities e ON e.entity_id = m.entity_id
        LEFT JOIN entity_categories c ON c.category_id = e.category_id
        LEFT JOIN (SELECT entity_id, COUNT(*) AS total FROM mentions WHERE deleted_at IS NULL GROUP BY entity_id) t ON t.entity_id = m.entity_id
        WHERE m.doc_id = ? AND m.char_start IS NOT NULL AND m.deleted_at IS NULL AND e.deleted_at IS NULL""", (doc_id,))]


def _save_setting(**values):
    st.session_state.update(values)
    app_settings.save_from_session(st.session_state)


def _annotate_dialog_body(doc_id: str, sel: dict):
    t = i18n.t
    with db.get_connection() as conn:
        row = conn.execute("SELECT plain_text FROM passages WHERE passage_id=? AND doc_id=?", (sel.get("pid"), doc_id)).fetchone()
        profiles = [dict(p) for p in db.list_profiles(conn)]
        ids = [p["profile_id"] for p in profiles]
        profile_id = st.session_state.get("active_profile_id") if st.session_state.get("active_profile_id") in ids else (ids[0] if ids else None)
        categories = db.get_categories(conn, profile_id) if profile_id else []
        entities = [dict(e) for e in db.get_entities(conn, profile_id)] if profile_id else []
    if row is None or profile_id is None:
        st.error(t("reader.annotate.missing"))
        return
    text = row["plain_text"] or ""
    try:
        start, end, surface = reader_view.validate_selection(text, sel)
    except ValueError:
        st.error(t("reader.annotate.mismatch"))
        return
    st.markdown(f"<div class='reader-snippet' lang='bn'>{components_snippet(text, start, end)}</div>", unsafe_allow_html=True)
    st.caption(t("reader.annotate.where", pid=sel["pid"], start=start, end=end))
    tab_ann, tab_ana, tab_fix, tab_note = st.tabs([t("reader.annotate.title"), i18n.tr("Analyse"), i18n.tr("Correct the text"), i18n.tr("Comment")])
    with tab_ana:
        workbench_page.mark_selection(doc_id, sel["pid"], start, end)
    with tab_fix:
        corrections_view.correct_selection(doc_id, sel["pid"], text, start, end)
    with tab_note:
        corrections_view.comment_selection(sel["pid"], start, end)
    with tab_ann:
        _annotate_tab(doc_id, sel, text, start, end, profile_id, categories, entities)


def _annotate_tab(doc_id, sel, text, start, end, profile_id, categories, entities):
    t = i18n.t
    surface = text[start:end]
    from ui import review_queue
    options = review_queue._span_options(surface)          # whole selection, without suffix, single words
    labels = list(options)
    part = st.radio(t("reader.annotate.part"), labels, index=1 if len(labels) > 1 else 0, horizontal=True,
                    key="reader_ann_part", help=t("reader.annotate.part.help"))
    rel_start, rel_end = options[part]
    start, end, surface = start + rel_start, start + rel_end, part
    match_id, match_how = name_variants.match_entity(surface, entities)
    modes = ["existing", "new"]
    mode = st.radio(t("reader.annotate.link_to"), modes, index=0 if match_id else 1, horizontal=True,
                    format_func=lambda m: t(f"reader.annotate.{m}"), key="reader_ann_mode")
    target = new_name = new_cat = None
    if mode == "existing":
        ids = [e["entity_id"] for e in entities]
        by_id = {e["entity_id"]: e for e in entities}
        target = st.selectbox(t("reader.annotate.entity"), ids, index=ids.index(match_id) if match_id in ids else None,
                              placeholder=t("reader.annotate.choose"), key="reader_ann_target",
                              format_func=lambda x: f"{by_id[x]['canonical_name']} · {by_id[x]['category_name']}")
        if match_id and target == match_id:
            st.caption(t("reader.annotate.preselected", how=match_how))
    else:
        new_name = st.text_input(t("reader.annotate.name"), value=surface, key=f"reader_ann_name_{surface}")
        new_cat = components.category_picker(categories, None, key="reader_ann_cat", label=t("reader.annotate.category"))
    note = st.text_input(t("reader.annotate.note"), key="reader_ann_note")
    also = corrections_view.same_name_elsewhere(doc_id, surface)
    if st.button(t("reader.annotate.save"), type="primary", key="reader_ann_save"):
        try:
            with db.get_connection() as conn:
                if mode == "new":
                    target = entity_ops.create_entity(conn, profile_id, (new_name or "").strip(), components.resolve_category(conn, profile_id, new_cat))
                if not target:
                    raise ValueError(t("reader.annotate.choose"))
                db.save_mention(conn, entity_id=target, doc_id=doc_id, passage_id=sel["pid"], surface_form=surface,
                                char_start=start, char_end=end, note=(note or "").strip() or None)
                more = corrections_lib.link_occurrences(conn, doc_id, target, surface, also) if also else 0
            st.session_state["reader_flash"] = t("reader.annotate.saved", surface=surface) + (
                " " + i18n.tr("Also marked {count} other place(s).", count=more) if more else "")
            st.rerun()
        except (ValueError, db.OffsetValidationError, db.DuplicateMentionError) as exc:
            st.error(str(exc))


def components_snippet(text: str, start: int, end: int) -> str:
    from ui import bengali_text
    return bengali_text.snippet_html(text, start, end, width=120)


def _page_image_buttons(doc_id, page, pages, passages, spans, labels) -> None:
    """The page on screen as a PNG or JPEG (drawn here: the Reader's text sits in a component the browser cannot copy)."""
    if not figures.available():
        return
    with db.get_connection() as conn:
        title = (db.get_document(conn, doc_id) or {"title": doc_id})["title"]
    sub = i18n.tr("{doc} · page {page} of {pages}", doc=doc_id, page=i18n.num(page), pages=i18n.num(pages))
    c1, c2, _ = st.columns([1.3, 1.3, 4], vertical_alignment="center")
    make = lambda fmt: figures.page_image(passages, spans, labels, title=title, subtitle=sub, fmt=fmt)
    c1.download_button(i18n.tr("Page as PNG"), data=lambda: make("png"), file_name=f"anvaya_{doc_id}_page{page}.png", mime="image/png",
                       key=f"rd_png_{doc_id}_{page}", icon=":material/image:", on_click="ignore", width="stretch")
    c2.download_button(i18n.tr("Page as JPEG"), data=lambda: make("jpeg"), file_name=f"anvaya_{doc_id}_page{page}.jpg", mime="image/jpeg",
                       key=f"rd_jpg_{doc_id}_{page}", icon=":material/photo:", on_click="ignore", width="stretch")


def render() -> None:
    t = i18n.t
    components.page_header("reader")
    with db.get_connection() as conn:
        documents = db.list_documents(conn)
    if not documents:
        components.empty_state(t("reader.empty"))
        return
    labels = {f"{d['doc_id']} — {d['title']}": d["doc_id"] for d in documents}
    keys = list(labels)
    goto = st.session_state.pop("reader_goto", None)
    if goto and goto.get("doc") in labels.values():
        st.session_state["selected_doc"] = goto["doc"]
        st.session_state.pop("reader_document", None)            # let the document picker follow the jump
    previous = st.session_state.get("selected_doc")
    index = next((i for i, k in enumerate(keys) if labels[k] == previous), 0)
    focus = bool(st.session_state.get("reader_focus", False))

    top = st.columns([3, 1.2, 1.2, 1.2]) if not focus else st.columns([3, 1.2])
    with top[0]:
        choice = st.selectbox(t("reader.document"), keys, index=index, key="reader_document", label_visibility="collapsed")
    doc_id = labels[choice]
    st.session_state.selected_doc = doc_id

    with db.get_connection() as conn:
        total = db.count_passages(conn, doc_id)
        mentions = _mentions(conn, doc_id)
    if total == 0:
        components.empty_state(t("reader.no_passages"))
        return
    pages = max(1, math.ceil(total / PAGE_SIZE))
    theme_name = st.session_state.get("theme_mode")
    cat_names = sorted({m["category"] for m in mentions if m["category"]})

    with top[1]:
        page = st.number_input(t("reader.page", pages=i18n.num(pages)), min_value=1, max_value=pages, value=1, step=1,
                               key=f"reader_page_{doc_id}")
    if not focus:
        with top[2]:
            with st.popover(t("reader.view"), width="stretch"):
                show = st.toggle(t("reader.highlights"), value=st.session_state.get("reader_highlights", True), key="reader_highlights")
                chosen = st.multiselect(t("reader.categories"), cat_names, default=cat_names, key=f"reader_cats_{doc_id}",
                                        placeholder=t("reader.categories.all"), format_func=i18n.category)
                st.caption(t("reader.select_hint"))
        with top[3]:
            with st.popover(t("reader.settings"), width="stretch"):
                fs = st.slider(t("settings.font_size"), 0.8, 1.5, float(st.session_state.get("reading_font_size", 1.15)), 0.05, key="reader_fs")
                lh = st.slider(t("settings.line_spacing"), 1.2, 2.5, float(st.session_state.get("reading_line_height", 1.8)), 0.1, key="reader_lh")
                wd = st.slider(t("settings.width"), 500, 1200, int(st.session_state.get("reading_width", 800)), 50, key="reader_wd")
                if (fs, lh, wd) != (st.session_state.get("reading_font_size"), st.session_state.get("reading_line_height"), st.session_state.get("reading_width")):
                    _save_setting(reading_font_size=fs, reading_line_height=lh, reading_width=wd)
                    st.rerun()
    else:
        show = st.session_state.get("reader_highlights", True)
        chosen = st.session_state.get(f"reader_cats_{doc_id}", cat_names)
    focus_label = t("reader.focus.off") if focus else t("reader.focus.on")
    if st.button(focus_label, key="reader_focus_btn", type="tertiary", icon=":material/fullscreen_exit:" if focus else ":material/fullscreen:"):
        st.session_state["reader_focus"] = not focus
        st.rerun()
    if focus:
        st.markdown("<style>[data-testid='stSidebar'],[data-testid='stSidebarCollapsedControl'],header[data-testid='stHeader'],"
                    ".anv-page-head,.anv-footer{display:none !important}</style>", unsafe_allow_html=True)

    flash = st.session_state.pop("reader_flash", None)
    if flash:
        st.toast(flash)
    for problem in st.session_state.pop("reader_flash_problems", []):
        st.warning(problem)

    with db.get_connection() as conn:
        passages = [dict(p) for p in db.get_passages_paginated(conn, doc_id, PAGE_SIZE, (int(page) - 1) * PAGE_SIZE)]
    numbers = _paragraph_numbers(str(db.DB_PATH), doc_id, total)
    number_labels = {pid: i18n.num(n) for pid, n in numbers.items()}

    spans: dict[str, list[dict]] = {}
    if show:
        wanted = set(chosen) if chosen else set(cat_names)
        for m in mentions:
            if m["category"] and m["category"] not in wanted:
                continue
            place = spatial.is_place(m["category"])
            card = f"{m['canonical_name']}\n{i18n.category(m['category'])}\n{t('reader.card.mentions', count=i18n.num(m['total']))}"
            if place:
                card += "\n" + t("reader.card.map")
            spans.setdefault(m["passage_id"], []).append({
                "start": int(m["char_start"]), "end": int(m["char_end"]), "card": card, "eid": m["entity_id"], "place": place, "mid": m["mention_id"],
                "colour": tokens.category_colour(m["category"], theme_name)})

    _page_image_buttons(doc_id, int(page), pages, passages, spans, number_labels)
    events: dict = {}
    sel = reader_view.render(passages, spans, number_labels, theme_name=theme_name,
                             font_size=st.session_state.get("reading_font_size", 1.15),
                             line_height=st.session_state.get("reading_line_height", 1.8),
                             width=st.session_state.get("reading_width", 800),
                             label=t("reader.annotate.button"), key=f"reader_view_{doc_id}_{int(page)}",
                             focus=goto["pid"] if goto and goto.get("doc") == doc_id else None, events=events,
                             scroll_top=st.session_state.pop("reader_scroll_top", False))
    if st.session_state.get("reader_open_place"):
        events["place"] = st.session_state.pop("reader_open_place")
    if events.get("mention") and not events.get("place"):
        st.dialog(i18n.tr("Fix this annotation"), width="large")(corrections_view.fix_annotation)(doc_id, events["mention"])
    if events.get("place"):
        st.session_state["sp_selected"] = events["place"]
        st.session_state["sp_focus_entity"] = events["place"]
        st.session_state["sp_tabs"] = t("spatial.tab.map")
        nav.switch("spatial")
    if sel:
        st.dialog(t("reader.annotate.title"), width="large")(_annotate_dialog_body)(doc_id, sel)
    first, last = passages[0], passages[-1]
    st.caption(t("reader.footer", first=number_labels.get(first["passage_id"], "–"), last=number_labels.get(last["passage_id"], "–"),
                 total=i18n.num(len(numbers))))
    _bottom_pager(doc_id, int(page), pages)


def _go_to(doc_id: str, value: int) -> None:
    """Page change from the bottom controls: move the top page box too, and return to the top of the text."""
    st.session_state[f"reader_page_{doc_id}"] = value
    st.session_state["reader_scroll_top"] = True


def _bottom_pager(doc_id: str, page: int, pages: int) -> None:
    """Previous / page / Next under the text, the same page as the box at the top."""
    if pages <= 1:
        return
    t = i18n.t
    key = f"reader_page_bottom_{doc_id}"
    st.session_state[key] = page                       # follows the top box (this widget is drawn after it)
    a, b, c = st.columns([1.2, 1.4, 1.2], vertical_alignment="bottom")
    a.button(t("reader.prev"), key=f"reader_prev_{doc_id}", icon=":material/chevron_left:", width="stretch", disabled=page <= 1,
             on_click=_go_to, args=(doc_id, page - 1))
    b.number_input(t("reader.page", pages=i18n.num(pages)), min_value=1, max_value=pages, step=1, key=key,
                   on_change=lambda: _go_to(doc_id, int(st.session_state[key])))
    c.button(t("reader.next"), key=f"reader_next_{doc_id}", icon=":material/chevron_right:", icon_position="right", width="stretch",
             disabled=page >= pages, on_click=_go_to, args=(doc_id, page + 1))
