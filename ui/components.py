import html

import streamlit as st

from utils import i18n


def page_header(title: str, subtitle: str | None = None):
    """Page title, the other-language title in small type, and a one-line description.

    `title` is a page key (e.g. "review", looked up as page.review.title) or plain text.
    """
    if f"page.{title}.title" in i18n.catalogue("en"):
        key = title
        title = i18n.t(f"page.{key}.title")
        other = i18n.alt(f"page.{key}.title")
        subtitle = i18n.t(f"page.{key}.subtitle") if subtitle is None else subtitle
    else:
        other = ""
    alt_html = (f"<span class='anv-page-alt' lang='{i18n.other_language()}'>{html.escape(other)}</span>"
                if other and other != title and i18n.bilingual_terms() else "")
    sub_html = f"<p class='anv-page-sub'>{html.escape(subtitle)}</p>" if subtitle else ""
    st.markdown(f"<header class='anv-page-head' lang='{i18n.current_language()}'><h1>{html.escape(title)}</h1>{alt_html}{sub_html}</header>",
                unsafe_allow_html=True)


def sidebar_context(project_name: str | None, document_label: str | None):
    """Current project and document, shown under the logo in the sidebar."""
    doc = html.escape(document_label) if document_label else f"<span class='anv-muted'>{html.escape(i18n.t('sidebar.no_document'))}</span>"
    proj = f"<div class='anv-ctx-value'>{html.escape(project_name)}</div>" if project_name else ""
    st.markdown(
        f"<div class='anv-context'><div class='anv-ctx-label'>{html.escape(i18n.t('sidebar.project'))} · {html.escape(i18n.t('sidebar.document'))}</div>"
        f"{proj}<div class='anv-ctx-value'>{doc}</div></div>", unsafe_allow_html=True)


def footer(version: str):
    st.markdown(
        f"<footer class='anv-footer'>{html.escape(i18n.t('brand.name'))} · {html.escape(i18n.t('footer.credit'))} · "
        f"{html.escape(i18n.t('footer.version', version=version))} · {html.escape(i18n.t('footer.local'))}</footer>",
        unsafe_allow_html=True)


def _fmt(value):
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        return f"{value:,.2f}"
    return str(value)


def metric_row(metrics: list[dict], per_row: int = 3):
    """Metric cards, at most `per_row` per row so labels and numbers never break mid-word."""
    for i in range(0, len(metrics), per_row):
        chunk = metrics[i:i + per_row]
        cols = st.columns(per_row)
        for col, m in zip(cols, chunk):
            with col:
                st.markdown(f"<div class='metric-container' title='{html.escape(str(m['label']), quote=True)}'><div class='metric-label'>{html.escape(str(m['label']))}</div>"
                            f"<div class='metric-value'>{html.escape(_fmt(m['value']))}</div></div>", unsafe_allow_html=True)
def empty_state(message: str, icon: str = "📭"):
    st.markdown(f"<div style='text-align: center; padding: 50px; background: var(--surface); border-radius: 8px; border: 1px dashed var(--border);'><div style='font-size: 2rem; margin-bottom: 10px;'>{icon}</div><div style='color: var(--text-muted);'>{html.escape(str(message))}</div></div>", unsafe_allow_html=True)


NEW_CATEGORY = "➕ New category…"


def category_picker(categories, default_name=None, key="cat_pick", label="Category"):
    """Category selectbox with a '➕ New category…' option.

    Returns ("existing", category_id) or ("new", name, parent_id, description). Sub-categories are shown
    as 'Parent › Child' so the hierarchy is visible while choosing.
    """
    by_id = {c["category_id"]: c for c in categories}

    def display(c):
        parent = by_id.get(c["parent_id"]) if "parent_id" in c.keys() and c["parent_id"] else None
        return f"{parent['name']} › {c['name']}" if parent else c["name"]

    labels = {display(c): c["category_id"] for c in sorted(categories, key=lambda c: display(c).lower())}
    options = list(labels) + [NEW_CATEGORY]
    default_label = next((l for l, cid in labels.items() if by_id[cid]["name"] == default_name), None)
    def shown(option):
        if option == NEW_CATEGORY:
            return i18n.t("category.new")
        return " › ".join(i18n.category(part) for part in option.split(" › "))
    pick = st.selectbox(label, options, index=options.index(default_label) if default_label else 0, key=key, format_func=shown)
    if pick != NEW_CATEGORY:
        return ("existing", labels[pick])
    c1, c2 = st.columns([1.3, 1])
    name = c1.text_input(i18n.t("category.new.name"), key=f"{key}_newname", placeholder=i18n.t("category.new.placeholder"))
    parent_label = c2.selectbox(i18n.t("category.new.parent"), ["— top level —"] + list(labels), key=f"{key}_parent",
                                format_func=lambda o: i18n.t("category.new.top") if o == "— top level —" else shown(o))
    return ("new", name.strip(), None if parent_label == "— top level —" else labels[parent_label], "")


def resolve_category(conn, profile_id, choice) -> int:
    """Turn a category_picker choice into a category id, creating the new category if needed."""
    from database import taxonomy_packs
    if choice[0] == "existing":
        return choice[1]
    _, name, parent_id, description = choice
    if not name:
        raise ValueError("Type a name for the new category.")
    return taxonomy_packs.create_category(conn, profile_id, name, parent_id, description or "Created during review")
