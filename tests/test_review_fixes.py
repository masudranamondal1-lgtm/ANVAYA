"""Recognition never re-suggests linked text; old duplicates can be cleared; Wikidata ignores namesake works."""
from database import db, entity_ops as ops
from modules import parser, wikidata_lookup as wl


def _world(tmp_path):
    path = tmp_path / "t.db"
    db.init_db(path)
    src = "# ক\n\nনীলকুঠির সাহেব এল। নীলকুঠি দূরে।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="ক", original_filename="k.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cat = db.get_categories(c, prof)[0]["category_id"]
        para = next(p for p in db.get_passages(c, doc) if p["passage_type"] == "paragraph")
        eid = ops.create_entity(c, prof, "নীলকুঠি", cat)
        db.save_mention(c, entity_id=eid, doc_id=doc, passage_id=para["passage_id"], surface_form="নীলকুঠি", char_start=0, char_end=7)
    return path, doc, para, cat


def _cand(doc, pid, start, end, form, cat):
    return {"doc_id": doc, "passage_id": pid, "surface_form": form, "char_start": start, "char_end": end, "suggested_category_id": cat,
            "confidence_score": 0.9, "recognition_method": "dictionary", "contextual_evidence": "", "created_at": db.utc_now()}


def test_linked_text_is_not_suggested_again(tmp_path):
    path, doc, para, cat = _world(tmp_path)
    second = para["plain_text"].index("নীলকুঠি দূরে")
    with db.get_connection(path) as c:
        n = db.bulk_save_candidates(c, [_cand(doc, para["passage_id"], 0, 8, "নীলকুঠির", cat),          # overlaps the mention
                                        _cand(doc, para["passage_id"], second, second + 7, "নীলকুঠি", cat)])  # new occurrence
        rows = c.execute("SELECT char_start FROM entity_candidates").fetchall()
    assert n == 1 and [r[0] for r in rows] == [second]


def test_old_duplicates_are_counted_and_cleared(tmp_path):
    path, doc, para, cat = _world(tmp_path)
    second = para["plain_text"].index("নীলকুঠি দূরে")
    with db.get_connection(path) as c:
        c.execute("INSERT INTO entity_candidates (doc_id, passage_id, surface_form, char_start, char_end, review_status, created_at) "
                  "VALUES (?, ?, 'নীলকুঠির', 0, 8, 'pending', ?), (?, ?, 'নীলকুঠি', ?, ?, 'pending', ?), (?, ?, 'নীলকুঠি', 0, 7, 'accepted', ?)",
                  (doc, para["passage_id"], db.utc_now(), doc, para["passage_id"], second, second + 7, db.utc_now(), doc, para["passage_id"], db.utc_now()))
        assert ops.linked_pending_count(c, doc) == 1
        assert ops.clear_linked_pending(c, doc) == 1
        left = c.execute("SELECT review_status, char_start FROM entity_candidates ORDER BY candidate_id").fetchall()
        mentions = c.execute("SELECT COUNT(*) FROM mentions WHERE deleted_at IS NULL").fetchone()[0]
    assert [tuple(r) for r in left] == [("pending", second), ("accepted", 0)] and mentions == 1


def test_namesake_works_are_not_matches():
    entry = {"items": [
        {"qid": "Q133653826", "label_bn": "নীলকুঠি", "description": "literary work", "types": ["literary work"], "category_key": "Cultural"},
        {"qid": "Q133459149", "label_bn": "নীলকুঠি", "description": "a book written by Jatindranath Pal", "types": ["book"]},
        {"qid": "Q2", "label_bn": "নীলকুঠি", "description": "village in West Bengal", "types": ["village"]}]}
    useful = wl.useful_items(entry)
    assert [i["qid"] for i in useful] == ["Q2"] and useful[0]["category_key"] == "Place"
    assert wl.useful_items({"items": entry["items"][:2]}) == []
    assert wl.useful_items(None) == []
