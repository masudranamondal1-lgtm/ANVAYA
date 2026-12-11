"""Interface language for ANVAYA | অন্বয়.

All interface text comes from locales/en.json and locales/bn.json by stable
keys; the approved glossary is locales/terminology.json. Data (texts, entity
names, categories you created) is never translated.

    t("page.review.title")              -> "Candidate Review" / "সম্ভাব্য উপাদান পর্যালোচনা"
    t("footer.version", version="1.0.0")
    term("entity")                      -> "Entity (উপাদান)" the first time on a page, then "Entity"
    num(1090)                           -> "১০৯০" in Bengali prose, "1,090" in English or tables
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

LOCALES = Path(__file__).resolve().parent.parent / "locales"
LANGUAGES = {"en": "English", "bn": "বাংলা"}
DEFAULT_LANGUAGE = "en"
_BENGALI_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")
MISSING: set[str] = set()


@lru_cache(maxsize=None)
def catalogue(lang: str) -> dict[str, str]:
    return json.loads((LOCALES / f"{lang}.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def terminology() -> dict[str, dict[str, str]]:
    return json.loads((LOCALES / "terminology.json").read_text(encoding="utf-8"))


def _session():
    try:
        import streamlit as st
        return st.session_state
    except Exception:  # pragma: no cover - outside Streamlit
        return {}


def current_language() -> str:
    try:
        lang = _session().get("language", DEFAULT_LANGUAGE)
    except Exception:
        lang = DEFAULT_LANGUAGE
    return lang if lang in LANGUAGES else DEFAULT_LANGUAGE


def other_language(lang: str | None = None) -> str:
    return "en" if (lang or current_language()) == "bn" else "bn"


def bilingual_terms() -> bool:
    try:
        return bool(_session().get("bilingual_terms", True))
    except Exception:
        return True


def t(key: str, lang: str | None = None, **values) -> str:
    """The text for a key in the interface language (English if missing)."""
    lang = lang or current_language()
    text = catalogue(lang).get(key)
    if text is None:
        MISSING.add(f"{lang}:{key}")
        text = catalogue(DEFAULT_LANGUAGE).get(key, key)
    if values:
        try:
            text = text.format(**values)
        except (KeyError, IndexError, ValueError):
            pass
    return text


@lru_cache(maxsize=None)
def phrasebook(lang: str) -> dict[str, str]:
    """English interface phrases and their translations (locales/phrases.<lang>.json), gettext-style:
    the English text is the key, so English needs no file and a missing translation falls back to English."""
    path = LOCALES / f"phrases.{lang}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def tr(text: str, lang: str | None = None, **values) -> str:
    """An interface phrase in the interface language. {name} placeholders are filled from values;
    whole numbers get Bengali digits in Bengali."""
    lang = lang or current_language()
    out = text
    if lang != DEFAULT_LANGUAGE:
        out = phrasebook(lang).get(text)
        if out is None:
            MISSING.add(f"{lang}:phrase:{text}")
            out = text
    if values:
        if lang == "bn":
            values = {k: (num(v, lang) if isinstance(v, int) and not isinstance(v, bool) else v) for k, v in values.items()}
        try:
            out = out.format(**values)
        except (KeyError, IndexError, ValueError):
            out = text.format(**values)
    return out


def alt(key: str, lang: str | None = None, **values) -> str:
    """The same text in the other interface language."""
    return t(key, other_language(lang), **values)


def new_run() -> None:
    """Call once at the start of every run: resets first-use tracking."""
    try:
        _session()["_terms_seen"] = set()
    except Exception:
        pass


def term(key: str, lang: str | None = None, first_use: bool = True) -> str:
    """A glossary term; on its first use in a run, followed by the other
    language in brackets when the bilingual setting is on."""
    lang = lang or current_language()
    entry = terminology().get(key)
    if entry is None:
        MISSING.add(f"term:{key}")
        return key
    word = entry.get(lang) or entry["en"]
    if not first_use or not bilingual_terms():
        return word
    try:
        seen = _session().setdefault("_terms_seen", set())
    except Exception:
        seen = set()
    if key in seen:
        return word
    seen.add(key)
    return f"{word} ({entry[other_language(lang)]})"


def num(value, lang: str | None = None, prose: bool = True) -> str:
    """A number: Bengali digits in Bengali prose; English digits in tables,
    statistics and identifiers."""
    lang = lang or current_language()
    text = f"{value:,}" if isinstance(value, int) else str(value)
    if lang == "bn" and prose:
        return text.replace(",", "").translate(_BENGALI_DIGITS) if isinstance(value, int) else text.translate(_BENGALI_DIGITS)
    return text


def category(name: str | None, lang: str | None = None) -> str:
    """A category name in the interface language. Built-in categories are translated;
    categories the researcher created are shown exactly as stored."""
    if not name:
        return "—"
    lang = lang or current_language()
    return catalogue(lang).get(f"category.{name}", name)
