import streamlit as st

from ui import components, tokens
from utils import app_settings, version

THEME_LABELS = {"Warm Ivory": "Warm Ivory (light)", "Ink-blue Black": "Ink-blue Black (dark)"}


def _save() -> None:
    if not app_settings.save_from_session(st.session_state):
        st.session_state["_settings_save_failed"] = True


def render_settings():
    components.page_header("Settings", "Appearance and reading. Your choices are saved on this computer.")
    names = list(tokens.THEMES)
    current = tokens.resolve_theme_name(st.session_state.get("theme_mode"))
    theme = st.radio("Theme", names, index=names.index(current), horizontal=True,
                     format_func=lambda n: THEME_LABELS.get(n, n))
    if theme != current:
        st.session_state.theme_mode = theme
        _save()
        st.rerun()
    st.divider()
    st.subheader("Reading")
    col1, col2, col3 = st.columns(3)
    with col1: font_size = st.slider("Font size (rem)", 0.8, 1.5, float(st.session_state.get("reading_font_size", 1.15)), 0.05)
    with col2: line_height = st.slider("Line spacing", 1.2, 2.5, float(st.session_state.get("reading_line_height", 1.8)), 0.1)
    with col3: width = st.slider("Reading width (px)", 500, 1200, int(st.session_state.get("reading_width", 800)), 50)
    if (font_size, line_height, width) != (st.session_state.get("reading_font_size"), st.session_state.get("reading_line_height"), st.session_state.get("reading_width")):
        st.session_state.reading_font_size = font_size
        st.session_state.reading_line_height = line_height
        st.session_state.reading_width = width
        _save()
        st.rerun()

    def _reset():
        st.session_state.update({k: v for k, v in app_settings.DEFAULTS.items() if k != "language"})
        _save()

    st.button("Reset to defaults", on_click=_reset)
    if st.session_state.pop("_settings_save_failed", False):
        st.warning("Your settings apply now but could not be saved for next time (the settings file is not writable).")
    st.caption(f"ANVAYA {version.app_version()} · settings file: {app_settings.settings_path().name}")
