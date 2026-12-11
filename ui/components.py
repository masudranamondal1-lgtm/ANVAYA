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
