"""Design tokens: contrast, theme names, generated config, fonts and brand files."""
import re
import unicodedata
from pathlib import Path

import pytest

from ui import tokens, theme

ROOT = Path(__file__).resolve().parent.parent


def _lum(hex_colour):
    h = hex_colour.lstrip("#")
    rgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    rgb = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def contrast(a, b):
    x, y = sorted([_lum(a), _lum(b)], reverse=True)
    return (x + 0.05) / (y + 0.05)


TEXT_PAIRS = [("text", "bg"), ("text", "card"), ("muted", "bg"), ("muted", "card"),
              ("accent_text", "bg"), ("accent_text", "card"), ("accent_text", "accent_soft"),
              ("on_accent", "accent"), ("danger", "bg"), ("danger", "card"), ("danger", "danger_soft"),
              ("text", "highlight"), ("info_text", "info_soft"), ("warning_text", "warning_soft"),
              ("oxblood", "bg"), ("sepia", "bg")]


@pytest.mark.parametrize("name", list(tokens.THEMES))
@pytest.mark.parametrize("fg,bg", TEXT_PAIRS)
def test_text_pairs_meet_wcag_aa(name, fg, bg):
    c = tokens.THEMES[name]
    assert contrast(c[fg], c[bg]) >= 4.5, f"{name}: {fg} on {bg} = {contrast(c[fg], c[bg]):.2f}"


@pytest.mark.parametrize("name", list(tokens.THEMES))
def test_category_dots_are_visible(name):
    c = tokens.THEMES[name]
    for key in tokens.CATEGORY_COLOURS:
        colour = tokens.category_colour(key, name)
        assert contrast(colour, c["card"]) >= 3.0, f"{name}: {key} {colour}"


def test_exactly_two_themes_and_legacy_names_map():
    assert list(tokens.THEMES) == ["Warm Ivory", "Ink-blue Black"]
    assert tokens.THEMES["Warm Ivory"]["base"] == "light" and tokens.THEMES["Ink-blue Black"]["base"] == "dark"
    assert tokens.resolve_theme_name("Classic Light") == "Warm Ivory"
    assert tokens.resolve_theme_name("Dark Research") == "Ink-blue Black"
    assert tokens.resolve_theme_name("Warm Charcoal") == "Ink-blue Black"
    assert tokens.resolve_theme_name(None) == "Warm Ivory"
    assert tokens.resolve_theme_name("nonsense") == "Warm Ivory"


def test_spec_colours_kept_in_light_theme():
    c = tokens.THEMES["Warm Ivory"]
    assert (c["bg"], c["accent"], c["oxblood"], c["ochre"]) == ("#F5F0E5", "#477354", "#762F3C", "#D5A34A")
    assert tokens.THEMES["Ink-blue Black"]["bg"] == "#171E27"


def test_streamlit_theme_follows_tokens():
    for name, c in tokens.THEMES.items():
        o = theme.streamlit_theme_options(name)
        assert o["theme.base"] == c["base"]
        assert o["theme.backgroundColor"] == c["bg"] and o["theme.textColor"] == c["text"]
        assert o["theme.primaryColor"] == c["accent"]


def test_config_file_matches_tokens():
    assert (ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8") == theme.config_toml()


def test_config_serves_fonts_locally_and_sends_no_usage_stats():
    text = theme.config_toml()
    assert "enableStaticServing = true" in text and "gatherUsageStats = false" in text
    assert "googleapis" not in text and "http" not in text
    assert "googleapis" not in Path(theme.__file__).read_text(encoding="utf-8")


def test_every_font_file_exists_with_licence():
    for _family, file_name, _w, _r in tokens.FONT_FACES:
        assert (ROOT / "static" / "fonts" / file_name).is_file(), file_name
    assert "Open Font License" in (ROOT / "static" / "fonts" / "OFL.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize("name,key", [("Person", "Person"), ("River or hydrological feature", "River"),
                                      ("Village", "Place"), ("Hamlet", "Place"), ("Fish", "Animal"),
                                      ("Fruit", "Plant"), ("Plant", "Plant"), ("Tree", "Plant"), ("পাখি", "Animal"), ("Profession", "Person"),
                                      ("Something new", "Other")])
def test_category_key(name, key):
    assert tokens.category_key(name) == key


def test_brand_files_and_canonical_spelling():
    for f in ["anvaya-seal-light.svg", "anvaya-seal-dark.svg", "anvaya-logo-light.svg",
              "anvaya-logo-dark.svg", "anvaya-favicon.svg", "anvaya-favicon.png"]:
        assert (ROOT / "static" / "brand" / f).is_file(), f
    canonical = "অন্বয়"          # অ ন ্ ব য ়
    assert unicodedata.normalize("NFC", canonical) == canonical
    logo = (ROOT / "static" / "brand" / "anvaya-logo-light.svg").read_text(encoding="utf-8")
    assert canonical in logo
    # the single-character য় (U+09DF) never appears in the app's own text
    for path in [ROOT / "app.py", *(ROOT / "ui").glob("*.py"), *(ROOT / "static" / "brand").glob("*.svg")]:
        assert "য়" not in path.read_text(encoding="utf-8"), path.name
