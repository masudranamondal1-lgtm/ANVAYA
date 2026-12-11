"""Theme for ANVAYA | অন্বয়.

The look is set mainly through Streamlit's own theme settings, so Streamlit's
widgets (buttons, tables, alerts, inputs) are drawn in the same colours as the
page whatever the computer's light/dark setting. A small CSS layer adds what
Streamlit can't express: the mention highlight, the reading column and the
metric cards. Colours come only from ui/tokens.py.
"""
from __future__ import annotations

from pathlib import Path

import streamlit as st

from ui import tokens

ROOT = Path(__file__).resolve().parent.parent
BRAND_DIR = ROOT / "static" / "brand"

# Kept for code that still imports theme.THEMES; the values are the new tokens.
THEMES = tokens.THEMES


def streamlit_theme_options(name: str | None) -> dict[str, object]:
    """Streamlit config options ("theme.*") for one theme."""
    c = tokens.tokens(name)
    return {
        "theme.base": c["base"],
        "theme.primaryColor": c["accent"],
        "theme.backgroundColor": c["bg"],
        "theme.secondaryBackgroundColor": c["card"],
        "theme.textColor": c["text"],
        "theme.linkColor": c["accent_text"],
        "theme.borderColor": c["rule"],
        "theme.dataframeBorderColor": c["rule"],
        "theme.dataframeHeaderBackgroundColor": c["card"],
        "theme.dataframeHeaderTextColor": c["text"],
        "theme.codeBackgroundColor": c["card"],
        "theme.showWidgetBorder": True,
        "theme.greenColor": c["accent"],
        "theme.greenBackgroundColor": c["accent_soft"],
        "theme.greenTextColor": c["accent_text"],
        "theme.redColor": c["danger"],
        "theme.redBackgroundColor": c["danger_soft"],
        "theme.redTextColor": c["danger"],
        "theme.blueBackgroundColor": c["info_soft"],
        "theme.blueTextColor": c["info_text"],
        "theme.yellowBackgroundColor": c["warning_soft"],
        "theme.yellowTextColor": c["warning_text"],
        "theme.font": tokens.FONT_BODY,
        "theme.headingFont": tokens.FONT_HEADING,
        "theme.codeFont": tokens.FONT_CODE,
        "theme.headingFontSizes": ["1.75rem", "1.35rem", "1.15rem", "1rem", "0.95rem", "0.9rem"],
        "theme.headingFontWeights": [400, 600, 600, 600, 600, 600],
        "theme.baseRadius": "0.3rem",
        "theme.buttonRadius": "0.3rem",
        "theme.sidebar.backgroundColor": c["card"],
        "theme.sidebar.secondaryBackgroundColor": c["bg"],
        "theme.sidebar.borderColor": c["rule"],
    }


def config_toml(name: str = tokens.DEFAULT_THEME) -> str:
    """The .streamlit/config.toml text: server options plus the default theme.

    The file only decides the very first paint; apply_theme() sets the chosen
    theme at run time.
    """
    def fmt(value):
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, list):
            return "[" + ", ".join(fmt(v) for v in value) + "]"
        if isinstance(value, (int, float)):
            return str(value)
        return '"' + str(value).replace('"', '\\"') + '"'

    opts = streamlit_theme_options(name)
    main = {k[len("theme."):]: v for k, v in opts.items() if k.count(".") == 1}
    side = {k[len("theme.sidebar."):]: v for k, v in opts.items() if k.startswith("theme.sidebar.")}
    lines = [
        "# Generated from ui/tokens.py by ui/theme.py:config_toml(). Edit the tokens, not this file.",
        "[server]",
        "enableStaticServing = true",
        "",
        "[browser]",
        "gatherUsageStats = false",
        "",
        "[client]",
        'toolbarMode = "minimal"',
        "",
        "[theme]",
    ]
    lines += [f"{k} = {fmt(v)}" for k, v in main.items()]
    for family, file_name, weight, urange in tokens.FONT_FACES:
        lines += ["", "[[theme.fontFaces]]", f"family = {fmt(family)}",
                  f"url = {fmt(tokens.FONT_URL_PREFIX + file_name)}", f"weight = {fmt(weight)}",
                  'style = "normal"', f"unicodeRange = {fmt(urange)}"]
    lines += ["", "[theme.sidebar]"] + [f"{k} = {fmt(v)}" for k, v in side.items()]
    return "\n".join(lines) + "\n"


def css(name: str | None) -> str:
    c = tokens.tokens(name)
    size = st.session_state.get("reading_font_size", 1.15)
    height = st.session_state.get("reading_line_height", 1.8)
    width = st.session_state.get("reading_width", 800)
    return f"""
<style>
:root {{
  --bg: {c['bg']}; --surface: {c['card']}; --text: {c['text']}; --text-muted: {c['muted']};
  --accent: {c['accent']}; --accent-text: {c['accent_text']}; --border: {c['rule']};
  --highlight: {c['highlight']}; --ochre: {c['ochre']}; --danger: {c['danger']};
  --nav-bg: {c['card']}; --nav-text: {c['text']};
  --font-reading: {tokens.FONT_READING}; --font-display-bn: {tokens.FONT_BENGALI_DISPLAY};
}}
/* Filled (primary) buttons: text colour that passes contrast in both themes */
button[kind="primary"], button[kind="primaryFormSubmit"],
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primaryFormSubmit"] {{
  color: {c['on_accent']} !important;
}}
button[kind="primary"] *, button[kind="primaryFormSubmit"] *,
[data-testid="stBaseButton-primary"] *, [data-testid="stBaseButton-primaryFormSubmit"] * {{
  color: {c['on_accent']} !important;
}}
/* Mention highlight: ochre fill + ochre underline, never padding (keeps Bengali clusters whole) */
mark {{
  background-color: var(--highlight) !important; color: var(--text) !important;
  box-shadow: inset 0 -2px 0 var(--ochre); padding: 0 !important; border-radius: 2px;
}}
/* Page header */
.anv-page-head {{ margin: 0 0 1.25rem; padding-bottom: 0.75rem; border-bottom: 1px solid var(--border); }}
.anv-page-head h1 {{ font-family: 'Source Serif 4', 'Tiro Bangla', serif; font-weight: 400; font-size: 1.75rem; line-height: 1.3; margin: 0; padding: 0; }}
.anv-page-head h1:lang(bn), .anv-page-head:lang(bn) h1 {{ font-family: 'Tiro Bangla', 'Source Serif 4', serif; }}
.anv-page-alt {{ display: block; font-family: var(--font-display-bn); color: var(--text-muted); font-size: 0.95rem; margin-top: 0.1rem; }}
.anv-page-alt:lang(en) {{ font-family: 'Source Serif 4', serif; }}
.anv-page-sub {{ color: var(--text-muted); font-size: 0.95rem; margin: 0.35rem 0 0; }}
/* Less empty space above the page */
[data-testid="stMainBlockContainer"] {{ padding-top: 2.5rem !important; }}
/* Sidebar: current project and document directly under the logo */
[data-testid="stSidebarContent"] {{ display: flex; flex-direction: column; }}
[data-testid="stSidebarHeader"] {{ order: -3; }}
[data-testid="stSidebarUserContent"] {{ order: -2; padding-top: 0 !important; padding-bottom: 0.25rem !important; }}
.anv-context {{ border-top: 1px solid var(--border); border-bottom: 1px solid var(--border); padding: 0.55rem 0.1rem; margin-bottom: 0.75rem; font-size: 0.82rem; line-height: 1.45; }}
.anv-ctx-label {{ color: var(--text-muted); font-size: 0.75rem; margin-bottom: 0.15rem; }}
.anv-ctx-value {{ font-family: 'Noto Serif Bengali', Inter, sans-serif; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
.anv-muted {{ color: var(--text-muted); font-family: Inter, 'Noto Serif Bengali', sans-serif; }}
.anv-editorial {{ font-family: var(--font-display-bn); color: {c['sepia']}; font-size: 1.15rem; margin: -0.5rem 0 1rem; }}
.anv-footer {{ margin-top: 3rem; padding-top: 0.75rem; border-top: 1px solid var(--border); color: var(--text-muted); font-size: 0.78rem; }}
/* Candidate Review card */
.anv-card-head {{ margin-bottom: 0.4rem; }}
.anv-state {{ font-size: 0.78rem; color: var(--text-muted); }}
.anv-word {{ font-family: var(--font-display-bn); font-size: 2.4rem; line-height: 1.25; margin: 0.15rem 0 0.35rem; }}
.anv-chips {{ display: flex; flex-wrap: wrap; gap: 0.4rem 0.6rem; align-items: center; }}
.anv-chip {{ display: inline-flex; align-items: center; gap: 0.35rem; border: 1px solid var(--border); border-radius: 3px; padding: 0.1rem 0.55rem; font-size: 0.82rem; }}
.anv-dot {{ width: 0.5rem; height: 0.5rem; border-radius: 50%; display: inline-block; }}
.anv-tag {{ font-size: 0.78rem; color: {c['sepia']}; border-bottom: 1px dotted {c['sepia']}; }}
.anv-meta {{ font-size: 0.78rem; color: var(--text-muted); }}
.anv-subhead {{ font-size: 0.78rem; color: var(--text-muted); margin: 0.75rem 0 0.25rem; padding-top: 0.6rem; border-top: 1px solid var(--border); }}
.anv-example {{ font-family: var(--font-reading); font-size: 1.02rem; line-height: 1.85; padding: 0.35rem 0; border-bottom: 1px solid var(--border); }}
/* Larger sidebar logo (seal + ANVAYA / অন্বয়) */
[data-testid="stSidebarLogo"] {{ height: 3rem !important; max-width: 100% !important; }}
.reader-container {{
  background-color: var(--surface); padding: 32px 40px; border-radius: 6px; border: 1px solid var(--border);
  font-family: var(--font-reading); font-size: {size}rem; line-height: {height};
  max-width: {width}px; margin: 0 auto; color: var(--text);
}}
.metric-container {{ background: var(--surface); padding: 14px 16px; border-radius: 6px; border: 1px solid var(--border); margin-bottom: 10px; min-width: 0; }}
.metric-label {{ color: var(--text-muted); font-size: 0.8rem; margin-bottom: 4px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.metric-value {{ font-family: 'Source Serif 4', serif; font-size: clamp(1.3rem, 2.2vw, 1.9rem); color: var(--text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
</style>
"""


def _set_options(options: dict[str, object]) -> list[str]:
    """Set Streamlit options; return keys this Streamlit version doesn't know."""
    skipped = []
    for key, value in options.items():
        try:
            st._config.set_option(key, value)
        except Exception:
            skipped.append(key)
    return skipped


def _current_options(keys) -> dict[str, object]:
    current = {}
    for key in keys:
        try:
            current[key] = st._config.get_option(key)
        except Exception:
            current[key] = None
    return current


def apply_theme(mode_name: str | None) -> bool:
    """Apply the chosen theme and add the CSS layer.

    Streamlit reads its theme options when a run starts, so a change shows on
    the next run. Returns True when the page should run once more; the caller
    does that after st.navigation() so the page the user asked for is kept.
    """
    name = tokens.resolve_theme_name(mode_name)
    options = streamlit_theme_options(name)
    needs_rerun = False
    if _current_options(options) != options:
        _set_options(options)
        if st.session_state.get("_theme_rerun_for") != name:
            st.session_state["_theme_rerun_for"] = name
            needs_rerun = True
    st.markdown(css(name), unsafe_allow_html=True)
    return needs_rerun


def render_brand(mode_name: str | None) -> None:
    """The ANVAYA seal and wordmark at the top of the sidebar."""
    dark = tokens.tokens(mode_name)["base"] == "dark"
    logo = BRAND_DIR / ("anvaya-logo-dark.svg" if dark else "anvaya-logo-light.svg")
    seal = BRAND_DIR / ("anvaya-seal-dark.svg" if dark else "anvaya-seal-light.svg")
    try:
        st.logo(str(logo), size="large", icon_image=str(seal))
    except Exception:
        pass
