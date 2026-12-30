"""Interface language: complete dictionaries, approved terms, fallbacks, and every page in Bengali."""
import json
import re
import unicodedata
from pathlib import Path

import pytest

from utils import i18n

ROOT = Path(__file__).resolve().parent.parent
EN, BN = i18n.catalogue("en"), i18n.catalogue("bn")


def test_both_languages_have_the_same_keys_and_no_empty_text():
    assert set(EN) == set(BN)
    for lang, cat in (("en", EN), ("bn", BN)):
        for key, value in cat.items():
            assert value.strip(), f"{lang}:{key} is empty"


def test_placeholders_match():
    for key in EN:
        assert set(re.findall(r"\{(\w+)\}", EN[key])) == set(re.findall(r"\{(\w+)\}", BN[key])), key


def test_approved_terminology():
    terms = i18n.terminology()
    assert terms["entity"]["bn"] == "উপাদান"
    assert terms["candidate"]["bn"] == "সম্ভাব্য উপাদান"
    assert terms["export"]["bn"] == "রপ্তানি"
    assert terms["reject"]["bn"] == "নাকচ" and terms["cancel"]["bn"] == "বাতিল"
    assert terms["review"]["bn"] == "পর্যালোচনা" and terms["verification"]["bn"] == "যাচাই"
    assert terms["trash"]["bn"] == "ট্র্যাশ" and terms["reader"]["bn"] == "পাঠ"
    assert terms["property"]["bn"] == "ধর্ম" and terms["citation"]["bn"] == "তথ্যসূত্র"
    assert BN["common.reject"] == "নাকচ" and BN["common.cancel"] == "বাতিল" and BN["common.export"] == "রপ্তানি"
    assert BN["page.review.title"] == "সম্ভাব্য উপাদান পর্যালোচনা" and BN["nav.entities"] == "উপাদান তালিকা"
    assert EN["nav.review"] == "Candidate Review"


def test_forbidden_words_and_brand_spelling():
    texts = list(BN.values()) + [v["bn"] for v in i18n.terminology().values()]
    for text in texts:
        assert "প্রেরণ" not in text, text          # Export is never প্রেরণ
        assert "পদার্থ" not in text and "সত্তা" not in text, text  # Entity is উপাদান
        assert "য়" not in text, text             # য় always as য + nukta
        assert unicodedata.normalize("NFC", text) == text, text
    assert BN["brand.name"] == "অন্বয়" and EN["brand.name"] == "ANVAYA"
    assert not BN["brand.tagline"].endswith("।") and not EN["brand.tagline"].endswith(".")


def test_fallback_and_formatting():
    assert i18n.t("footer.version", "bn", version="1.0.0") == "সংস্করণ 1.0.0"
    assert i18n.t("no.such.key", "bn") == "no.such.key"
    assert "bn:no.such.key" in i18n.MISSING
    assert i18n.alt("nav.reader", "en") == "পাঠ"


def test_term_first_use_and_numbers(monkeypatch):
    session = {"language": "en", "bilingual_terms": True}
    monkeypatch.setattr(i18n, "_session", lambda: session)
    i18n.new_run()
    assert i18n.term("entity") == "Entity (উপাদান)"
    assert i18n.term("entity") == "Entity"
    session["language"] = "bn"
    i18n.new_run()
    assert i18n.term("entity") == "উপাদান (Entity)"
    session["bilingual_terms"] = False
    i18n.new_run()
    assert i18n.term("candidate") == "সম্ভাব্য উপাদান"
    assert i18n.num(1090, "bn") == "১০৯০" and i18n.num(1090, "bn", prose=False) == "1,090" and i18n.num(1090, "en") == "1,090"


def test_every_key_used_in_code_exists():
    used = set()
    for path in [ROOT / "app.py", *(ROOT / "ui").glob("*.py")]:
        text = path.read_text(encoding="utf-8")
        used |= set(re.findall(r"""\b(?:i18n\.t|_t|t|i18n\.alt)\(\s*["']([a-z_]+(?:\.[A-Za-z_ -]+)+)["']""", text))
        used |= {f"page.{k}.title" for k in re.findall(r"""page_header\(\s*["']([a-z_]+)["']\s*\)""", text)}
    assert used, "no keys found"
    missing = sorted(k for k in used if k not in EN)
    assert not missing, missing


WRAPPER = '''
import sys, pathlib, streamlit as st
sys.path.insert(0, r"{root}")
from database import db
db.DB_PATH = pathlib.Path(r"{db}")
_pages = []
st.Page = lambda fn, title=None, **kw: _pages.append((title, fn))
class _Nav:
    def run(self):
        dict(_pages)[st.session_state["_smoke_page"]]()
st.navigation = lambda *a, **k: _Nav()
exec(compile(open(r"{app}", encoding="utf-8").read(), "app.py", "exec"))
'''

PAGE_KEYS = ["search", "workbench", "arguments", "dashboard", "projects", "documents", "reader", "text_analysis", "network", "spatial",
             "manual_annotation", "review", "entities", "relationships", "taxonomy", "lexicon", "trash",
             "export", "settings", "help"]


@pytest.fixture(scope="module")
def empty_db(tmp_path_factory):
    from database import db
    path = tmp_path_factory.mktemp("i18n") / "i.db"
    db.init_db(path)
    return path


@pytest.mark.parametrize("key", PAGE_KEYS)
def test_every_page_opens_in_bengali_with_bengali_menu_and_heading(key, empty_db):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_string(WRAPPER.format(root=ROOT, db=empty_db, app=ROOT / "app.py"), default_timeout=90)
    at.session_state["language"] = "bn"
    at.session_state["_settings_loaded"] = True
    at.session_state["_smoke_page"] = BN[f"nav.{key}"]       # the menu itself is in Bengali
    at.run()
    assert not at.exception, at.exception
    page_html = " ".join(m.value for m in at.markdown)
    assert BN[f"page.{key}.title"] in page_html
    assert BN["footer.credit"] in page_html
