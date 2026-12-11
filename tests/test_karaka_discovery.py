"""Kāraka-based discovery of personal names (names no dictionary knows)."""
import pytest

from database import db
from modules.bengali_nlp import extract_candidates

CATS = {"person": 1, "plant": 2, "river or hydrological feature": 5, "place": 4, "other": 12}

NOVEL = [
    "বাড়িয়ে ধরা কাগজটা নিয়ে সুজাতা ছিঁড়ে ফেলার কথা ভাবল।",
    "কী মনে করে সুজাতা বলল, 'এখন নদীর সঙ্গে আর জীবনের তুলনা হয় না।'",
    "'আমি জানি না,' বলল মেধা। সুজাতাকে সে কিছু বলল না।",
    "সুজাতার সঙ্গে মেধার দেখা হল। মেধা হাসল।",
    "দেবব্রত-মেধা নদীকে জানতে বেরিয়েছে। সুজাতা ভাবল, কথাটা ঠিক।",
    "সুনীলদা এলেন। সুনীল বলল, আমরা যাব। সুনীল হাসল। কথাটা শুনে সবাই চুপ করল।",
    "আমরা গিয়ে দেখলাম কথা হচ্ছে। এই কথা তার ভালো লাগল। কথাগুলো মনে রইল।",
]
PASSAGES = [{"doc_id": "D", "passage_id": f"P{i}", "plain_text": t} for i, t in enumerate(NOVEL)]


def spans(found, method=None):
    return [(c["passage_id"], c["surface_form"]) for c in found if method is None or c["recognition_method"] == method]


@pytest.fixture(scope="module")
def found():
    out = extract_candidates(PASSAGES, CATS, [])
    for c in out:
        text = next(p["plain_text"] for p in PASSAGES if p["passage_id"] == c["passage_id"])
        assert text[c["char_start"]:c["char_end"]] == c["surface_form"]
    return out


def test_a_name_is_found_everywhere_including_the_sentence_with_no_clue(found):
    k = spans(found, "karaka_person")
    assert ("P0", "সুজাতা") in k            # "…নিয়ে সুজাতা ছিঁড়ে…": nothing local says it is a name
    assert ("P1", "সুজাতা") in k and ("P4", "সুজাতা") in k
    assert ("P3", "মেধা") in k and ("P2", "মেধা") in k   # dialogue tag after the quotation: বলল মেধা


def test_suffixed_forms_are_proposed_without_the_suffix(found):
    assert ("P2", "সুজাতা") in spans(found, "karaka_person")   # সুজাতাকে -> সুজাতা
    assert ("P3", "সুজাতা") in spans(found, "karaka_person")   # সুজাতার -> সুজাতা
    assert ("P3", "মেধা") in spans(found, "karaka_person")     # মেধার
    assert not [s for _, s in spans(found) if s in ("সুজাতাকে", "সুজাতার", "মেধার")]


def test_evidence_text_names_the_karaka_frames(found):
    c = next(c for c in found if c["recognition_method"] == "karaka_person" and c["surface_form"] == "সুজাতা")
    assert "agent of speech/cognition verbs" in c["contextual_evidence"]
    assert c["suggested_category_id"] == 1 and c["confidence_score"] > 0.7


def test_common_nouns_pronouns_participles_and_verbs_are_not_names(found):
    surfaces = {s for _, s in spans(found)}
    for bad in ("কথা", "কথাটা", "আমরা", "আমি", "ভাবল", "বলল", "সবাই", "বাড়িয়ে", "নদীকে", "হল", "গিয়ে", "জানতে"):
        assert bad not in surfaces


def test_short_honorific_forms_need_the_base_name_elsewhere(found):
    assert ("P5", "সুনীলদা") in spans(found)


def test_one_kind_of_evidence_stays_below_the_default_review_threshold():
    one = [{"doc_id": "D", "passage_id": "P0", "plain_text": "বলল আবীর। তারপর বলল আবীর।"}]
    c = [c for c in extract_candidates(one, CATS, []) if c["surface_form"] == "আবীর"]
    assert c and all(x["confidence_score"] <= 0.65 for x in c)


def test_known_entities_are_not_split_out_of_function_words():
    known = [{"canonical_name": "আম", "category_id": 2, "alt_names": ""}, {"canonical_name": "বাড়ি", "category_id": 4, "alt_names": ""}]
    text = "আমরা আম খেলাম। বাড়িয়ে ধরা হাত। বাড়িতে এলাম।"
    got = [c["surface_form"] for c in extract_candidates([{"doc_id": "D", "passage_id": "P", "plain_text": text}], CATS, known)]
    assert got == ["আম", "বাড়ি"]


def test_rejected_surfaces_are_never_proposed_again():
    base = extract_candidates(PASSAGES, CATS, [])
    assert any(c["surface_form"] == "মেধা" for c in base)
    again = extract_candidates(PASSAGES, CATS, [], rejected_surfaces=["মেধা"])
    assert not any(c["surface_form"] == "মেধা" for c in again)


def test_bulk_reject_and_rejected_lookup(tmp_path):
    path = tmp_path / "t.db"
    db.init_db(path)
    from modules import parser
    src = "# T\n\nসুজাতা বলল। সুজাতা হাসল।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="T", original_filename="t.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        passages = db.get_passages(c, doc)
        found = extract_candidates(passages, CATS, [])
        db.bulk_save_candidates(c, found)
        name = next(r["surface_form"] for r in db.get_candidates_paginated(c, doc, 5, 0, 0.0))
        n = db.count_pending_by_surface(c, doc, name)
        assert n >= 2
        assert db.reject_pending_by_surface(c, doc, name) == n
        assert name in db.get_rejected_surfaces(c)
        assert db.count_pending_by_surface(c, doc, name) == 0


def _run(*texts):
    return {c["surface_form"] for c in extract_candidates(
        [{"doc_id": "D", "passage_id": f"P{i}", "plain_text": t} for i, t in enumerate(texts)], CATS, [])}


def test_a_word_that_takes_classifiers_is_a_common_noun_even_if_it_acts_like_an_agent():
    # an invented noun: it "speaks" three times but also appears as ফুচকাটা / ফুচকাগুলো
    assert "ফুচকা" not in _run("ফুচকা বলল। ফুচকা বলল। ফুচকা ভাবল।", "ফুচকাটা পড়ে রইল।")
    assert "ফুচকা" in _run("ফুচকা বলল। ফুচকা বলল। ফুচকা ভাবল।")


def test_participles_before_a_verb_are_not_agents():
    assert "ঝুলে" not in _run("ঝুলে বলল। ঝুলে বলল। ঝুলে ভাবল।")
