import streamlit as st
def page_header(title: str, subtitle: str = None):
    st.title(title)
    if subtitle: st.markdown(f"<p style='color: var(--text-muted); font-size: 1.05rem; margin-top: -10px; margin-bottom: 25px;'>{subtitle}</p>", unsafe_allow_html=True)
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
                st.markdown(f"<div class='metric-container' title='{m['label']}'><div class='metric-label'>{m['label']}</div>"
                            f"<div class='metric-value'>{_fmt(m['value'])}</div></div>", unsafe_allow_html=True)
def empty_state(message: str, icon: str = "📭"):
    st.markdown(f"<div style='text-align: center; padding: 50px; background: var(--surface); border-radius: 8px; border: 1px dashed var(--border);'><div style='font-size: 2rem; margin-bottom: 10px;'>{icon}</div><div style='color: var(--text-muted);'>{message}</div></div>", unsafe_allow_html=True)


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
    pick = st.selectbox(label, options, index=options.index(default_label) if default_label else 0, key=key)
    if pick != NEW_CATEGORY:
        return ("existing", labels[pick])
    c1, c2 = st.columns([1.3, 1])
    name = c1.text_input("New category name", key=f"{key}_newname", placeholder="e.g. Fruit, Profession, Bird")
    parent_label = c2.selectbox("Inside (optional)", ["— top level —"] + list(labels), key=f"{key}_parent")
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
