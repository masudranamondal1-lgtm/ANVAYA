"""Cleaner candidate recognition and researcher-side span editing (Bengali)."""
from pathlib import Path

import pytest

from database import db
from modules import parser
from modules.bengali_nlp import extract_candidates, span_editor
from modules.bengali_nlp.morphology.suffixes import suffix_splits

APP = Path(__file__).resolve().parent.parent / "app.py"
CATS = {"person": 1, "river or hydrological feature": 2, "place": 3, "plant": 5, "animal": 6, "other": 4}
KNOWN = [{"canonical_name": "ইছামতী", "category_id": 2, "alt_names": ""},
         {"canonical_name": "বাড়ি", "category_id": 3, "alt_names": ""}]


def run(text, known=KNOWN):
    found = extract_candidates([{"doc_id": "D", "passage_id": "P", "plain_text": text}], CATS, known)
    for c in found:  # offset integrity for every candidate
        assert text[c["char_start"]:c["char_end"]] == c["surface_form"]
    return {c["surface_form"]: c for c in found}


# --- false positives seen in real Ichhamati output must be gone --------------------------------
@pytest.mark.parametrize("text", [
    "বললে—দিদি, ঠাকুরজামাইকে দিয়ে যান গে",   # verb + dash + title
    "—মাপ করো দাদা, পারবো না।",              # imperative before title
    "—তুমি খাও দাদা।", "—বোসো দাদা। দিচ্ছি।",
    "—আজ্ঞে মশাই, না।", "—ঠিক সাহেব।", "—হাঁ সাহেব।", "—নাঃ দিদি, কেন",
    "—আমাকে দিদি বলে গেলেন যে।", "—তা জানিনে বাবু।",
    "—আচ্ছা, দিদি গেলি?", "—ও বাবা, দিদি তোমার জামাই",
])
def test_function_words_and_verbs_before_a_title_are_not_names(text):
    assert run(text) == {}


@pytest.mark.parametrize("text", [
    "নিলু বললে-মাছটার কি করবো", "—ও আমীনমশাই, মাছ প্যালাম না", "—বাবু, রাস্তা ছেড়ে মাঠে",
    "দূরের মাঠের পথ ধরলো", "রতিলালের মাছের খাড়ুই", "বাঁওড়ের বিলের ওপারে", "—আপনার জন্যি মাছ এনেচি",
    "চমৎকার কচুর শাক", "—উল্টে কচু গাল লাগলো", "গলায় দেবো ফুলের মালা", "—না গো। সাপ নয়", "এ পাড়ায় ইছামতীতে",
])
def test_compounds_do_not_swallow_verbs_postpositions_adjectives_or_genitive_chains(text):
    spans = [s for s, c in run(text, known=[]).items()]
    assert spans == []


def test_a_fish_before_a_title_is_not_a_person():
    assert all(c["suggested_category_id"] != 1 for c in run("—কই মাছ, দাদা?").values())


# --- real names must survive --------------------------------------------------------------------
@pytest.mark.parametrize("text,expected", [
    ("গ্র্যান্ট সাহেব বললেন", "গ্র্যান্ট"), ("—ও গয়া দিদি—", "গয়া"), ("—অঘোর দাদা কোথায়?", "অঘোর"),
    ("রতিলাল সাহেব এল", "রতিলাল"), ("রামলাল মশাই এলেন", "রামলাল"), ("মজুমদার সাহেব", "মজুমদার"),
])
def test_names_ending_in_ra_or_la_are_kept(text, expected):
    assert expected in run(text)


def test_epithet_and_role_titles_become_phrases_not_single_words():
    assert "ছোট সাহেব" in run("ছোট সাহেব বললে—কি")
    assert "ছোট" not in run("ছোট সাহেব বললে—কি")
    assert "দারোগা মশাই" in run("—না দারোগা মশাই।")
    assert "ম্যাজিস্ট্রেট সাহেব" in run("নতুন ম্যাজিস্ট্রেট সাহেব নীলকুঠি")


def test_dangling_hasanta_is_dropped_so_spelling_variants_merge():
    assert "শিপ্টন" in run("শিপ্টন্ সাহেব ভয়ানক")
    assert "শিপ্টন্" not in run("শিপ্টন্ সাহেব ভয়ানক")


# --- suffix handling ----------------------------------------------------------------------------
def test_known_entity_with_case_suffix_is_suggested_without_the_suffix():
    found = run("ইছামতীর ধারে, বাড়ির মধ্যি")
    assert set(found) == {"ইছামতী", "বাড়ি"}
    assert "genitive" in found["ইছামতী"]["contextual_evidence"]


def test_compound_head_noun_loses_its_case_suffix():
    found = run("চরপাড়া মাঠের দক্ষিণ প্রান্তে")
    assert list(found) == ["চরপাড়া মাঠ"]
    assert found["চরপাড়া মাঠ"]["suggested_category_id"] == 3


def test_multiword_known_entity_is_matched_as_a_phrase():
    known = [{"canonical_name": "রামকানাই কবিরাজ", "category_id": 1, "alt_names": ""}]
    found = run("রামকানাই কবিরাজের মাটির ঘর", known)
    assert list(found) == ["রামকানাই কবিরাজ"]


def test_recurring_form_gains_confidence_and_overlaps_are_resolved():
    text = "গ্র্যান্ট সাহেব এল। গ্র্যান্ট সাহেব গেল।"
    passages = [{"doc_id": "D", "passage_id": f"P{i}", "plain_text": text} for i in range(3)]
    found = extract_candidates(passages, CATS, [])
    assert all(c["confidence_score"] > 0.88 for c in found)
    spans = sorted((c["passage_id"], c["char_start"], c["char_end"]) for c in found)
    assert len(spans) == len(set(spans)) == 6


def test_names_ending_in_ra_are_not_treated_as_genitive():
    assert suffix_splits("অঘোর")[0][1] == "র"  # offered to the researcher ...
    assert "অঘোর" in run("অঘোর দাদা")             # ... but never applied automatically


# --- the researcher's editor ---------------------------------------------------------------------
TEXT = "চরপাড়া মাঠের দক্ষিণ প্রান্তে, 'শিপ্টন্' সাহেব।"


def test_edit_span_strips_a_named_suffix_and_stays_inside_the_source():
    s, e = span_editor.edit_span(TEXT, 0, 14, strip_suffix="ের")
    assert TEXT[s:e] == "চরপাড়া মাঠ"
    s, e = span_editor.edit_span(TEXT, 0, 14, strip_suffix="র")
    assert TEXT[s:e] == "চরপাড়া মাঠে"


def test_edit_span_trims_words_from_either_end_up_to_the_last_one():
    end = TEXT.index(",")
    s, e = span_editor.edit_span(TEXT, 0, end, drop_right_words=1)
    assert TEXT[s:e] == "চরপাড়া মাঠের দক্ষিণ"
    s, e = span_editor.edit_span(TEXT, 0, end, drop_left_words=1, drop_right_words=1)
    assert TEXT[s:e] == "মাঠের দক্ষিণ"
    with pytest.raises(ValueError):
        span_editor.edit_span(TEXT, 0, 13, drop_left_words=1, drop_right_words=1)


def test_edit_span_trims_edge_punctuation_trailing_chars_and_joiner():
    start = TEXT.index("'")
    end = TEXT.index("সাহেব")
    s, e = span_editor.edit_span(TEXT, start, end, drop_dangling_joiner=True)
    assert TEXT[s:e] == "শিপ্টন"
    word = "গ্রামের"
    s, e = span_editor.edit_span(word, 0, len(word), drop_trailing_chars=2)
    assert word[s:e] == "গ্রাম"


def test_edit_span_rejects_wrong_suffix_and_empty_results():
    word = "গ্রামের"
    with pytest.raises(ValueError):
        span_editor.edit_span(word, 0, len(word), strip_suffix="তে")
    with pytest.raises(ValueError):
        span_editor.edit_span(word, 0, len(word), strip_suffix=word)
    with pytest.raises(ValueError):
        span_editor.edit_span(word, 0, len(word), drop_trailing_chars=9)
    with pytest.raises(ValueError):
        span_editor.edit_span(word, 3, 99)


def test_suffix_options_are_listed_longest_first():
    opts = span_editor.last_word_suffix_options("চরপাড়া মাঠের", 0, 13)
    assert [o[0] for o in opts][:2] == ["ের", "র"]


# --- database helpers ---------------------------------------------------------------------------
@pytest.fixture()
def seeded(tmp_path):
    path = tmp_path / "t.db"
    db.init_db(path)
    src = "# শিরোনাম\n\nইছামতীর ধারে গ্র্যান্ট সাহেব বসে ছিলেন।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="T", original_filename="t.md", source_text=src,
                               passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cats = {r["name"].lower(): r["category_id"] for r in db.get_categories(c, prof)}
        passages = db.get_passages(c, doc)
    return path, doc, prof, cats, passages


def test_pending_candidates_can_be_filtered_replaced_and_reviewed_ones_survive(seeded):
    path, doc, prof, cats, passages = seeded
    found = extract_candidates(passages, cats, [])
    assert found
    with db.get_connection(path) as c:
        assert db.bulk_save_candidates(c, found) == len(found)
        assert db.count_candidates(c, doc, 0.99) == 0
        assert db.count_candidates(c, doc) == len(found)
        first = db.get_candidates_paginated(c, doc, 10, 0)[0]
        db.update_candidate_status(c, first["candidate_id"], "rejected")
        assert db.bulk_save_candidates(c, found) == 0   # a rejected span does not come back
        removed = db.clear_pending_candidates(c, doc)
        assert removed == len(found) - 1
        assert c.execute("SELECT COUNT(*) FROM entity_candidates WHERE review_status='rejected'").fetchone()[0] == 1


# --- the review page end to end ---------------------------------------------------------------
WRAPPER = '''
import sys, pathlib, streamlit as st
sys.path.insert(0, r"{root}")
from database import db
db.DB_PATH = pathlib.Path(r"{db}")
_pages = []
st.Page = lambda fn, title=None, **kw: _pages.append((title, fn))
class _Nav:
    def run(self):
        dict(_pages)["AI Candidate Review"]()
st.navigation = lambda *a, **k: _Nav()
exec(compile(open(r"{app}", encoding="utf-8").read(), "app.py", "exec"))
'''


def test_review_page_links_the_edited_span_not_the_suggested_one(seeded):
    from streamlit.testing.v1 import AppTest
    path, doc, prof, cats, passages = seeded
    para = next(p for p in passages if p["passage_type"] == "paragraph")
    text = para["plain_text"]
    start = text.index("ইছামতীর")
    with db.get_connection(path) as c:
        db.bulk_save_candidates(c, [{
            "doc_id": doc, "passage_id": para["passage_id"], "surface_form": "ইছামতীর", "char_start": start,
            "char_end": start + len("ইছামতীর"), "suggested_category_id": cats["river or hydrological feature"],
            "confidence_score": 0.9, "recognition_method": "test", "contextual_evidence": "x", "created_at": db.utc_now()}])
    at = AppTest.from_string(WRAPPER.format(root=APP.parent, db=path, app=APP), default_timeout=90)
    at.session_state["ai_review_view"] = "One by one"
    at.run()
    assert [e.value for e in at.exception] == []
    sfx = next(w for w in at.selectbox if w.label == "Remove a suffix from the last word")
    sfx.select(next(o for o in sfx.options if o.startswith("-র")))
    at.run()
    assert [e.value for e in at.exception] == []
    next(r for r in at.radio if r.label == "Decision").set_value("Create new entity")
    at.run()
    next(b for b in at.button if b.label == "Apply researcher decision").click()
    at.run()
    assert [e.value for e in at.exception] == []
    with db.get_connection(path) as c:
        m = c.execute("SELECT surface_form, char_start, char_end FROM mentions").fetchall()
        assert [(r["surface_form"]) for r in m] == ["ইছামতী"]
        assert text[m[0]["char_start"]:m[0]["char_end"]] == "ইছামতী"
        assert c.execute("SELECT canonical_name FROM entities WHERE canonical_name='ইছামতী'").fetchone()
        assert c.execute("SELECT review_status FROM entity_candidates").fetchone()[0] == "accepted"
