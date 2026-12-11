import streamlit as st

from ui import components, tokens
from utils import app_settings, i18n, version


def _save() -> None:
    if not app_settings.save_from_session(st.session_state):
        st.session_state["_settings_save_failed"] = True


def render_settings():
    t = i18n.t
    components.page_header("settings")

    names = list(tokens.THEMES)
    current = tokens.resolve_theme_name(st.session_state.get("theme_mode"))
    theme = st.radio(t("settings.theme"), names, index=names.index(current), horizontal=True,
                     format_func=lambda n: t(f"settings.theme.{n}"))
    if theme != current:
        st.session_state.theme_mode = theme
        _save()
        st.rerun()

    langs = list(i18n.LANGUAGES)
    lang = st.radio(t("settings.language"), langs, index=langs.index(i18n.current_language()), horizontal=True,
                    format_func=lambda code: i18n.LANGUAGES[code], help=t("settings.language.help"))
    if lang != i18n.current_language():
        st.session_state.language = lang
        _save()
        st.rerun()
    if lang == "bn":
        st.caption(t("settings.partial"))
    bilingual = st.checkbox(t("settings.bilingual"), value=bool(st.session_state.get("bilingual_terms", True)),
                            help=t("settings.bilingual.help"))
    if bilingual != st.session_state.get("bilingual_terms", True):
        st.session_state.bilingual_terms = bilingual
        _save()
        st.rerun()

    st.divider()
    st.subheader(t("settings.wikidata"))
    auto = st.checkbox(t("settings.wikidata.auto"), value=bool(st.session_state.get("wikidata_autolookup", False)),
                       help=t("review.wd.auto.help"))
    if auto != bool(st.session_state.get("wikidata_autolookup", False)):
        st.session_state.wikidata_autolookup = auto
        _save()
        st.rerun()
    st.divider()
    st.subheader(t("settings.whg"))
    st.caption(t("settings.whg.about"))
    current = st.session_state.get("whg_token", "")
    with st.form("settings_whg"):
        token = st.text_input(t("settings.whg.token"), value="", type="password",
                              placeholder=t("settings.whg.saved") if current else t("settings.whg.placeholder"))
        a, b = st.columns(2)
        save = a.form_submit_button(t("common.save"), type="primary")
        clear = b.form_submit_button(t("settings.whg.clear"), disabled=not current)
    if save and token.strip():
        cleaned = app_settings._clean({"whg_token": token}).get("whg_token", "")
        if not cleaned:
            st.error(t("settings.whg.invalid"))
        else:
            st.session_state.whg_token = cleaned
            _save()
            st.success(t("settings.whg.done"))
    if clear:
        st.session_state.whg_token = ""
        _save()
        st.rerun()
    st.caption(t("settings.whg.status.on") if st.session_state.get("whg_token") else t("settings.whg.status.off"))
    st.divider()
    st.subheader(t("settings.reading"))
    col1, col2, col3 = st.columns(3)
    with col1: font_size = st.slider(t("settings.font_size"), 0.8, 1.5, float(st.session_state.get("reading_font_size", 1.15)), 0.05)
    with col2: line_height = st.slider(t("settings.line_spacing"), 1.2, 2.5, float(st.session_state.get("reading_line_height", 1.8)), 0.1)
    with col3: width = st.slider(t("settings.width"), 500, 1200, int(st.session_state.get("reading_width", 800)), 50)
    if (font_size, line_height, width) != (st.session_state.get("reading_font_size"), st.session_state.get("reading_line_height"), st.session_state.get("reading_width")):
        st.session_state.reading_font_size = font_size
        st.session_state.reading_line_height = line_height
        st.session_state.reading_width = width
        _save()
        st.rerun()

    def _reset():
        keep = ("language", "bilingual_terms", "wikidata_autolookup", "whg_token")
        st.session_state.update({k: v for k, v in app_settings.DEFAULTS.items() if k not in keep})
        _save()

    st.button(t("settings.reset"), on_click=_reset)
    if st.session_state.pop("_settings_save_failed", False):
        st.warning(t("settings.save_failed"))
    st.caption(t("settings.version_line", version=version.app_version(), file=app_settings.settings_path().name))
