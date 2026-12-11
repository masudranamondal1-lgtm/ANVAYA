"""TextEncode v0.6 — Research-centred Digital Humanities workstation."""
from __future__ import annotations
import functools
import html
import json
import math
import sys
import zlib
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd
import streamlit as st
import pydeck as pdk

from database import db
from modules import parser, exporter, ai_recognizer, text_analysis
from modules.bengali_nlp import span_editor
from ui import theme, components, decorations, settings_page, help_page, entity_catalogue, relationship_manager, review_queue, lexicon_page, place_data_tab
from database import entity_ops, repair as data_repair, lexicon as lexicon_store
from utils import app_settings, i18n, version as app_version
from ui import bengali_text, tokens
from modules.bengali_nlp import variants as name_variants

_FAVICON = Path(__file__).resolve().parent / "static" / "brand" / "anvaya-favicon.png"
st.set_page_config(page_title="ANVAYA | অন্বয়", page_icon=str(_FAVICON) if _FAVICON.exists() else "📖", layout="wide", initial_sidebar_state="expanded")

app_settings.apply_to_session(st.session_state)
i18n.new_run()

@st.cache_resource
def initialise_database() -> str:
    db.init_db()
    return str(db.DB_PATH)

DB_FILE = initialise_database()
_THEME_NEEDS_RERUN = False
try:
    _THEME_NEEDS_RERUN = theme.apply_theme(st.session_state.theme_mode)
    theme.render_brand(st.session_state.theme_mode)
except Exception as exc:
    st.warning(f"Theme could not be applied: {exc}")

def safe_rerun() -> None:
    st.rerun()

def document_label(document: Any) -> str:
    return f"{document['doc_id']} — {document['title'] or 'Untitled document'}"

def make_document_options(documents: list[Any]) -> dict[str, str]:
    return {document_label(d): d["doc_id"] for d in documents}

def rows_as_dicts(rows: list[Any]) -> list[dict]:
    return [dict(row) for row in rows]

def highlight_mentions(text: str, mentions: list[dict]) -> str:
    """Escape a passage and highlight its mentions without splitting Bengali letter clusters."""
    spans = []
    for mention in mentions or []:
        try:
            spans.append((int(mention["char_start"]), int(mention["char_end"]), str(mention.get("entity_id", ""))))
        except (KeyError, TypeError, ValueError):
            continue
    return bengali_text.highlight_html(text, spans)

def find_all_occurrences(text: str, needle: str) -> list[tuple[int, int]]:
    if not needle:
        return []
    matches, cursor = [], 0
    while True:
        start = text.find(needle, cursor)
        if start < 0:
            break
        end = start + len(needle)
        matches.append((start, end))
        cursor = end
    return matches

@st.cache_data(show_spinner=False)
def cached_stats(text: str) -> dict:
    return text_analysis.get_basic_stats(text)

@functools.lru_cache(maxsize=200000)
def _is_function_token(token: str) -> bool:
    from modules.bengali_nlp.morphology.compound_analyzer import is_function_word
    from modules.bengali_nlp.morphology.verb_analyzer import is_verb
    return is_function_word(token) or is_verb(token) or len(token) < 2 or bool(text_analysis.filter_stopwords([token]) == [])

@st.cache_data(show_spinner=False)
def cached_frequency(text: str, limit: int, hide_function_words: bool = False) -> list:
    if not hide_function_words:
        return text_analysis.get_word_frequency(text, limit)
    from collections import Counter
    counts = Counter(t for t in text_analysis.tokenize(text) if not _is_function_token(t))
    return counts.most_common(limit)

@st.cache_data(show_spinner=False)
def cached_ngrams(text: str, n: int, limit: int, hide_function_words: bool = False) -> list:
    if not hide_function_words:
        return text_analysis.get_ngrams(text, n, limit)
    from collections import Counter
    tokens = text_analysis.tokenize(text)
    grams = Counter(" ".join(tokens[i:i + n]) for i in range(len(tokens) - n + 1)
                    if not _is_function_token(tokens[i]) and not _is_function_token(tokens[i + n - 1]))
    return grams.most_common(limit)

def render_empty(message: str) -> None:
    components.empty_state(message)

def get_active_profile(conn) -> dict | None:
    profiles = db.list_profiles(conn)
    if not profiles:
        return None
    if "active_profile_id" in st.session_state:
        for p in profiles:
            if p["profile_id"] == st.session_state["active_profile_id"]:
                return dict(p)
    st.session_state["active_profile_id"] = profiles[0]["profile_id"]
    return dict(profiles[0])

def render_profile_selector(conn) -> dict | None:
    profiles = db.list_profiles(conn)
    if not profiles:
        st.error("No taxonomy profile exists. Create one in Taxonomy Manager.")
        return None
    names = {p["name"]: p["profile_id"] for p in profiles}
    current = get_active_profile(conn)
    sel = st.selectbox("Active taxonomy profile", list(names), index=list(names).index(current["name"]) if current else 0, key="global_profile_selector")
    if names[sel] != st.session_state.get("active_profile_id"):
        st.session_state["active_profile_id"] = names[sel]
        st.rerun()
    return get_active_profile(conn)

def _project_document_scope(key_prefix: str):
    with db.get_connection() as conn:
        projects = db.get_projects(conn)
        all_documents = db.list_documents(conn)
    if not all_documents:
        return [], None
    scope_labels = ["All active documents", "One project", "One corpus", "One document"]
    scope = st.selectbox("Analysis scope", scope_labels, key=f"{key_prefix}_scope")
    if scope == "All active documents":
        return all_documents, None
    if scope == "One project":
        if not projects:
            return [], None
        project_options = {f"{p['name']} (Project {p['project_id']})": p["project_id"] for p in projects}
        selected = st.selectbox("Project", list(project_options), key=f"{key_prefix}_project")
        project_id = project_options[selected]
        with db.get_connection() as conn:
            corpora = db.get_corpora(conn, project_id)
        corpus_ids = [c["corpus_id"] for c in corpora]
        return [d for d in all_documents if d["corpus_id"] in corpus_ids], project_id
    if scope == "One corpus":
        corpus_options = {}
        with db.get_connection() as conn:
            for project in projects:
                for corpus in db.get_corpora(conn, project["project_id"]):
                    corpus_options[f"{project['name']} / {corpus['name']} (#{corpus['corpus_id']})"] = corpus["corpus_id"]
        if not corpus_options:
            return [], None
        selected = st.selectbox("Corpus", list(corpus_options), key=f"{key_prefix}_corpus")
        corpus_id = corpus_options[selected]
        return [d for d in all_documents if d["corpus_id"] == corpus_id], corpus_id
    options = make_document_options(all_documents)
    selected = st.selectbox("Document", list(options), key=f"{key_prefix}_document")
    doc_id = options[selected]
    return [d for d in all_documents if d["doc_id"] == doc_id], doc_id

def scoped_entity_rows(conn, profile_id: int, doc_id=None):
    if doc_id:
        return conn.execute("SELECT e.entity_id, e.canonical_name, e.alt_names, e.description, c.name AS category_name, COUNT(m.mention_id) AS mention_count FROM entities e JOIN entity_categories c ON c.category_id = e.category_id LEFT JOIN mentions m ON m.entity_id = e.entity_id AND m.doc_id = ? AND m.deleted_at IS NULL WHERE e.profile_id = ? AND e.deleted_at IS NULL GROUP BY e.entity_id ORDER BY mention_count DESC, e.canonical_name COLLATE NOCASE", (doc_id, profile_id)).fetchall()
    return db.get_all_entities_with_stats(conn, profile_id)

def _centroid_from_coords(coords):
    pts = [c for c in coords if isinstance(c, (list, tuple)) and len(c) >= 2]
    if not pts:
        return None, None
    lon = sum(p[0] for p in pts) / len(pts)
    lat = sum(p[1] for p in pts) / len(pts)
    return lat, lon

# =====================================================================
# PAGES
# =====================================================================
def page_dashboard() -> None:
    components.page_header("dashboard")
    decorations.network_ornament()
    with db.get_connection() as conn:
        stats = db.database_stats(conn)
        documents = db.list_documents(conn)
        projects = db.get_projects(conn)
    metrics = [{"label": key.replace("_", " ").title(), "value": value} for key, value in stats.items() if key != "categories"]
    components.metric_row(metrics)
    st.divider()
    left, right = st.columns(2)
    left.metric("Research Projects", len(projects))
    right.metric("Active Documents", len(documents))
    with db.get_connection() as conn:
        health = data_repair.plan(conn)
    if data_repair.is_clean(health):
        st.success("Data health: no wrong links, renamed entities or bulk-rejected names found.")
    else:
        with st.container(border=True):
            st.warning("Data health: review mistakes found")
            for line in data_repair.describe(health):
                st.markdown(f"- {line}")
            st.caption("Nothing is deleted: returned mentions and restored suggestions go back to the AI Candidate Review queue. "
                       "A database backup is made first.")
            ok = st.checkbox("Yes, repair these", key="health_repair_ok")
            if st.button("Repair", type="primary", disabled=not ok, key="health_repair"):
                try:
                    backup = db.create_safe_backup()
                    with db.get_connection() as conn:
                        done = data_repair.apply(conn, data_repair.plan(conn))
                    st.session_state["textencode_latest_backup"] = backup
                    st.success(f"Repaired: {done['renamed']} name(s) restored, {done['returned']} mention(s) returned to review, "
                               f"{done['restored']} suggestion(s) pending again.")
                except Exception as exc:
                    st.error(f"Repair was not completed: {exc}")
    st.subheader("Document Library")
    if documents:
        frame = pd.DataFrame(rows_as_dicts(documents))
        columns = [c for c in ["doc_id", "title", "language", "author", "passage_count"] if c in frame.columns]
        st.dataframe(frame[columns], hide_index=True, width="stretch")
    else:
        render_empty("No documents have been imported. Start in Documents.")
    st.caption(f"Database: {DB_FILE}")
    st.divider()
    st.subheader("Data Management")
    st.caption("Create a consistent backup of the research database.")
    if st.button("Create Safe Database Backup", type="primary", key="create_safe_database_backup"):
        try:
            with st.spinner("Creating and verifying database backup..."):
                backup_file = db.create_safe_backup()
                st.session_state["textencode_latest_backup"] = backup_file
                st.success("Database backup created and integrity-checked.")
        except Exception as exc:
            st.error(f"Backup failed: {exc}")
    latest_backup = st.session_state.get("textencode_latest_backup")
    if latest_backup and Path(latest_backup).is_file():
        backup_path = Path(latest_backup)
        st.caption(f"Backup file: {backup_path.name}")
        st.download_button("Download Database Backup", data=backup_path.read_bytes(), file_name=backup_path.name, mime="application/x-sqlite3", key="download_latest_database_backup")

def page_projects() -> None:
    components.page_header("projects")
    with db.get_connection() as conn:
        projects = db.list_projects(conn)
    view_tab, create_tab = st.tabs(["Projects", "Create Project"])
    with create_tab:
        with st.form("create_project_form"):
            name = st.text_input("Project name *")
            desc = st.text_area("Description")
            if st.form_submit_button("Create Project", type="primary"):
                if not name.strip():
                    st.error("Name required.")
                else:
                    with db.get_connection() as conn:
                        pid = db.create_project(conn, name.strip(), desc.strip())
                        db.create_corpus(conn, pid, "Default Corpus", "Initial corpus.")
                    safe_rerun()
    with view_tab:
        if not projects:
            render_empty("No research projects yet.")
            return
        for project in projects:
            pid = project["project_id"]
            with st.expander(f"📁 {project['name']}", expanded=False):
                with st.form(f"edit_project_{pid}"):
                    c1, c2 = st.columns([2, 2])
                    new_name = c1.text_input("Project name", value=project["name"] or "")
                    new_desc = c2.text_area("Description", value=project["description"] or "")
                    b1, b2, b3, b4 = st.columns(4)
                    save = b1.form_submit_button("Save")
                    dup = b2.form_submit_button("Duplicate")
                    trash = b3.form_submit_button("Move to Trash")
                    perm = b4.form_submit_button("Permanent delete")
                if save:
                    with db.get_connection() as conn:
                        db.update_project(conn, pid, new_name, new_desc)
                    safe_rerun()
                if dup:
                    with db.get_connection() as conn:
                        db.duplicate_project(conn, pid, f"{project['name']} (copy)")
                    safe_rerun()
                if trash:
                    with db.get_connection() as conn:
                        db.soft_delete_project(conn, pid)
                    safe_rerun()
                if perm:
                    if not st.session_state.get(f"confirm_perm_proj_{pid}"):
                        st.session_state[f"confirm_perm_proj_{pid}"] = st.checkbox("I understand: this deletes all corpora and documents in this project", key=f"chk_perm_proj_{pid}")
                        st.stop()
                    try:
                        st.session_state["textencode_latest_backup"] = db.create_safe_backup()  # back up first
                        with db.get_connection() as conn:
                            db.hard_delete_project(conn, pid)
                    except Exception as exc:
                        st.error(f"Project was NOT deleted: {exc}")
                        st.stop()
                    safe_rerun()
                with db.get_connection() as conn:
                    corpora = db.get_corpora(conn, pid)
                    docs = db.list_documents(conn)
                    move_map = {}
                    for p in projects:
                        for c in db.get_corpora(conn, p["project_id"]):
                            move_map[f"{p['name']} / {c['name']} (#{c['corpus_id']})"] = c["corpus_id"]
                    move_labels = list(move_map)
                st.markdown("**Corpora & documents**")
                for corpus in corpora:
                    cid = corpus["corpus_id"]
                    with st.container(border=True):
                        with st.form(f"edit_corpus_{cid}"):
                            cc1, cc2 = st.columns([2, 2])
                            c_name = cc1.text_input("Corpus name", value=corpus["name"] or "")
                            c_desc = cc2.text_input("Description", value=corpus["description"] or "")
                            cb1, cb2 = st.columns(2)
                            csave = cb1.form_submit_button("Save corpus")
                            ctrash = cb2.form_submit_button("Trash corpus")
                        if csave:
                            with db.get_connection() as conn:
                                db.update_corpus(conn, cid, c_name, c_desc)
                            safe_rerun()
                        if ctrash:
                            with db.get_connection() as conn:
                                db.soft_delete_corpus(conn, cid)
                            safe_rerun()
                        corpus_docs = [d for d in docs if d["corpus_id"] == cid]
                        if corpus_docs:
                            for d in corpus_docs:
                                mv = st.selectbox(f"Move {d['doc_id']} to:", move_labels, key=f"mv_{d['doc_id']}")
                                if st.button("Move here", key=f"mvbtn_{d['doc_id']}"):
                                    with db.get_connection() as conn:
                                        db.move_document_to_corpus(conn, d["doc_id"], move_map[mv])
                                    safe_rerun()
                        else:
                            st.caption("No active documents in this corpus.")

def page_documents() -> None:
    components.page_header("documents")
    with db.get_connection() as conn:
        projects = db.get_projects(conn)
    if not projects:
        render_empty("Create a research project before importing documents.")
        return
    project_options = {f"{p['name']} (Project {p['project_id']})": p["project_id"] for p in projects}
    selected_project = st.selectbox("Active Project", list(project_options.keys()), key="documents_project")
    project_id = project_options[selected_project]
    with db.get_connection() as conn:
        corpora = db.get_corpora(conn, project_id)
    if not corpora:
        st.warning("This project has no corpus. Create one before importing.")
        return
    corpus_options = {f"{c['name']} (Corpus {c['corpus_id']})": c["corpus_id"] for c in corpora}
    selected_corpus = st.selectbox("Active Corpus", list(corpus_options.keys()), key="documents_corpus")
    corpus_id = corpus_options[selected_corpus]
    import_tab, manage_tab = st.tabs(["Import Documents", "Manage Documents"])
    with import_tab:
        uploaded_files = st.file_uploader("Upload Markdown or plain-text files", type=["md", "markdown", "txt"], accept_multiple_files=True, key="document_upload")
        if not uploaded_files:
            st.info("Select one or more files to import.")
        else:
            batch_language = st.text_input("Default language for this batch", placeholder="e.g. Bengali", key="document_batch_language")
            parsed_items = []
            for uploaded in uploaded_files:
                try:
                    source_text = uploaded.getvalue().decode("utf-8-sig")
                    passages = parser.parse_markdown(source_text)
                    parsed_items.append({"file": uploaded, "source_text": source_text, "passages": passages, "error": None})
                except Exception as exc:
                    parsed_items.append({"file": uploaded, "source_text": None, "passages": None, "error": str(exc)})
            metadata = {}
            for index, item in enumerate(parsed_items):
                with st.expander(item["file"].name, expanded=True):
                    if item["error"]:
                        st.error(item["error"])
                        continue
                    guessed_title = parser.guess_title(item["passages"]) or Path(item["file"].name).stem
                    title = st.text_input("Document title", value=guessed_title, key=f"import_title_{index}")
                    language = st.text_input("Document language", value=batch_language, key=f"import_language_{index}")
                    metadata[index] = {"title": title.strip() or guessed_title, "language": language.strip() or None}
                    st.caption(f"{len(item['passages'])} passages detected.")
            if st.button("Save Documents", type="primary", key="save_document_batch"):
                saved = 0
                for index, item in enumerate(parsed_items):
                    if item["error"] or index not in metadata:
                        continue
                    try:
                        with db.get_connection() as conn:
                            doc_id = db.save_document(conn, title=metadata[index]["title"], original_filename=item["file"].name, source_text=item["source_text"], passages=item["passages"], language=metadata[index]["language"], corpus_id=corpus_id)
                        saved += 1
                        st.success(f"{item['file'].name} imported as {doc_id}.")
                    except Exception as exc:
                        st.error(f"Could not import {item['file'].name}: {exc}")
                if saved:
                    safe_rerun()
    with manage_tab:
        with db.get_connection() as conn:
            documents = db.list_documents(conn, corpus_id)
        if not documents:
            render_empty("This corpus has no active documents.")
        else:
            for document in documents:
                doc_id = document["doc_id"]
                with st.expander(f"📄 {doc_id} — {document['title']}"):
                    st.caption(f"Original file: {document['original_filename']} | Passages: {document['passage_count']}")
                    with st.form(f"edit_document_form_{doc_id}"):
                        title = st.text_input("Title", value=document["title"] or "")
                        author = st.text_input("Author", value=document["author"] or "")
                        language = st.text_input("Language", value=document["language"] or "")
                        publication = st.text_input("Publication information", value=document["publication_info"] or "")
                        save_col, trash_col = st.columns(2)
                        save_clicked = save_col.form_submit_button("Save Changes", type="primary")
                        trash_clicked = trash_col.form_submit_button("Move to Trash")
                    if save_clicked:
                        if not title.strip():
                            st.error("Document title cannot be empty.")
                        else:
                            with db.get_connection() as conn:
                                db.update_document_metadata(conn, doc_id, title.strip(), author.strip(), language.strip(), publication.strip())
                            safe_rerun()
                    if trash_clicked:
                        with db.get_connection() as conn:
                            db.soft_delete_document(conn, doc_id)
                        safe_rerun()

def page_reader() -> None:
    components.page_header("reader")
    with db.get_connection() as conn:
        documents = db.list_documents(conn)
    if not documents:
        render_empty("Import a document before opening the reader.")
        return
    options = make_document_options(documents)
    labels = list(options.keys())
    default_index = 0
    previous_doc = st.session_state.get("selected_doc")
    if previous_doc:
        for index, label in enumerate(labels):
            if options[label] == previous_doc:
                default_index = index
                break
    selected_label = st.selectbox("Document", labels, index=default_index, key="reader_document")
    doc_id = options[selected_label]
    st.session_state.selected_doc = doc_id
    with db.get_connection() as conn:
        total_passages = db.count_passages(conn, doc_id)
        mentions = rows_as_dicts(db.get_mentions_for_document(conn, doc_id))
    mentions_by_passage = {}
    for mention in mentions:
        mentions_by_passage.setdefault(mention["passage_id"], []).append(mention)
    if total_passages == 0:
        render_empty("This document contains no parsed passages.")
        return
    reader_col, controls_col = st.columns([4, 1])
    with controls_col:
        st.markdown("### Reader Settings")
        page_count = max(1, math.ceil(total_passages / 25))
        page_number = st.number_input("Page", min_value=1, max_value=page_count, value=1, step=1, key=f"reader_page_{doc_id}")
        show_highlights = st.toggle("Show annotation highlights", value=True, key=f"reader_highlights_{doc_id}")
        st.caption(f"{total_passages} passages")
    with reader_col:
        start = (int(page_number) - 1) * 25
        with db.get_connection() as conn:
            passages = rows_as_dicts(db.get_passages_paginated(conn, doc_id, 25, start))
        for passage in passages:
            text = passage["plain_text"] or ""
            passage_mentions = mentions_by_passage.get(passage["passage_id"], [])
            rendered = highlight_mentions(text, passage_mentions) if show_highlights else html.escape(text)
            st.markdown(f"<div class='reader-container'>{rendered}</div>", unsafe_allow_html=True)
            st.caption(f"{passage['passage_id']} · {passage['passage_type']} · Sequence {passage['sequence']}")

def page_text_analysis() -> None:
    components.page_header("text_analysis")
    scoped_docs, scope_id = _project_document_scope("text_analysis")
    if not scoped_docs:
        st.info("The selected scope contains no active documents.")
        return
    texts = []
    with db.get_connection() as conn:
        for document in scoped_docs:
            row = db.get_document(conn, document["doc_id"])
            if row:
                texts.append(row["source_text"] or "")
    full_text = "\n\n".join(texts)
    if not full_text.strip():
        st.info("The selected scope contains no text.")
        return
    st.caption(f"Analysing {len(scoped_docs)} document(s).")
    stats_tab, freq_tab, ngram_tab, kwic_tab = st.tabs(["Overview", "Word Frequency", "N-Grams", "Concordance (KWIC)"])
    with stats_tab:
        stats = cached_stats(full_text)
        components.metric_row([{"label": str(k).replace("_", " ").title(), "value": v} for k, v in stats.items()])
    with freq_tab:
        limit = st.slider("Top terms", 10, 200, 50, 10, key="scoped_freq_limit")
        hide_fw = st.toggle("Hide function words and verb forms (না, করে, আর, বলল …)", value=True, key="scoped_freq_hide")
        values = cached_frequency(full_text, limit, hide_fw)
        if values:
            st.dataframe(pd.DataFrame(values, columns=["Term", "Frequency"]), hide_index=True, width="stretch")
        else:
            st.info("No frequency results.")
    with ngram_tab:
        n = st.radio("N-gram size", [2, 3, 4], horizontal=True, key="scoped_ngram_size")
        hide_ng = st.toggle("Skip n-grams that begin or end with a function word or verb", value=True, key="scoped_ngram_hide")
        values = cached_ngrams(full_text, n, 50, hide_ng)
        if values:
            st.dataframe(pd.DataFrame(values, columns=["N-gram", "Frequency"]), hide_index=True, width="stretch")
        else:
            st.info("No n-gram results.")
    with kwic_tab:
        query = st.text_input("Search term", key="scoped_kwic_query")
        if query.strip():
            values = text_analysis.get_kwic(full_text, query.strip())
            if values:
                frame = pd.DataFrame(values)
                cols = [c for c in ["left", "match", "right"] if c in frame.columns]
                st.dataframe(frame[cols], hide_index=True, width="stretch")
            else:
                st.info("No matching contexts found.")

def page_network_analysis() -> None:
    components.page_header("network")
    scoped_docs, _ = _project_document_scope("network")
    if not scoped_docs:
        st.info("No documents in this scope.")
        return
    doc_ids = [d["doc_id"] for d in scoped_docs]
    placeholders = ",".join("?" for _ in doc_ids)
    with db.get_connection() as conn:
        relations = conn.execute(f"SELECT r.relationship_id, r.source_entity_id, r.target_entity_id, s.canonical_name AS source_name, t.canonical_name AS target_name, rt.name AS type_name, r.description, r.doc_id FROM relationships r JOIN entities s ON s.entity_id = r.source_entity_id JOIN entities t ON t.entity_id = r.target_entity_id JOIN relationship_types rt ON rt.type_id = r.type_id WHERE r.deleted_at IS NULL AND (r.doc_id IN ({placeholders}) OR r.doc_id IS NULL) ORDER BY r.created_at", doc_ids).fetchall()
    if not relations:
        st.info("No relationships found in this scope.")
        return
    from streamlit_agraph import agraph, Node, Edge, Config
    colours = tokens.tokens(st.session_state.get("theme_mode"))
    label_font = {"color": colours["text"], "strokeWidth": 0, "face": "Noto Serif Bengali, Inter, sans-serif"}
    nodes, edges = {}, []
    for relation in relations:
        source_id, target_id = relation["source_entity_id"], relation["target_entity_id"]
        nodes.setdefault(source_id, Node(id=source_id, label=relation["source_name"], size=22, color=colours["accent"], font=label_font))
        nodes.setdefault(target_id, Node(id=target_id, label=relation["target_name"], size=22, color=colours["sepia"], font=label_font))
        edges.append(Edge(source=source_id, target=target_id, label=relation["type_name"], color=colours["muted"],
                          font={"color": colours["muted"], "strokeWidth": 0, "size": 12}))
    st.caption(f"{len(scoped_docs)} document(s) · {len(nodes)} entities · {len(edges)} relationship records · drag nodes to rearrange, scroll to zoom")
    agraph(nodes=list(nodes.values()), edges=edges, config=Config(width="100%", height=480, directed=True, physics=True, hierarchical=False, nodeHighlightBehavior=True, highlightColor=colours["ochre"], collapsible=False))
    with st.expander("Relationship data"):
        st.dataframe(pd.DataFrame(rows_as_dicts(relations)), hide_index=True, width="stretch")

def page_spatial_analysis() -> None:
    components.page_header("spatial")
    scoped_docs, _ = _project_document_scope("spatial")
    if not scoped_docs:
        st.info("No documents in this scope.")
        return
    doc_ids = [d["doc_id"] for d in scoped_docs]
    ph = ", ".join("?" for _ in doc_ids)
    with db.get_connection() as conn:
        profile = get_active_profile(conn)
        if not profile:
            st.warning("Select a taxonomy profile.")
            return
        entities = conn.execute(f"SELECT DISTINCT e.entity_id, e.canonical_name, e.latitude, e.longitude, e.geometry_type, e.geometry_json, c.name AS category_name FROM entities e JOIN entity_categories c ON c.category_id = e.category_id LEFT JOIN mentions m ON m.entity_id = e.entity_id AND m.deleted_at IS NULL WHERE e.profile_id = ? AND e.deleted_at IS NULL AND (e.doc_id IN ({ph}) OR m.doc_id IN ({ph})) ORDER BY e.canonical_name", [profile["profile_id"]] + doc_ids + doc_ids).fetchall()
    rows = [dict(e) for e in entities]
    point_rows = [r for r in rows if r["latitude"] is not None and r["longitude"] is not None]
    line_data, poly_data = [], []
    for r in rows:
        if not r["geometry_json"]:
            continue
        try:
            g = json.loads(r["geometry_json"])
        except (json.JSONDecodeError, TypeError):
            continue
        if g["type"] in ("LineString",):
            line_data.append({"path": g["coordinates"], "name": r["canonical_name"]})
        elif g["type"] in ("MultiLineString",):
            for seg in g["coordinates"]:
                line_data.append({"path": seg, "name": r["canonical_name"]})
        elif g["type"] == "Polygon":
            poly_data.append({"polygon": g["coordinates"], "name": r["canonical_name"]})
        elif g["type"] == "MultiPolygon":
            for poly in g["coordinates"]:
                poly_data.append({"polygon": poly, "name": r["canonical_name"]})
    layers = []
    if point_rows:
        layers.append(pdk.Layer("ScatterplotLayer", data=point_rows, get_position=["longitude", "latitude"], get_radius=120, get_color=[36, 76, 86], pickable=True))
    if line_data:
        layers.append(pdk.Layer("PathLayer", data=line_data, get_path="path", get_color=[167, 137, 91], width_min_pixels=3))
    if poly_data:
        layers.append(pdk.Layer("PolygonLayer", data=poly_data, get_polygon="polygon", filled=True, get_fill_color=[36, 76, 86, 120], getLineColor=[229, 226, 219]))
    if layers:
        st.pydeck_chart(pdk.Deck(layers=layers, initial_view_state=pdk.ViewState(latitude=22.98, longitude=87.7, zoom=7, pitch=40)))
    elif point_rows:
        st.map(pd.DataFrame([{"lat": r["latitude"], "lon": r["longitude"]} for r in point_rows]), latitude="lat", longitude="lon")
    else:
        st.info("No georeferenced entities in this scope.")
    st.divider()
    with st.expander("🗺️ Add or edit entity coordinates & provenance", expanded=True):
        if not rows:
            st.info("No entities in scope.")
            return
        opts = {f"{e['entity_id']} — {e['canonical_name']}": e for e in rows}
        sel = st.selectbox("Entity", list(opts), key="spatial_entity")
        entity = opts[sel]
        with db.get_connection() as conn:
            ext_ids = conn.execute("SELECT ea.provider_name, ei.external_identifier, ei.external_uri FROM entity_identifiers ei JOIN external_authorities ea ON ei.authority_id = ea.authority_id WHERE ei.entity_id = ? AND ei.match_status = 'accepted'", (entity["entity_id"],)).fetchall()
        if ext_ids:
            st.markdown("**Accepted External Identifiers:**")
            for ext in ext_ids:
                st.markdown(f"- **{ext['provider_name']}**: [{ext['external_identifier']}]({ext['external_uri']})")
            st.caption("💡 Tip: Click the link above to verify coordinates on the authority site before saving.")
        else:
            st.info("No accepted external identifiers for this entity.")
        with st.form("spatial_coordinate_form"):
            lat = st.number_input("Latitude", value=float(entity["latitude"] or 0.0), min_value=-90.0, max_value=90.0, format="%.6f")
            lon = st.number_input("Longitude", value=float(entity["longitude"] or 0.0), min_value=-180.0, max_value=180.0, format="%.6f")
            coord_source_options = ["researcher", "authority-adopted", "historical-estimate"]
            current_source = entity.get("coordinate_source") or "researcher"
            source_idx = coord_source_options.index(current_source) if current_source in coord_source_options else 0
            coord_source = st.selectbox("Coordinate Provenance", coord_source_options, index=source_idx)
            status_options = ["Certain", "Uncertain", "Approximate", "Historical"]
            current_status = entity.get("location_status") or "Uncertain"
            status_idx = status_options.index(current_status) if current_status in status_options else 1
            loc_status = st.selectbox("Location Status", status_options, index=status_idx)
            col1, col2 = st.columns(2)
            save = col1.form_submit_button("Save coordinates", type="primary")
            clear = col2.form_submit_button("Clear coordinates")
        if save:
            with db.get_connection() as conn:
                conn.execute("UPDATE entities SET latitude=?, longitude=?, coordinate_source=?, location_status=? WHERE entity_id=?", (lat, lon, coord_source, loc_status, entity["entity_id"]))
            st.success("Coordinates and provenance saved.")
            safe_rerun()
        if clear:
            with db.get_connection() as conn:
                conn.execute("UPDATE entities SET latitude=NULL, longitude=NULL, coordinate_source='researcher', location_status='Uncertain' WHERE entity_id=?", (entity["entity_id"],))
            st.success("Coordinates cleared.")
            safe_rerun()

def page_manual_annotation() -> None:
    components.page_header("manual_annotation")
    with db.get_connection() as conn:
        documents = db.list_documents(conn)
        profile = get_active_profile(conn)
    if not documents or not profile:
        render_empty("You need at least one document and one taxonomy profile.")
        return
    profile_id = profile["profile_id"]
    with db.get_connection() as conn:
        categories = db.get_categories(conn, profile_id)
        entities = [dict(e) for e in db.get_entities(conn, profile_id)]
    cat_options = {c["name"]: c["category_id"] for c in categories}
    annotate_tab, register_tab = st.tabs(["Annotate text", "Register an entity"])
    with register_tab:
        name = st.text_input("Canonical entity name *", key="manual_reg_name")
        reg_cat = components.category_picker(categories, None, key="manual_reg_cat")
        aliases = st.text_input("Aliases (comma-separated)", key="manual_reg_alias")
        description = st.text_area("Description", key="manual_reg_desc")
        create = st.button("Register entity", type="primary", key="manual_reg_btn")
        if create:
            try:
                with db.get_connection() as conn:
                    entity_ops.create_entity(conn, profile_id, name, components.resolve_category(conn, profile_id, reg_cat), aliases.strip() or None, description.strip() or None)
                st.success("Entity registered.")
                safe_rerun()
            except ValueError as exc:
                st.error(str(exc))
        st.caption("Relationships between entities are created on the Relationships page.")
    with annotate_tab:
        doc_options = make_document_options(documents)
        doc_id = doc_options[st.selectbox("Document", list(doc_options), key="manual_doc")]
        with db.get_connection() as conn:
            passages = db.get_passages(conn, doc_id)
        if not passages:
            st.info("This document has no passages.")
            return
        find = st.text_input("Find passages containing (optional)", key="manual_find")
        pool = [p for p in passages if not find.strip() or find.strip() in (p["plain_text"] or "")]
        if not pool:
            st.info("No passage contains that text.")
            return
        st.caption(f"{len(pool)} passage(s).")
        by_pid = {p["passage_id"]: p for p in pool}
        pid = st.selectbox("Passage", list(by_pid), key="manual_passage", format_func=lambda x: f"{x} · {(by_pid[x]['plain_text'] or '')[:90]}")
        passage_text = by_pid[pid]["plain_text"] or ""
        st.text_area("Source passage", passage_text, height=160, disabled=True, key=f"manual_src_{pid}")
        surface = st.text_input("Exact word or phrase (copy it from the passage)", value=find.strip(), key=f"manual_surface_{pid}")
        occurrences = find_all_occurrences(passage_text, surface.strip()) if surface.strip() else []
        if surface.strip() and not occurrences:
            st.error("That exact text does not occur in this passage.")
            return
        if not occurrences:
            return
        occurrence = st.radio("Occurrence", list(range(1, len(occurrences) + 1)), horizontal=True, key=f"manual_occ_{pid}_{surface}",
                              format_func=lambda i: f"#{i} (…{passage_text[max(0, occurrences[i - 1][0] - 25):occurrences[i - 1][0]]}[{surface}]{passage_text[occurrences[i - 1][1]:occurrences[i - 1][1] + 25]}…)")
        start, end = occurrences[occurrence - 1]
        match_id, match_how = name_variants.match_entity(surface, entities)
        mode = st.radio("Link to", ["Existing entity", "New entity"], index=0 if match_id else 1, horizontal=True, key=f"manual_mode_{pid}_{surface}_{bool(match_id)}")
        target, new_name, new_cat = None, "", None
        if mode == "Existing entity":
            ids = [e["entity_id"] for e in entities]
            by_id = {e["entity_id"]: e for e in entities}
            target = st.selectbox("Entity", ids, index=ids.index(match_id) if match_id in ids else None, placeholder="Choose the entity…",
                                  format_func=lambda x: f"{by_id[x]['canonical_name']} · {by_id[x]['category_name']} [{x}]", key=f"manual_target_{pid}_{surface}")
            if match_id and target == match_id:
                st.caption(f"Preselected: {match_how}.")
        else:
            new_name = st.text_input("Entity name", value=surface.strip(), key=f"manual_newname_{pid}_{surface}")
            new_cat = components.category_picker(categories, None, key=f"manual_newcat_{pid}")
        note = st.text_input("Research note (optional)", key=f"manual_note_{pid}")
        if st.button("Save mention", type="primary", key=f"manual_save_{pid}"):
            try:
                with db.get_connection() as conn:
                    if mode == "New entity":
                        target = entity_ops.create_entity(conn, profile_id, new_name, components.resolve_category(conn, profile_id, new_cat))
                    if not target:
                        raise ValueError("Choose the entity first.")
                    db.save_mention(conn, entity_id=target, doc_id=doc_id, passage_id=pid, surface_form=surface.strip(), char_start=start, char_end=end, note=note.strip() or None)
                st.success("Mention saved.")
            except (ValueError, db.OffsetValidationError) as exc:
                st.error(str(exc))

def page_entities() -> None:
    components.page_header("entities")
    with db.get_connection() as conn:
        profiles = db.list_profiles(conn)
        documents = db.list_documents(conn)
        profile = get_active_profile(conn)
    if not profiles or not profile:
        render_empty("Create a taxonomy profile before registering entities.")
        return
    profile_id = profile["profile_id"]
    with db.get_connection() as conn:
        categories = db.get_categories(conn, profile_id)
        entities = db.get_all_entities_with_stats(conn, profile_id)
    if not categories:
        render_empty("The selected taxonomy profile has no categories.")
        return
    category_options = {category["name"]: category["category_id"] for category in categories}
    view_tab, profile_tab, variants_tab, places_tab, add_tab, document_tab, external_tab = st.tabs(
        ["Catalogue & frequency", "Entity profile & edit", "Variants & merge", "🌍 Place data", "Add entity", "By Document", "External Identity"])
    with places_tab:
        place_data_tab.render(profile_id)
    with view_tab:
        entity_catalogue.render_catalogue(profile_id, categories, documents)
    with profile_tab:
        entity_catalogue.render_profile(profile_id, categories)
    with variants_tab:
        entity_catalogue.render_variants(profile_id)
    with add_tab:
        with st.form("add_seed_entity_form"):
            canonical_name = st.text_input("Canonical name *")
            category_name = st.selectbox("Category", list(category_options.keys()))
            aliases = st.text_input("Alternative names", help="Separate aliases with commas.")
            description = st.text_area("Description")
            submitted = st.form_submit_button("Register Entity", type="primary")
        if submitted:
            if not canonical_name.strip():
                st.error("Canonical name is required.")
            else:
                with db.get_connection() as conn:
                    match_id, match_how = name_variants.match_entity(canonical_name, [dict(e) for e in db.get_entities(conn, profile_id)])
                if match_id and not st.session_state.get(f"add_dup_ok_{canonical_name.strip()}"):
                    st.session_state[f"add_dup_ok_{canonical_name.strip()}"] = True
                    st.warning(f"An entity with this name already exists ({match_id}, {match_how}). Press Register again to create a separate one anyway, "
                               "or add this name as an alias of the existing entity in Entity profile & edit.")
                else:
                    try:
                        with db.get_connection() as conn:
                            entity_ops.create_entity(conn, profile_id, canonical_name, category_options[category_name], aliases.strip() or None, description.strip() or None)
                        st.success(f"Registered '{canonical_name.strip()}'.")
                    except Exception as exc:
                        st.error(f"Could not register entity: {exc}")
    with document_tab:
        if not documents:
            st.info("Import documents to inspect document-specific entities.")
        else:
            doc_options = make_document_options(documents)
            selected_doc = st.selectbox("Document", list(doc_options.keys()), key="entity_document_scope")
            doc_id = doc_options[selected_doc]
            with db.get_connection() as conn:
                document_entities = scoped_entity_rows(conn, profile_id, doc_id)
                mention_rows = conn.execute("SELECT m.mention_id, m.entity_id, e.canonical_name, m.surface_form, m.passage_id, m.char_start, m.char_end, m.status, m.note FROM mentions m JOIN entities e ON e.entity_id = m.entity_id WHERE m.doc_id = ? AND m.deleted_at IS NULL ORDER BY m.passage_id, m.char_start", (doc_id,)).fetchall()
            st.subheader("Entities mentioned in this document")
            present = [dict(row) for row in document_entities if row["mention_count"] > 0]
            if present:
                st.dataframe(pd.DataFrame(present), hide_index=True, width="stretch")
            else:
                st.info("No entity mentions have been annotated in this document.")
            st.subheader("Document mention register")
            if mention_rows:
                st.dataframe(pd.DataFrame(rows_as_dicts(mention_rows)), hide_index=True, width="stretch")
            else:
                st.info("No mentions are registered for this document.")
    with external_tab:
        st.subheader("External Authority Reconciliation")
        st.caption("Connect internal entities to external knowledge bases. Researcher authority is required for all matches.")
        if not entities:
            st.info("Register an entity first to begin reconciliation.")
            return
        entity_options = {f"{e['entity_id']} — {e['canonical_name']}": e["entity_id"] for e in entities}
        selected_entity_label = st.selectbox("Select Entity to Reconcile", list(entity_options.keys()), key="reconcile_entity_select")
        entity_id = entity_options[selected_entity_label]
        with db.get_connection() as conn:
            db.init_external_authorities(conn)
            identifiers = [dict(i) for i in db.get_external_identifiers(conn, entity_id)]
            candidates = [dict(c) for c in db.get_candidates_for_entity(conn, entity_id, "suggested")]
            authorities = [dict(a) for a in db.get_enabled_authorities(conn)]
        st.markdown("### 1. Accepted Identifiers")
        if identifiers:
            for ident in identifiers:
                with st.container(border=True):
                    st.markdown(f"**{ident['provider_name']}**: [{ident['external_identifier']}]({ident['external_uri']})")
                    st.caption(f"Label: {ident['external_label']} | Status: {ident['match_status']}")
                    if st.button("Detach", key=f"detach_{ident['identifier_id']}"):
                        with db.get_connection() as conn:
                            db.remove_entity_identifier(conn, ident["identifier_id"])
                        safe_rerun()
        else:
            st.info("No external identifiers linked yet.")
        st.divider()
        st.markdown("### 2. Search External Authorities")
        if not authorities:
            st.warning("No authorities enabled in the database.")
        else:
            auth_options = {a["provider_name"]: a["authority_id"] for a in authorities}
            selected_auth_name = st.selectbox("Provider", list(auth_options.keys()), key="reconcile_auth_select")
            auth_id = auth_options[selected_auth_name]
            query = st.text_input("Search Query (use the entity's real name)", key="reconcile_query")
            lang = st.radio("Language", ["en", "bn"], horizontal=True, key="reconcile_lang")
            if st.button("Search", type="primary", key="reconcile_search_btn"):
                if not query.strip():
                    st.error("Enter a search query.")
                elif selected_auth_name != "Wikidata":
                    st.info("Only the Wikidata adapter is currently wired up. Select Wikidata.")
                else:
                    with st.spinner(f"Searching {selected_auth_name}..."):
                        try:
                            from modules.authorities.wikidata import WikidataProvider
                            results = WikidataProvider().search(query.strip(), language=lang)
                            if results:
                                with db.get_connection() as conn:
                                    db.save_reconciliation_candidates(conn, entity_id, auth_id, results, query.strip())
                                st.success(f"Found {len(results)} result(s).")
                                safe_rerun()
                            else:
                                st.info("No results found. Try an English proper name (e.g., 'Tagore', 'Kolkata').")
                        except ConnectionError as e:
                            st.error(str(e))
                        except Exception as e:
                            st.error(f"Search failed: {e}")
        st.divider()
        st.markdown("### 3. Review Candidates")
        if candidates:
            for c in candidates:
                with st.container(border=True):
                    st.markdown(f"**{c['external_label']}** ({c['provider_name']})")
                    st.markdown(f"🔗 [{c['external_uri']}]({c['external_uri']})")
                    if c.get("external_description"):
                        st.caption(c["external_description"])
                    if c.get("alternative_names"):
                        st.caption(f"Aliases: {c['alternative_names']}")
                    col1, col2, col3 = st.columns(3)
                    if col1.button("✅ Accept", key=f"acc_{c['candidate_id']}"):
                        with db.get_connection() as conn:
                            db.add_entity_identifier(conn, entity_id, c["authority_id"], c["external_identifier"], c["external_uri"], c["external_label"])
                            db.update_reconciliation_candidate_status(conn, c["candidate_id"], "accepted")
                        safe_rerun()
                    if col2.button("❌ Reject", key=f"rej_{c['candidate_id']}"):
                        with db.get_connection() as conn:
                            db.update_reconciliation_candidate_status(conn, c["candidate_id"], "rejected")
                        safe_rerun()
                    if col3.button("⏸️ Defer", key=f"def_{c['candidate_id']}"):
                        with db.get_connection() as conn:
                            db.update_reconciliation_candidate_status(conn, c["candidate_id"], "deferred")
                        safe_rerun()
        else:
            st.info("No pending candidates. Run a search above.")

def _render_taxonomy_packs(profile_id) -> None:
    from database import taxonomy_packs
    st.caption("Ready-made categories (with sub-categories: Fruit under Plant, Bird under Animal …) and relationship types "
               "(kinship, social, work & power, space, ecology, belief, interpretation). Tick what you want; nothing is added otherwise. "
               "Existing names are never duplicated.")
    with db.get_connection() as conn:
        cats, types = taxonomy_packs.preview(conn, profile_id)
    cframe = pd.DataFrame([{"add": not c["exists"], "category": c["name"], "inside": c["parent"] or "— top level —",
                            "description": c["description"], "status": "already exists" if c["exists"] else ""} for c in cats])
    st.markdown("**Entity categories**")
    cedit = st.data_editor(cframe, hide_index=True, width="stretch", height=320, key="pack_cats",
                           disabled=["category", "inside", "description", "status"],
                           column_config={"add": st.column_config.CheckboxColumn("add", width="small")})
    tframe = pd.DataFrame([{"add": not t["exists"], "type": t["name"], "group": t["group"], "directed": t["directed"],
                            "description": t["description"], "status": "already exists" if t["exists"] else ""} for t in types])
    st.markdown("**Relationship types**")
    tedit = st.data_editor(tframe, hide_index=True, width="stretch", height=320, key="pack_types",
                           disabled=["type", "group", "directed", "description", "status"],
                           column_config={"add": st.column_config.CheckboxColumn("add", width="small")})
    want_c = [r["category"] for _, r in cedit.iterrows() if r["add"] and not r["status"]]
    want_t = [r["type"] for _, r in tedit.iterrows() if r["add"] and not r["status"]]
    if st.button(f"Add {len(want_c)} categor{'y' if len(want_c) == 1 else 'ies'} and {len(want_t)} relationship type(s)",
                 type="primary", disabled=not (want_c or want_t), key="pack_apply"):
        with db.get_connection() as conn:
            added_c, added_t = taxonomy_packs.apply(conn, profile_id, want_c, want_t)
        st.session_state["pack_flash"] = f"Added {added_c} categor{'y' if added_c == 1 else 'ies'} and {added_t} relationship type(s)."
        safe_rerun()
    if st.session_state.get("pack_flash"):
        st.success(st.session_state.pop("pack_flash"))

def page_lexicon() -> None:
    components.page_header("lexicon")
    with db.get_connection() as conn:
        documents = db.list_documents(conn)
        profile = get_active_profile(conn)
    if not profile:
        render_empty("Select a taxonomy profile first.")
        return
    lexicon_page.render(profile["profile_id"], documents)

def page_relationships() -> None:
    components.page_header("relationships")
    with db.get_connection() as conn:
        documents = db.list_documents(conn)
        profile = get_active_profile(conn)
    if not profile:
        render_empty("Select a taxonomy profile first.")
        return
    relationship_manager.render(profile["profile_id"], documents)

def _candidate_phrase_options(passage_text: str, start: int, end: int) -> dict[str, tuple[int, int]]:
    import re
    spans = {}
    if 0 <= start < end <= len(passage_text):
        spans[passage_text[start:end]] = (start, end)
    tokens = list(re.finditer(r"\S+", passage_text))
    overlapping = [i for i, token in enumerate(tokens) if token.start() < end and token.end() > start]
    if overlapping:
        first, last = min(overlapping), max(overlapping)
        for left in range(max(0, first - 2), first + 1):
            for right in range(last, min(len(tokens), last + 3)):
                if right - left + 1 > 5:
                    continue
                phrase_start = tokens[left].start()
                phrase_end = tokens[right].end()
                phrase = passage_text[phrase_start:phrase_end].strip()
                if phrase:
                    spans.setdefault(phrase, (phrase_start, phrase_end))
        for index in range(max(0, first - 2), min(len(tokens), last + 3)):
            token = tokens[index]
            phrase = passage_text[token.start():token.end()]
            spans.setdefault(phrase, (token.start(), token.end()))
    return spans

def page_ai_review() -> None:
    components.page_header("review")
    with db.get_connection() as conn:
        documents = db.list_documents(conn)
        profile = get_active_profile(conn)
    if not documents or not profile:
        st.info("Import documents and configure a taxonomy profile first.")
        return
    profile_id = profile["profile_id"]
    with db.get_connection() as conn:
        categories = db.get_categories(conn, profile_id)
        entities = db.get_entities(conn, profile_id)
    doc_options = make_document_options(documents)
    selected_doc = st.selectbox("Document", list(doc_options), key="ai_review_doc_v2")
    doc_id = doc_options[selected_doc]
    category_map = {c["name"].lower(): c["category_id"] for c in categories}
    st.checkbox("Replace unreviewed suggestions when re-running", value=True, key="ai_review_replace_pending",
                help="Only suggestions still marked pending are replaced. Accepted and rejected suggestions and all linked mentions are never touched.")
    if st.button("Run Entity Recognition", type="primary", key="run_ai_recognition_v2"):
        progress = st.progress(0.0, text="Preparing recognition...")
        try:
            with db.get_connection() as conn:
                passages = db.get_passages(conn, doc_id)
            def progress_update(current, total):
                progress.progress(current / total if total else 1.0, text=f"Scanning passage {current} of {total}")
            with db.get_connection() as conn:
                never_suggest = entity_ops.suppressed_forms(conn)   # only words the researcher explicitly excluded
                word_lists = lexicon_store.active_lexicon(conn, profile_id)
            found = ai_recognizer.recognize_candidates(passages, category_map, entities, progress_callback=progress_update,
                                                       rejected_surfaces=never_suggest, lexicon=word_lists)
            with db.get_connection() as conn:
                removed = db.clear_pending_candidates(conn, doc_id) if st.session_state.get("ai_review_replace_pending", True) else 0
                count = db.bulk_save_candidates(conn, found)
            progress.empty()
            st.success(f"{count} candidate(s) added to the review queue." + (f" {removed} older unreviewed suggestion(s) were replaced." if removed else ""))
            safe_rerun()
        except Exception as exc:
            progress.empty()
            st.error(f"Recognition failed: {exc}")
    min_conf = st.slider("Minimum confidence", 0.0, 1.0, 0.7, 0.05, key="ai_review_min_conf",
                         help="Weaker suggestions (for example kind-terms such as 'ভেটকি মাছ') stay in the queue but are hidden until you lower this.")
    if st.session_state.get("ai_review_flash"):
        st.success(st.session_state.pop("ai_review_flash"))
    view = st.radio("View", ["Review by word (recommended)", "One by one", "Decisions & corrections"], horizontal=True, key="ai_review_view",
                    label_visibility="collapsed")
    if view.startswith("Review by word"):
        review_queue.render_grouped(doc_id, profile_id, categories, min_conf)
    elif view == "One by one":
        _review_one_by_one(doc_id, profile_id, categories, min_conf)
    else:
        review_queue.render_decisions(doc_id, profile_id)

def _review_one_by_one(doc_id, profile_id, categories, min_conf) -> None:
    with db.get_connection() as conn:
        total = db.count_candidates(conn, doc_id, min_conf)
        all_pending = db.count_candidates(conn, doc_id)
        entities = db.get_entities(conn, profile_id)
    per_page = 20
    pages = max(1, -(-total // per_page))
    page = st.number_input(f"Page (of {pages})", 1, pages, 1, key=f"one_by_one_page_{doc_id}")
    with db.get_connection() as conn:
        candidates = rows_as_dicts(db.get_candidates_paginated(conn, doc_id, per_page, (page - 1) * per_page, min_conf))
    st.caption(f"{total} pending candidate(s) at confidence ≥ {min_conf:.2f}, strongest first"
               + (f" · {all_pending - total} weaker ones hidden" if all_pending > total else "")
               + (f" · showing {len(candidates)} on this page" if total > len(candidates) else ""))
    if not candidates:
        st.info("No pending candidates in this document at this confidence level.")
        return
    categories_by_name = {c["name"]: c["category_id"] for c in categories}
    entity_options = {f"{e['entity_id']} — {e['canonical_name']}": e["entity_id"] for e in entities}
    for candidate in candidates:
        with st.container(border=True):
            passage_text = candidate["passage_text"] or ""
            start, end = int(candidate["char_start"]), int(candidate["char_end"])
            suggestions = _candidate_phrase_options(passage_text, start, end)
            suggestion_labels = list(suggestions)
            st.markdown(f"**Recognition suggestion:** `{candidate['surface_form']}`")
            st.caption(f"Method: {candidate['recognition_method'] or 'unspecified'} · Confidence: {candidate['confidence_score']}")
            if candidate.get("contextual_evidence"):
                st.write(candidate["contextual_evidence"])
            selected_phrase = st.selectbox("Select a single word or phrase from the suggestions", suggestion_labels, index=(suggestion_labels.index(candidate["surface_form"]) if candidate["surface_form"] in suggestion_labels else 0), key=f"candidate_phrase_{candidate['candidate_id']}")
            phrase_start, phrase_end = suggestions[selected_phrase]
            edit_error = None
            with st.expander("Edit before linking: trim words, remove suffix (pratyay / bibhakti)"):
                words_in_span = span_editor.word_spans(passage_text, phrase_start, phrase_end)
                max_trim = min(3, len(words_in_span) - 1)
                drop_left = drop_right = 0
                if max_trim > 0:
                    trim_left_col, trim_right_col = st.columns(2)
                    drop_left = trim_left_col.number_input("Remove words from the start", 0, max_trim, 0, key=f"candidate_dl_{candidate['candidate_id']}")
                    drop_right = trim_right_col.number_input("Remove words from the end", 0, max_trim, 0, key=f"candidate_dr_{candidate['candidate_id']}")
                chosen_suffix, extra_chars, drop_joiner = "", 0, False
                try:
                    mid_start, mid_end = span_editor.edit_span(passage_text, phrase_start, phrase_end, drop_left_words=int(drop_left), drop_right_words=int(drop_right))
                    suffix_options = span_editor.last_word_suffix_options(passage_text, mid_start, mid_end)
                    labels = {f"-{sfx}  ·  {label} ({kind})": sfx for sfx, label, kind in suffix_options}
                    pick = st.selectbox("Remove a suffix from the last word", ["(keep the word as it is)"] + list(labels), key=f"candidate_sfx_{candidate['candidate_id']}")
                    chosen_suffix = labels.get(pick, "")
                    chars_col, joiner_col = st.columns(2)
                    extra_chars = int(chars_col.number_input("Remove extra characters from the end", 0, 6, 0, key=f"candidate_chars_{candidate['candidate_id']}",
                                                             help="For endings not in the list. One Bengali letter plus its vowel sign can be 2 characters."))
                    drop_joiner = joiner_col.checkbox("Drop dangling hasanta / joiner at the end", key=f"candidate_joiner_{candidate['candidate_id']}")
                    phrase_start, phrase_end = span_editor.edit_span(passage_text, mid_start, mid_end, strip_suffix=chosen_suffix,
                                                                     drop_trailing_chars=extra_chars, drop_dangling_joiner=drop_joiner)
                except ValueError as exc:
                    edit_error = str(exc)
                    st.error(edit_error)
                selected_phrase = passage_text[phrase_start:phrase_end] if not edit_error else selected_phrase
                st.markdown(f"Span that will be linked: **{selected_phrase}**" + ("" if selected_phrase == candidate["surface_form"] else f" (suggested: {candidate['surface_form']})"))
                st.caption("Edits only shorten the span, so the linked text is always exactly what the source says. Set the entity's own name below when you create one.")
            same_text_pending = 0
            with db.get_connection() as conn:
                same_text_pending = db.count_pending_by_surface(conn, doc_id, candidate["surface_form"])
            if same_text_pending > 1:
                sure_all = st.checkbox(f"Reject all {same_text_pending} pending suggestions reading '{candidate['surface_form']}' (only for words that are not entities)",
                                       key=f"candidate_reject_same_ok_{candidate['candidate_id']}")
                if sure_all and st.button("Confirm reject all", key=f"candidate_reject_same_{candidate['candidate_id']}",
                                          help="They can be restored under Decisions & corrections."):
                    with db.get_connection() as conn:
                        db.reject_pending_by_surface(conn, doc_id, candidate["surface_form"])
                    safe_rerun()
            context_start = max(0, phrase_start - 80)
            context_end = min(len(passage_text), phrase_end + 80)
            st.text(passage_text[context_start:context_end])
            suggested_category = candidate.get("suggested_category_name")
            if not categories:
                st.warning("No categories exist in the taxonomy.")
                continue
            cat_choice = None
            match_id, match_how = name_variants.match_entity(selected_phrase, entities)
            decision = st.radio("Decision", ["Link to existing entity", "Create new entity", "Reject", "Defer"], index=0 if match_id else 1,
                                horizontal=True, key=f"candidate_decision_{candidate['candidate_id']}_{bool(match_id)}")
            linked_entity = None
            new_name = selected_phrase
            if decision == "Link to existing entity":
                if entity_options:
                    labels = list(entity_options)
                    match_index = next((i for i, lab in enumerate(labels) if entity_options[lab] == match_id), None)
                    linked_entity = st.selectbox("Existing entity", labels, index=match_index, placeholder="Choose the entity…",
                                                 key=f"candidate_link_entity_{candidate['candidate_id']}_{match_id or ''}")
                    if match_id:
                        st.caption(f"Preselected: {match_how}.")
                else:
                    st.info("No existing entity. Choose Create new entity.")
            elif decision == "Create new entity":
                new_name = st.text_input("Canonical entity name", value=selected_phrase, key=f"candidate_canonical_{candidate['candidate_id']}_{zlib.crc32(selected_phrase.encode('utf-8'))}")
                cat_choice = components.category_picker(categories, suggested_category, key=f"candidate_category_v2_{candidate['candidate_id']}")
            apply_all = False
            if decision in ("Link to existing entity", "Create new entity") and same_text_pending > 1:
                apply_all = st.checkbox(f"Apply to all {same_text_pending} pending suggestions reading '{candidate['surface_form']}' in this document",
                                        key=f"candidate_apply_all_{candidate['candidate_id']}",
                                        help="Each occurrence is linked with the same edit. Occurrences where the edit would give a different text stay pending.")
            if st.button("Apply researcher decision", type="primary", key=f"candidate_apply_v2_{candidate['candidate_id']}", disabled=bool(edit_error)):
                if decision == "Defer":
                    st.info("Candidate remains pending.")
                elif decision == "Reject":
                    with db.get_connection() as conn:
                        db.update_candidate_status(conn, candidate["candidate_id"], "rejected")
                    safe_rerun()
                elif decision == "Link to existing entity" and not linked_entity:
                    st.error("Select an existing entity or choose Create new entity.")
                elif decision == "Create new entity" and not new_name.strip():
                    st.error("Canonical entity name cannot be empty.")
                else:
                    try:
                        with db.get_connection() as conn:
                            if decision == "Link to existing entity":
                                entity_id = entity_options[linked_entity]
                            else:
                                entity_id = entity_ops.create_entity(conn, profile_id, new_name, components.resolve_category(conn, profile_id, cat_choice))
                            db.save_mention(conn, entity_id=entity_id, doc_id=doc_id, passage_id=candidate["passage_id"], surface_form=selected_phrase, char_start=phrase_start, char_end=phrase_end)
                            db.update_candidate_status(conn, candidate["candidate_id"], "accepted")
                            if apply_all:
                                linked, skipped = entity_ops.accept_candidates_by_surface(
                                    conn, doc_id, candidate["surface_form"], entity_id,
                                    rel_start=phrase_start - start, rel_end=phrase_end - start, linked_text=selected_phrase)
                                st.session_state["ai_review_flash"] = f"Linked {linked + 1} occurrence(s)" + (f"; {skipped} left pending (edit did not fit)." if skipped else ".")
                        st.success("Selected phrase has been annotated.")
                        safe_rerun()
                    except Exception as exc:
                        st.error(f"Could not save this annotation: {exc}")

def page_trash() -> None:
    components.page_header("trash")
    with db.get_connection() as conn:
        documents = db.list_documents(conn, include_deleted=True)
        deleted_docs = [d for d in documents if d["deleted_at"] is not None]
        deleted_entities = conn.execute("SELECT * FROM entities WHERE deleted_at IS NOT NULL ORDER BY deleted_at DESC").fetchall()
        deleted_rels = conn.execute("SELECT r.relationship_id, r.deleted_at, s.canonical_name AS sn, t.canonical_name AS tn, rt.name AS type_name, r.doc_id FROM relationships r JOIN entities s ON s.entity_id=r.source_entity_id JOIN entities t ON t.entity_id=r.target_entity_id JOIN relationship_types rt ON rt.type_id=r.type_id WHERE r.deleted_at IS NOT NULL ORDER BY r.deleted_at DESC").fetchall()
        deleted_profs = db.list_profiles(conn, include_deleted=True)
        deleted_profs = [p for p in deleted_profs if p["deleted_at"] is not None]
        deleted_projects = [dict(p) for p in conn.execute("""
            SELECT p.project_id, p.name, p.deleted_at,
                   (SELECT COUNT(*) FROM corpora c WHERE c.project_id = p.project_id) AS corpora,
                   (SELECT COUNT(*) FROM documents d JOIN corpora c ON c.corpus_id = d.corpus_id WHERE c.project_id = p.project_id) AS documents
            FROM projects p WHERE p.deleted_at IS NOT NULL ORDER BY p.deleted_at DESC""")]
    if not deleted_docs and not deleted_entities and not deleted_rels and not deleted_profs and not deleted_projects:
        render_empty("Trash is empty.")
        return
    if deleted_projects:
        st.subheader("Deleted Projects")
        for project in deleted_projects:
            with st.container(border=True):
                st.markdown(f"**{html.escape(project['name'])}** (Project {project['project_id']})")
                st.caption(f"Deleted: {project['deleted_at']} · {project['corpora']} corpus/corpora · {project['documents']} document(s)")
                restore_col, delete_col = st.columns(2)
                if restore_col.button("Restore project", key=f"restore_project_{project['project_id']}", type="primary"):
                    with db.get_connection() as conn:
                        db.restore_project(conn, project["project_id"])
                    safe_rerun()
                confirm = delete_col.checkbox("I understand this is irreversible (its documents are deleted too)", key=f"confirm_delete_project_{project['project_id']}")
                if delete_col.button("Permanently delete project", key=f"permanent_project_{project['project_id']}", disabled=not confirm):
                    try:
                        backup = db.create_safe_backup()
                        with db.get_connection() as conn:
                            db.hard_delete_project(conn, project["project_id"])
                        st.session_state["textencode_latest_backup"] = backup
                    except Exception as exc:
                        st.error(f"Project was NOT deleted: {exc}")
                        st.stop()
                    safe_rerun()
    if deleted_docs:
        st.subheader("Deleted Documents")
        for document in deleted_docs:
            with st.container(border=True):
                st.markdown(f"**{document['doc_id']} — {document['title']}**")
                st.caption(f"Deleted: {document['deleted_at']}")
                restore_col, delete_col = st.columns(2)
                if restore_col.button("Restore document", key=f"restore_doc_{document['doc_id']}", type="primary"):
                    with db.get_connection() as conn:
                        db.restore_document(conn, document["doc_id"])
                    safe_rerun()
                confirm = delete_col.checkbox("I understand this is irreversible", key=f"confirm_delete_doc_{document['doc_id']}")
                if delete_col.button("Permanently delete", key=f"permanent_doc_{document['doc_id']}", disabled=not confirm):
                    try:
                        backup = db.create_safe_backup()  # irreversible action: always back up first
                        with db.get_connection() as conn:
                            db.permanent_delete_document(conn, document["doc_id"])
                        st.session_state["textencode_latest_backup"] = backup
                    except Exception as exc:
                        st.error(f"Document was NOT deleted: {exc}")
                        st.stop()
                    safe_rerun()
    if deleted_entities:
        st.subheader("Deleted Entities")
        for entity in deleted_entities:
            with st.container(border=True):
                st.markdown(f"**{entity['entity_id']} — {entity['canonical_name']}**")
                restore_col, delete_col = st.columns(2)
                if restore_col.button("Restore entity", key=f"restore_ent_{entity['entity_id']}", type="primary"):
                    with db.get_connection() as conn:
                        db.restore_entity(conn, entity["entity_id"])
                    safe_rerun()
                confirm = delete_col.checkbox("I understand this is irreversible", key=f"confirm_delete_ent_{entity['entity_id']}")
                if delete_col.button("Permanently delete entity", key=f"permanent_ent_{entity['entity_id']}", disabled=not confirm):
                    with db.get_connection() as conn:
                        conn.execute("DELETE FROM evidence_bundles WHERE relationship_id IN (SELECT relationship_id FROM relationships WHERE source_entity_id=? OR target_entity_id=?)", (entity["entity_id"], entity["entity_id"]))
                        conn.execute("DELETE FROM relationships WHERE source_entity_id=? OR target_entity_id=?", (entity["entity_id"], entity["entity_id"]))
                        conn.execute("DELETE FROM mentions WHERE entity_id=?", (entity["entity_id"],))
                        conn.execute("DELETE FROM entities WHERE entity_id=?", (entity["entity_id"],))
                    safe_rerun()
    if deleted_rels:
        _t = i18n.t
        st.subheader(_t("trash.relationships"))
        flash = st.session_state.pop("trash_rel_flash", None)
        if flash:
            st.success(flash)

        def _purge(rel_ids):
            try:
                backup = db.create_safe_backup()  # irreversible action: always back up first
                with db.get_connection() as conn:
                    for rid in rel_ids:
                        db.permanent_delete_relationship(conn, rid)
                st.session_state["textencode_latest_backup"] = backup
                st.session_state["trash_rel_flash"] = _t("trash.rel.done", count=i18n.num(len(rel_ids)), backup=backup)
            except Exception as exc:
                st.error(_t("trash.not_deleted", error=exc))
                st.stop()
            safe_rerun()

        if len(deleted_rels) > 1:
            with st.container(border=True):
                confirm_all = st.checkbox(_t("trash.rel.confirm_all", count=i18n.num(len(deleted_rels))), key="confirm_purge_all_rels")
                if st.button(_t("trash.rel.permanent_all", count=i18n.num(len(deleted_rels))), key="purge_all_rels", disabled=not confirm_all):
                    _purge([r["relationship_id"] for r in deleted_rels])
        for r in deleted_rels:
            with st.container(border=True):
                st.markdown(f"**{r['sn']}** `[{r['type_name']}]` **{r['tn']}** · {r['relationship_id']}")
                st.caption(f"Doc: {r['doc_id'] or 'Unassigned'} · Deleted: {r['deleted_at']}")
                restore_col, delete_col = st.columns(2)
                if restore_col.button(_t("trash.restore"), key=f"rst_rel_{r['relationship_id']}", type="primary"):
                    with db.get_connection() as conn:
                        db.restore_relationship(conn, r["relationship_id"])
                    safe_rerun()
                confirm = delete_col.checkbox(_t("trash.irreversible"), key=f"confirm_delete_rel_{r['relationship_id']}")
                if delete_col.button(_t("trash.rel.permanent"), key=f"permanent_rel_{r['relationship_id']}", disabled=not confirm):
                    _purge([r["relationship_id"]])
    if deleted_profs:
        st.subheader("Deleted Taxonomy Profiles")
        for p in deleted_profs:
            with st.container(border=True):
                st.markdown(f"**{p['profile_id']} — {p['name']}**")
                if st.button("Restore profile", key=f"rst_prof_{p['profile_id']}", type="primary"):
                    with db.get_connection() as conn:
                        db.restore_profile(conn, p["profile_id"])
                    safe_rerun()

def page_export() -> None:
    components.page_header("export")
    with db.get_connection() as conn:
        documents = db.list_documents(conn)
    if not documents:
        render_empty("Import documents before exporting research data.")
        return
    json_tab, tei_tab, network_tab, spatial_tab = st.tabs(["Dataset JSON", "TEI XML", "Network", "Spatial"])
    with json_tab:
        try:
            with db.get_connection() as conn:
                json_data = exporter.generate_json_export(conn)
            st.download_button("Download JSON", data=json_data.encode("utf-8"), file_name="textencode_dataset.json", mime="application/json", type="primary")
        except Exception as exc:
            st.error(f"JSON export failed: {exc}")
    with tei_tab:
        document_options = make_document_options(documents)
        selected = st.selectbox("Document to export", list(document_options.keys()), key="tei_document")
        if st.button("Generate TEI XML", type="primary"):
            try:
                with db.get_connection() as conn:
                    xml_data = exporter.generate_tei_xml(conn, document_options[selected])
                st.download_button("Download TEI XML", data=xml_data.encode("utf-8"), file_name=f"{document_options[selected]}_tei.xml", mime="application/xml")
            except Exception as exc:
                st.error(f"TEI export failed: {exc}")
    with network_tab:
        scope_options = {"All documents / global": None}
        scope_options.update({f"Document: {label}": doc_id for label, doc_id in make_document_options(documents).items()})
        scope = st.selectbox("Network scope", list(scope_options.keys()), key="network_export_scope")
        if st.button("Generate network exports", type="primary"):
            try:
                with db.get_connection() as conn:
                    graph_data, nodes_csv, edges_csv = exporter.generate_gephi_data(conn, scope_options[scope])
                col1, col2, col3 = st.columns(3)
                col1.download_button("Download GEXF", data=graph_data, file_name="textencode_network.gexf", mime="application/gexf+xml", width="stretch")
                col2.download_button("Download Nodes CSV", data=nodes_csv, file_name="textencode_nodes.csv", mime="text/csv", width="stretch")
                col3.download_button("Download Edges CSV", data=edges_csv, file_name="textencode_edges.csv", mime="text/csv", width="stretch")
            except Exception as exc:
                st.error(f"Network export failed: {exc}")
    with spatial_tab:
        if st.button("Generate GeoJSON", type="primary"):
            try:
                with db.get_connection() as conn:
                    geojson_data = exporter.generate_qgis_geojson(conn)
                st.download_button("Download GeoJSON", data=geojson_data.encode("utf-8"), file_name="textencode_spatial_data.geojson", mime="application/geo+json")
            except Exception as exc:
                st.error(f"Spatial export failed: {exc}")

def page_taxonomy_manager() -> None:
    components.page_header("taxonomy")
    with db.get_connection() as conn:
        profiles = db.list_profiles(conn)
    if not profiles:
        st.error("No taxonomy profile found.")
        return
    names = {p["name"]: p["profile_id"] for p in profiles}
    sel = st.selectbox("Active profile", list(names), key="taxonomy_profile")
    profile_id = names[sel]
    with st.expander("✏️ Edit / manage this profile", expanded=False):
        current = next(p for p in profiles if p["profile_id"] == profile_id)
        with st.form(f"edit_profile_{profile_id}"):
            p_name = st.text_input("Profile name", value=current["name"])
            p_desc = st.text_area("Description", value=current["description"] or "")
            p_active = st.checkbox("Active", value=bool(current["is_active"]))
            b1, b2, b3 = st.columns(3)
            psave = b1.form_submit_button("Save profile", type="primary")
            ptrash = b2.form_submit_button("Move to Trash")
            pperm = b3.form_submit_button("Permanent delete")
        if psave:
            with db.get_connection() as conn:
                db.update_profile(conn, profile_id, p_name, p_desc, 1 if p_active else 0)
            safe_rerun()
        if ptrash:
            with db.get_connection() as conn:
                db.soft_delete_profile(conn, profile_id)
            safe_rerun()
        if pperm:
            try:
                with db.get_connection() as conn:
                    db.hard_delete_profile(conn, profile_id)
                safe_rerun()
            except ValueError as exc:
                st.error(str(exc))
    with st.form("new_profile_form"):
        n_name = st.text_input("Create new profile name")
        n_desc = st.text_input("Description")
        if st.form_submit_button("Create profile"):
            if n_name.strip():
                with db.get_connection() as conn:
                    conn.execute("INSERT INTO taxonomy_profiles (name, description, created_at) VALUES (?,?,?)", (n_name.strip(), n_desc.strip() or None, db.utc_now()))
                    npid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
                    for nm, dsc in db.DEFAULT_CATEGORIES:
                        conn.execute("INSERT INTO entity_categories (profile_id,name,description,is_default) VALUES (?,?,?,1)", (npid, nm, dsc))
                    for nm, dsc, dr in db.DEFAULT_RELATIONSHIP_TYPES:
                        conn.execute("INSERT INTO relationship_types (profile_id,name,description,directed,is_default) VALUES (?,?,?,?,1)", (npid, nm, dsc, dr))
                safe_rerun()
    pack_tab, cat_tab, rel_tab, attr_tab, export_tab = st.tabs(["📦 Add from packs", "Entity Categories", "Relationship Types", "Custom Metadata", "Export"])
    with pack_tab:
        _render_taxonomy_packs(profile_id)
    with cat_tab:
        with db.get_connection() as conn:
            categories = db.get_categories(conn, profile_id)
        cmap = {c["name"]: c["category_id"] for c in categories}
        with st.form("taxonomy_add_category"):
            name = st.text_input("Category name")
            desc = st.text_input("Description")
            parent = st.selectbox("Parent (optional)", ["None"] + list(cmap))
            add = st.form_submit_button("Add category", type="primary")
        if add and name.strip():
            with db.get_connection() as conn:
                db.save_category(conn, profile_id=profile_id, name=name.strip(), description=desc.strip(), parent_id=cmap.get(parent))
            safe_rerun()
        if categories:
            st.dataframe(pd.DataFrame([dict(c) for c in categories]), hide_index=True, width="stretch")
    with rel_tab:
        with db.get_connection() as conn:
            rtypes = db.get_relationship_types(conn, profile_id)
        with st.form("taxonomy_add_relation_type"):
            name = st.text_input("Relationship type name")
            group = st.text_input("Group", value="General")
            desc = st.text_input("Description")
            directed = st.checkbox("Directed", value=True)
            add = st.form_submit_button("Add type", type="primary")
        if add and name.strip():
            with db.get_connection() as conn:
                db.save_relationship_type(conn, profile_id=profile_id, group_name=group.strip(), name=name.strip(), description=desc.strip(), directed=1 if directed else 0)
            safe_rerun()
        if rtypes:
            st.dataframe(pd.DataFrame([dict(r) for r in rtypes]), hide_index=True, width="stretch")
    with attr_tab:
        with db.get_connection() as conn:
            attrs = db.get_attribute_definitions(conn, profile_id)
        with st.form("taxonomy_add_attribute"):
            target = st.selectbox("Applies to", ["entities", "relationships"])
            name = st.text_input("Attribute name")
            dtype = st.selectbox("Data type", ["text", "integer", "decimal", "date", "boolean", "json"])
            add = st.form_submit_button("Add metadata field", type="primary")
        if add and name.strip():
            with db.get_connection() as conn:
                db.save_attribute_definition(conn, profile_id=profile_id, target_table=target, category_id=None, name=name.strip(), data_type=dtype, description="")
            safe_rerun()
        if attrs:
            st.dataframe(pd.DataFrame([dict(a) for a in attrs]), hide_index=True, width="stretch")
    with export_tab:
        with db.get_connection() as conn:
            prof = dict(conn.execute("SELECT * FROM taxonomy_profiles WHERE profile_id=?", (profile_id,)).fetchone())
            cats = [dict(c) for c in db.get_categories(conn, profile_id)]
            rts = [dict(r) for r in db.get_relationship_types(conn, profile_id)]
            ats = [dict(a) for a in db.get_attribute_definitions(conn, profile_id)]
        payload = {"format": "TextEncodeTaxonomy", "version": 1, "profile": prof, "categories": cats, "relationship_types": rts, "attribute_definitions": ats}
        st.download_button("Download taxonomy JSON", data=json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"), file_name=f"textencode_taxonomy_{profile_id}.json", mime="application/json")

# =====================================================================
# NAVIGATION
# =====================================================================

def _render_sidebar_context() -> None:
    """Current project and the document last opened in the Reader."""
    doc_id = st.session_state.get("selected_doc")
    project_name = doc_label = None
    if doc_id:
        try:
            with db.get_connection() as conn:
                row = conn.execute("SELECT d.doc_id, d.title, p.name AS project FROM documents d "
                                   "LEFT JOIN corpora c ON c.corpus_id = d.corpus_id LEFT JOIN projects p ON p.project_id = c.project_id "
                                   "WHERE d.doc_id = ? AND d.deleted_at IS NULL", (doc_id,)).fetchone()
            if row:
                project_name, doc_label = row["project"], f"{row['doc_id']} · {row['title']}"
        except Exception:
            pass
    components.sidebar_context(project_name, doc_label)

_render_sidebar_context()
t = i18n.t  # module-level shortcut for the navigation labels below
navigation = st.navigation({
    t("nav.group.workspace"): [
        st.Page(page_dashboard, title=t("nav.dashboard"), icon=":material/dashboard:", default=True),
        st.Page(page_projects, title=t("nav.projects"), icon=":material/folder_special:"),
        st.Page(page_documents, title=t("nav.documents"), icon=":material/folder_open:"),
        st.Page(page_reader, title=t("nav.reader"), icon=":material/menu_book:"),
    ],
    t("nav.group.analysis"): [
        st.Page(page_text_analysis, title=t("nav.text_analysis"), icon=":material/analytics:"),
        st.Page(page_network_analysis, title=t("nav.network"), icon=":material/hub:"),
        st.Page(page_spatial_analysis, title=t("nav.spatial"), icon=":material/map:"),
    ],
    t("nav.group.annotation"): [
        st.Page(page_manual_annotation, title=t("nav.manual_annotation"), icon=":material/edit_note:"),
        st.Page(page_ai_review, title=t("nav.review"), icon=":material/fact_check:"),
        st.Page(page_entities, title=t("nav.entities"), icon=":material/category:"),
        st.Page(page_relationships, title=t("nav.relationships"), icon=":material/link:"),
    ],
    t("nav.group.configuration"): [
        st.Page(page_taxonomy_manager, title=t("nav.taxonomy"), icon=":material/account_tree:"),
        st.Page(page_lexicon, title=t("nav.lexicon"), icon=":material/dictionary:"),
        st.Page(page_trash, title=t("nav.trash"), icon=":material/delete:"),
        st.Page(page_export, title=t("nav.export"), icon=":material/download:"),
        st.Page(settings_page.render_settings, title=t("nav.settings"), icon=":material/settings:"),
        st.Page(help_page.render_help, title=t("nav.help"), icon=":material/help:"),
    ],
}, expanded=True)
if _THEME_NEEDS_RERUN:
    st.switch_page(navigation)  # run again to show the newly chosen theme, on the page that was asked for
navigation.run()
components.footer(app_version.app_version())
