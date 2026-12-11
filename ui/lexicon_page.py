"""Lexicon page: word lists for birds, fish, insects, plants, places ... used by recognition."""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

from database import db, lexicon
from modules import lexicon_text, lexicon_wikidata
from modules.bengali_nlp.categories import category_for
from utils import i18n

TEXT_CLASS_TO_CATEGORY = {"bird": "Bird", "fish": "Fish", "insect": "Insect", "snake": "Reptile / amphibian", "plant": "Plant", "animal": "Animal"}


def _category_choice(label, categories, wanted, parent_name, key, profile_id):
    """Selectbox of categories with the option to create `wanted` (under `parent_name`) if missing."""
    names = [c["name"] for c in categories]
    create = f"➕ Create category '{wanted}'" + (f" (under {parent_name})" if parent_name else "")
    options = names + ([create] if wanted not in names else [])
    default = wanted if wanted in names else create
    pick = st.selectbox(label, options, index=options.index(default), key=key)
    if pick == create:
        return ("create", wanted, parent_name)
    return ("existing", dict((c["name"], c["category_id"]) for c in categories)[pick], None)


def _resolve_category(conn, profile_id, choice) -> int:
    kind, value, parent_name = choice
    if kind == "existing":
        return value
    parent = conn.execute("SELECT category_id FROM entity_categories WHERE profile_id = ? AND name = ?", (profile_id, parent_name)).fetchone() if parent_name else None
    existing = conn.execute("SELECT category_id FROM entity_categories WHERE profile_id = ? AND name = ?", (profile_id, value)).fetchone()
    if existing:
        return existing[0]
    return db.save_category(conn, profile_id=profile_id, name=value, description=f"Created from the Lexicon page", parent_id=parent[0] if parent else None)


def render(profile_id: int, documents) -> None:
    with db.get_connection() as conn:
        categories = [dict(c) for c in db.get_categories(conn, profile_id)]
        summary = lexicon.counts(conn, profile_id)
    st.caption(i18n.tr('Word lists of kinds of things — birds, fish, insects, plants, places … — that grammar alone cannot reveal. Recognition suggests every enabled word, in any inflected form, for you to review in Candidate Review. Each word keeps its source (Wikidata item, your texts, an imported file).'))
    if summary:
        st.dataframe(pd.DataFrame(summary), hide_index=True, width="stretch")
    tab_lists, tab_wd, tab_text, tab_import = st.tabs([i18n.tr('📚 Word lists'), i18n.tr('🌐 Wikidata seed'), i18n.tr('📖 From my texts'), i18n.tr('📥 Import / add')])
    with tab_wd:
        _render_wikidata(profile_id, categories)
    with tab_text:
        _render_text(profile_id, categories, documents)
    with tab_import:
        _render_import(profile_id, categories)
    with tab_lists:
        _render_lists(profile_id, categories)


# ------------------------------------------------------------------ word lists
def _render_lists(profile_id, categories):
    cat_names = {c["category_id"]: c["name"] for c in categories}
    c1, c2, c3, c4 = st.columns([1.6, 1.2, 1, 1])
    search = c1.text_input(i18n.tr('Search word, variant or scientific name'), key="lex_search")
    cat = c2.selectbox(i18n.tr('Category'), ["All"] + list(cat_names.values()), key="lex_cat")
    src = c3.selectbox(i18n.tr('Source'), ["All"] + list(lexicon.SOURCES), key="lex_src")
    state = c4.selectbox(i18n.tr('Status'), ["All", "Enabled", "Disabled"], key="lex_state", format_func=i18n.tr)
    cat_id = next((k for k, v in cat_names.items() if v == cat), None)
    with db.get_connection() as conn:
        rows = lexicon.list_entries(conn, profile_id, cat_id, search, None if src == "All" else src,
                                    None if state == "All" else state == "Enabled", limit=2000)
        csv_text = lexicon.export_csv(conn, profile_id)
    st.caption(i18n.tr("{count} words shown (the first 2000).", count=len(rows)) if len(rows) == 2000
               else i18n.tr("{count} words shown.", count=len(rows)))
    st.download_button(i18n.tr('Download the whole lexicon (CSV)'), csv_text.encode("utf-8-sig"), "textencode_lexicon.csv", "text/csv", key="lex_csv")
    if not rows:
        st.info(i18n.tr('No words yet. Use 🌐 Wikidata seed, 📖 From my texts or 📥 Import / add.'))
        return
    frame = pd.DataFrame([{"select": False, "id": r["entry_id"], "word": r["term"], "variants": r["variants"] or "", "category": r["category_name"],
                           "scientific name": r["scientific_name"] or "", "wikidata": r["wikidata_id"] or "", "source": r["source"],
                           "enabled": bool(r["enabled"])} for r in rows])
    edited = st.data_editor(frame, hide_index=True, width="stretch", height=380, key="lex_table",
                            disabled=[c for c in frame.columns if c != "select"],
                            column_config={"select": st.column_config.CheckboxColumn("✓", width="small")})
    chosen = edited.loc[edited["select"], "id"].tolist()
    st.markdown(i18n.tr('**Selected: {n_chosen}**', n_chosen=len(chosen)))
    if chosen:
        b1, b2, b3 = st.columns(3)
        if b1.button(i18n.tr('Disable (keep, but do not suggest)'), key="lex_off"):
            with db.get_connection() as conn:
                lexicon.set_enabled(conn, chosen, False)
            st.rerun()
        if b2.button(i18n.tr('Enable'), key="lex_on"):
            with db.get_connection() as conn:
                lexicon.set_enabled(conn, chosen, True)
            st.rerun()
        sure = b3.checkbox(i18n.tr('Confirm delete'), key="lex_del_ok")
        if b3.button(i18n.tr('Delete'), disabled=not sure, key="lex_del"):
            with db.get_connection() as conn:
                lexicon.delete_entries(conn, chosen)
            st.rerun()
        if len(chosen) == 1:
            r = next(x for x in rows if x["entry_id"] == chosen[0])
            with st.form(f"lex_edit_{r['entry_id']}"):
                st.markdown(i18n.tr('**Edit word**'))
                term = st.text_input(i18n.tr('Word'), value=r["term"])
                variants = st.text_input(i18n.tr('Variants (comma-separated)'), value=r["variants"] or "")
                names = [c["name"] for c in categories]
                cat_pick = st.selectbox(i18n.tr('Category'), names, index=names.index(r["category_name"]) if r["category_name"] in names else 0)
                sci = st.text_input(i18n.tr('Scientific name'), value=r["scientific_name"] or "")
                if st.form_submit_button(i18n.tr('Save'), type="primary"):
                    try:
                        with db.get_connection() as conn:
                            lexicon.update_entry(conn, r["entry_id"], term=term, variants=variants,
                                                 category_id=dict((c["name"], c["category_id"]) for c in categories)[cat_pick], scientific_name=sci)
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))


# ------------------------------------------------------------------ wikidata
def _render_wikidata(profile_id, categories):
    st.markdown(i18n.tr('Download Bengali names from **Wikidata** once; afterwards everything stays on this computer. Only the query is sent — nothing from your texts. You see the result before anything is saved.'))
    preset_name = st.selectbox(i18n.tr('Group'), list(lexicon_wikidata.PRESETS), key="wd_preset")
    preset = lexicon_wikidata.PRESETS[preset_name]
    st.caption("Wikidata items: " + ", ".join(f"{name} ({qid})" for qid, name in preset["roots"])
               + ("; countries: " + ", ".join(f"{n} ({q})" for q, n in preset["countries"]) if preset.get("countries") else "")
               + ". The ids are checked against these names before downloading.")
    choice = _category_choice("Save into category", categories, preset["category"], preset.get("parent"), f"wd_cat_{preset_name}", profile_id)
    with db.get_connection() as conn:
        done = [d for d in lexicon.downloads(conn, profile_id) if d["preset"] == preset_name]
    if done:
        st.info(i18n.tr('Already downloaded on {v1} ({rows_saved} word(s) saved). Downloading again only adds new words.', v1=done[0]['retrieved_at'][:16], rows_saved=done[0]['rows_saved']))
    key = f"wd_result_{preset_name}"
    if st.button(i18n.tr('Download {preset_name} from Wikidata', preset_name=preset_name), type="primary", key=f"wd_go_{preset_name}"):
        with st.spinner(i18n.tr('Asking Wikidata … large groups can take up to two minutes.')):
            try:
                rows, query, roots = lexicon_wikidata.download(preset_name)
                st.session_state[key] = {"rows": rows, "query": query, "roots": roots}
            except lexicon_wikidata.WikidataError as exc:
                st.error(str(exc))
                st.session_state[key] = None
    result = st.session_state.get(key)
    if result:
        rows = result["rows"]
        notes = [f"{name}: {qid} ({note})" for qid, name, note in result["roots"]]
        st.success(f"Received {len(rows)} Bengali name(s). " + "; ".join(notes))
        if rows:
            st.dataframe(pd.DataFrame(rows).rename(columns={"term": "word", "scientific_name": "scientific name", "wikidata_id": "wikidata"}),
                         hide_index=True, width="stretch", height=300)
            if st.button(i18n.tr('Save {n_rows} word(s) to the lexicon', n_rows=len(rows)), type="primary", key=f"wd_save_{preset_name}"):
                with db.get_connection() as conn:
                    cat_id = _resolve_category(conn, profile_id, choice)
                    for r in rows:
                        r["group_label"] = preset_name
                    added, skipped = lexicon.add_entries(conn, profile_id, cat_id, rows, "wikidata",
                                                         f"Wikidata query, {db.utc_now()[:10]}; roots " + ", ".join(q for q, *_ in result["roots"]))
                    lexicon.record_download(conn, profile_id, preset_name, [q for q, *_ in result["roots"]], result["query"], len(rows), added)
                st.session_state[key] = None
                st.success(i18n.tr('Saved {added} word(s); {skipped} were already there.', added=added, skipped=skipped))
    with st.expander(i18n.tr('Run the query yourself (if the download is slow or blocked)')):
        roots = preset["roots"]
        st.code(lexicon_wikidata.query_for(preset, roots, preset.get("countries")), language="sparql")
        st.markdown(i18n.tr('Paste it at [query.wikidata.org](https://query.wikidata.org), press ▶, then **Download → CSV file**, and import that file in 📥 Import / add (choose the same category).'))


# ------------------------------------------------------------------ from texts
def _render_text(profile_id, categories, documents):
    st.markdown("Words that stand before (or are joined to) a kind-word — **পাখি, মাছ, গাছ, ফুল, লতা, পোকা, সাপ** … — in your texts. "
                "*Share* = how many of the word's uses are like that: species names score high (সোঁদালি গাছ), adjectives low (ঘন বন, ঘন মেঘ).")
    doc_opts = {"All active documents": None}
    doc_opts.update({f"{d['doc_id']} — {d['title'] or 'Untitled'}": d["doc_id"] for d in documents})
    where = st.selectbox(i18n.tr('Texts'), list(doc_opts), key="lt_docs")
    with db.get_connection() as conn:
        if doc_opts[where]:
            passages = [dict(p) for p in db.get_passages(conn, doc_opts[where])]
        else:
            passages = [dict(p) for p in conn.execute("SELECT p.plain_text FROM passages p JOIN documents d ON d.doc_id = p.doc_id WHERE d.deleted_at IS NULL")]
        known = {e["term"] for e in lexicon.list_entries(conn, profile_id)}
    rows = lexicon_text.propose(passages, known_terms=known)
    if not rows:
        st.info(i18n.tr('No new proposals.'))
        return
    frame = pd.DataFrame([{"add": r["share"] >= 0.4 or r["count"] >= 3, "word": r["term"], "kind": r["cls"], "count": r["count"],
                           "share": r["share"], "seen with": r["heads"], "example": (r["examples"] or [""])[0]} for r in rows])
    st.caption(i18n.tr('{n_rows} proposal(s). Strong ones are pre-ticked — untick anything that is not a species or kind (names, adjectives).', n_rows=len(rows)))
    edited = st.data_editor(frame, hide_index=True, width="stretch", height=380, key="lt_table",
                            disabled=[c for c in frame.columns if c not in ("add", "kind")],
                            column_config={"add": st.column_config.CheckboxColumn("add", width="small"),
                                           "kind": st.column_config.SelectboxColumn("kind", options=list(TEXT_CLASS_TO_CATEGORY))})
    picked = edited[edited["add"]]
    st.markdown(i18n.tr('**{n_picked} word(s) ticked.**', n_picked=len(picked)))
    if picked.empty:
        return
    st.caption(i18n.tr('Each kind goes to a category; missing categories (Bird, Fish, Insect …) are created under Animal.'))
    if st.button(i18n.tr('Add {n_picked} word(s) to the lexicon', n_picked=len(picked)), type="primary", key="lt_add"):
        with db.get_connection() as conn:
            total = 0
            for kind, group in picked.groupby("kind"):
                wanted = TEXT_CLASS_TO_CATEGORY[kind]
                names = {c["name"]: c["category_id"] for c in db.get_categories(conn, profile_id)}
                choice = ("existing", names[wanted], None) if wanted in names else ("create", wanted, None if wanted in ("Plant", "Animal") else "Animal")
                cat_id = _resolve_category(conn, profile_id, choice)
                added, _ = lexicon.add_entries(conn, profile_id, cat_id, [{"term": w, "group_label": f"from texts ({kind})"} for w in group["word"]],
                                               "text", f"Proposed from {where}; confirmed by researcher")
                total += added
        st.success(i18n.tr('Added {total} word(s).', total=total))
        st.rerun()


# ------------------------------------------------------------------ import / add
def _render_import(profile_id, categories):
    names = [c["name"] for c in categories]
    by_name = {c["name"]: c["category_id"] for c in categories}
    st.markdown(i18n.tr('**Import a file** — plain text (one word per line, variants after a comma) or CSV with a header (`term, variants, scientific_name, wikidata_id`; a Wikidata Query Service CSV works as is).'))
    up = st.file_uploader(i18n.tr('Word list'), type=["txt", "csv", "tsv"], key="lex_upload")
    cat = st.selectbox(i18n.tr('Category for these words'), names, key="lex_upload_cat")
    if up is not None:
        try:
            rows = lexicon.parse_import(up.getvalue(), up.name)
        except UnicodeDecodeError:
            st.error(i18n.tr('The file is not UTF-8 text.'))
            rows = []
        st.caption(i18n.tr('{n_rows} word(s) read. First rows:', n_rows=len(rows)))
        if rows:
            st.dataframe(pd.DataFrame(rows[:20]), hide_index=True, width="stretch")
            if st.button(i18n.tr('Import {n_rows} word(s) into {cat}', n_rows=len(rows), cat=cat), type="primary", key="lex_import_go"):
                with db.get_connection() as conn:
                    added, skipped = lexicon.add_entries(conn, profile_id, by_name[cat], rows, "import", f"File {up.name}")
                st.success(i18n.tr('Imported {added}; {skipped} already present or empty.', added=added, skipped=skipped))
    st.markdown(i18n.tr('**Built-in starter lists** — common Bengali words for professions, fruits, trees, flowers, crops, birds, fish, insects, mammals, reptiles, boats and vehicles, festivals, money and measures, kinship terms, months and seasons, natural events.'))
    from database import taxonomy_packs
    lists = taxonomy_packs.STARTER_LISTS
    chosen = st.multiselect(i18n.tr('Lists'), list(lists), key="lex_starter_pick", format_func=lambda k: f"{k} ({len(lists[k])} words)")
    if chosen:
        st.caption("Each list goes into the category of the same name (created if missing, inside its usual parent). "
                   "Ambiguous everyday words (মা, হাত, তাল, বেল …) can be disabled afterwards in 📚 Word lists.")
        if st.button(i18n.tr('Add {v1} word(s)', v1=sum(len(lists[k]) for k in chosen)), type="primary", key="lex_starter_go"):
            parents = {n: p for n, p, _ in taxonomy_packs.ENTITY_CATEGORIES}
            total = 0
            with db.get_connection() as conn:
                for k in chosen:
                    parent = parents.get(k)
                    parent_id = taxonomy_packs.create_category(conn, profile_id, parent) if parent else None
                    cat_id = taxonomy_packs.create_category(conn, profile_id, k, parent_id)
                    added, _ = lexicon.add_entries(conn, profile_id, cat_id, [{"term": w, "group_label": k} for w in lists[k]],
                                                   "manual", "TextEncode built-in starter list")
                    total += added
            st.success(i18n.tr('Added {total} word(s).', total=total))
            st.rerun()
    st.markdown(i18n.tr('**Add words by hand**'))
    with st.form("lex_manual"):
        words = st.text_area("Words (one per line; variants after a comma: রুই, রোহিত)")
        mcat = st.selectbox(i18n.tr('Category'), names)
        if st.form_submit_button(i18n.tr('Add'), type="primary"):
            rows = lexicon.parse_import(words.encode("utf-8"), "manual.txt")
            with db.get_connection() as conn:
                added, skipped = lexicon.add_entries(conn, profile_id, by_name[mcat], rows, "manual", "Typed on the Lexicon page")
            st.success(i18n.tr('Added {added}; {skipped} already present.', added=added, skipped=skipped))
