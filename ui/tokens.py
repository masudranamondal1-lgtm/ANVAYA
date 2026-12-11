"""Design tokens for ANVAYA | অন্বয়.

Every colour, font and spacing value the interface uses is defined here once.
`ui/theme.py` turns these into Streamlit's own theme settings and a small CSS
layer; pages should never hard-code a colour.

Two themes are offered (decision of 11 December 2026):
  - "Warm Ivory"      light, warm paper surfaces
  - "Ink-blue Black"  dark, cool and focused
Contrast of each text/background pair is checked in tests/test_design_tokens.py
against WCAG AA (4.5:1 for text, 3:1 for borders and category dots).
"""
from __future__ import annotations

DEFAULT_THEME = "Warm Ivory"

THEMES: dict[str, dict[str, str]] = {
    "Warm Ivory": {
        "base": "light",
        "bg": "#F5F0E5",            # page surface (warm ivory)
        "card": "#FBF8F1",          # cards, sidebar, table header
        "text": "#2B2A26",
        "muted": "#6B6558",
        "rule": "#D8CFBE",          # thin borders and rules
        "rule_strong": "#A89E8A",
        "accent": "#477354",        # forest green: buttons, focus, selection
        "accent_text": "#3E6649",   # forest green used as text / links
        "accent_soft": "#E3EBDF",   # selected navigation item, success box
        "on_accent": "#FFFFFF",     # text on a filled accent button
        "danger": "#9B3B32",        # muted red for destructive actions
        "danger_soft": "#F3E1DD",
        "oxblood": "#762F3C",       # special sections only
        "sepia": "#7E5E3D",         # special sections only (text-safe shade)
        "ochre": "#D5A34A",         # mention highlight underline
        "highlight": "#F2DFB4",     # mention highlight fill
        "info_soft": "#E4E9EE",
        "info_text": "#33485C",
        "warning_soft": "#F4E6C8",
        "warning_text": "#6A4B12",
    },
    "Ink-blue Black": {
        "base": "dark",
        "bg": "#171E27",
        "card": "#1E2632",
        "text": "#ECE6D8",
        "muted": "#B0AB9E",
        "rule": "#34404F",
        "rule_strong": "#56657A",
        "accent": "#86B592",
        "accent_text": "#86B592",
        "accent_soft": "#26362F",
        "on_accent": "#171E27",
        "danger": "#E08A7E",
        "danger_soft": "#3A2526",
        "oxblood": "#D08591",
        "sepia": "#CBA57A",
        "ochre": "#D5A34A",
        "highlight": "#5A4A26",
        "info_soft": "#22303F",
        "info_text": "#B9CCDD",
        "warning_soft": "#3A3122",
        "warning_text": "#E3C98F",
    },
}

# Older theme names saved by earlier versions map onto the two current themes.
LEGACY_THEME_NAMES = {
    "Classic Light": "Warm Ivory",
    "Eye Comfort": "Warm Ivory",
    "High Contrast": "Warm Ivory",
    "Warm Charcoal": "Ink-blue Black",
    "Dark Research": "Ink-blue Black",
}

# Category colours: one muted hue per built-in category, the same in the
# catalogue, the Reader, the network and the map. (light, dark)
CATEGORY_COLOURS: dict[str, tuple[str, str]] = {
    "Person": ("#762F3C", "#D08591"),
    "Place": ("#477354", "#86B592"),
    "River": ("#3F6C86", "#8DB4CF"),
    "Institution": ("#5B5F8C", "#A3A7D6"),
    "Animal": ("#A0522D", "#E0A07C"),
    "Plant": ("#8B6945", "#CBA57A"),
    "Object": ("#6E6A5E", "#B8B3A6"),
    "Economic": ("#8A6B12", "#D9BC64"),
    "Event": ("#8C4A6B", "#D59BB7"),
    "Cultural": ("#3E7A72", "#86C2BA"),
    "Ecological": ("#5E7F3A", "#A7C981"),
    "Other": ("#7A756A", "#A9A497"),
}

# Words (English and Bengali) that place a category, including ones a
# researcher created, under one of the built-in colours.
_CATEGORY_KEYWORDS = [
    ("River", ("river", "water", "নদী", "খাল", "বিল")),
    ("Person", ("person", "people", "character", "profession", "ব্যক্তি", "চরিত্র", "পেশা")),
    ("Institution", ("institution", "organisation", "organization", "প্রতিষ্ঠান", "সংস্থা")),
    ("Animal", ("animal", "bird", "fish", "insect", "mammal", "reptile", "প্রাণী", "পাখি", "মাছ", "পতঙ্গ")),
    ("Plant", ("plant", "tree", "flower", "fruit", "crop", "উদ্ভিদ", "গাছ", "ফুল", "ফল", "ফসল")),
    ("Economic", ("economic", "trade", "market", "অর্থনৈতিক", "বাণিজ্য", "হাট")),
    ("Event", ("event", "festival", "ঘটনা", "উৎসব")),
    ("Cultural", ("cultural", "practice", "ritual", "religio", "সাংস্কৃতিক", "আচার")),
    ("Ecological", ("ecolog", "environment", "পরিবেশ")),
    ("Object", ("object", "material", "food", "বস্তু", "খাদ্য")),
    ("Place", ("place", "location", "village", "town", "city", "district", "region", "hamlet", "settlement", "country", "ghat",
               "route", "road", "landform", "landscape", "building", "built structure", "forest", "jungle", "স্থান", "গ্রাম", "শহর", "ঘাট", "বন")),
]


def resolve_theme_name(name: str | None) -> str:
    """Return a current theme name for any saved or legacy name."""
    if name in THEMES:
        return name  # type: ignore[return-value]
    return LEGACY_THEME_NAMES.get(name or "", DEFAULT_THEME)


def tokens(name: str | None) -> dict[str, str]:
    return THEMES[resolve_theme_name(name)]


def category_key(category_name: str | None) -> str:
    """Map any category name, built-in or researcher-made, to a colour key."""
    text = (category_name or "").casefold()
    for key, words in _CATEGORY_KEYWORDS:
        if any(word.casefold() in text for word in words):
            return key
    return "Other"


def category_colour(category_name: str | None, theme_name: str | None = None) -> str:
    light, dark = CATEGORY_COLOURS[category_key(category_name)]
    return dark if tokens(theme_name)["base"] == "dark" else light


FONT_BODY = "Inter, 'Noto Serif Bengali', sans-serif"
FONT_HEADING = "'Source Serif 4', 'Tiro Bangla', serif"
FONT_READING = "'Noto Serif Bengali', 'Source Serif 4', serif"
FONT_BENGALI_DISPLAY = "'Tiro Bangla', 'Noto Serif Bengali', serif"
FONT_CODE = "'IBM Plex Mono', monospace"

BENGALI_RANGE = ("U+0951-0952,U+0964-0965,U+0980-09FE,U+1CD0,U+1CD2,U+1CD5-1CD6,U+1CD8,"
                 "U+1CE1,U+1CEA,U+1CED,U+1CF2,U+1CF5-1CF7,U+200C-200D,U+20B9,U+25CC,U+A8F1")
LATIN_RANGE = ("U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,"
               "U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD")

# Font files shipped in static/fonts/ (all SIL Open Font License 1.1).
FONT_FACES = [
    ("Tiro Bangla", "tiro-bangla-bengali-400-normal.woff2", "400", BENGALI_RANGE),
    ("Tiro Bangla", "tiro-bangla-latin-400-normal.woff2", "400", LATIN_RANGE),
    ("Noto Serif Bengali", "noto-serif-bengali-bengali-400-normal.woff2", "400", BENGALI_RANGE),
    ("Noto Serif Bengali", "noto-serif-bengali-bengali-600-normal.woff2", "600", BENGALI_RANGE),
    ("Source Serif 4", "source-serif-4-latin-400-normal.woff2", "400", LATIN_RANGE),
    ("Source Serif 4", "source-serif-4-latin-600-normal.woff2", "600", LATIN_RANGE),
    ("Inter", "inter-latin-400-normal.woff2", "400", LATIN_RANGE),
    ("Inter", "inter-latin-500-normal.woff2", "500", LATIN_RANGE),
    ("Inter", "inter-latin-600-normal.woff2", "600", LATIN_RANGE),
    ("IBM Plex Mono", "ibm-plex-mono-latin-400-normal.woff2", "400", LATIN_RANGE),
]
FONT_URL_PREFIX = "app/static/fonts/"
