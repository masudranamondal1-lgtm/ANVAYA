"""modules/bengali_nlp (the engine the application actually uses via ai_recognizer)."""
from modules import ai_recognizer
from modules.bengali_nlp import extract_candidates

CATS = {"person": 1, "river or hydrological feature": 2, "place": 3, "other": 4}
PASSAGE = {"doc_id": "D1", "passage_id": "P1", "plain_text": "শ্রীমতী কমলা নদীর ধারে ইছামতী গ্রামে থাকেন।"}
KNOWN = [{"canonical_name": "ইছামতী", "category_id": 2, "alt_names": ""}]


def test_every_candidate_offset_points_at_its_surface_form():
    found = extract_candidates([PASSAGE], CATS, KNOWN)
    assert found
    for c in found:
        assert PASSAGE["plain_text"][c["char_start"]:c["char_end"]] == c["surface_form"]


def test_known_entity_is_matched_with_its_category():
    found = {c["surface_form"]: c for c in extract_candidates([PASSAGE], CATS, KNOWN)}
    assert found["ইছামতী"]["suggested_category_id"] == 2


def test_candidates_carry_the_fields_the_database_needs():
    from database import db
    for c in extract_candidates([PASSAGE], CATS, KNOWN):
        for key in ("doc_id", "passage_id", "surface_form", "char_start", "char_end",
                    "suggested_category_id", "confidence_score", "recognition_method",
                    "contextual_evidence", "created_at"):
            assert key in c
        assert 0 <= c["confidence_score"] <= 1


def test_progress_callback_is_called_once_per_passage():
    seen = []
    extract_candidates([PASSAGE], CATS, [], lambda cur, total: seen.append((cur, total)))
    assert seen == [(1, 1)]


def test_app_bridge_returns_the_engine_result():
    bridged = ai_recognizer.recognize_candidates([PASSAGE], CATS, KNOWN)
    direct = extract_candidates([PASSAGE], CATS, KNOWN)
    assert [(c["surface_form"], c["char_start"]) for c in bridged] == [(c["surface_form"], c["char_start"]) for c in direct]


def test_candidates_can_be_saved_and_deduplicated(tmp_path):
    from database import db
    from modules import parser
    path = tmp_path / "c.db"
    db.init_db(path)
    src = "ইছামতী নদী বয়ে যায়।\n"
    with db.get_connection(path) as conn:
        doc = db.save_document(conn, title="t", original_filename="a.md", source_text=src, passages=parser.parse_markdown(src))
        passages = [dict(p) for p in db.get_passages(conn, doc)]
        found = extract_candidates(passages, CATS, KNOWN)
        first = db.bulk_save_candidates(conn, found)
        second = db.bulk_save_candidates(conn, found)
    assert first == len(found) and first > 0
    assert second == 0
