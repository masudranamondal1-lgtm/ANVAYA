"""Stage 8 corrections: annotate once, fix in place, categories, Wikidata rejections, reasoned text edits."""
import pytest

from database import db, entity_ops as ops
from modules import corrections as cx, parser


@pytest.fixture()
def world(tmp_path):
    path = tmp_path / "textencode.db"
    db.init_db(path)
    src = "# নদী\n\nইচ্ছামতী নদী, বনগাঁ শহর। ইচ্ছামতীর তীরে বনগাঁ।\n\nইচ্ছামতী আর বনগাঁ হাট।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="নদী", original_filename="n.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cats = {r["name"]: r["category_id"] for r in db.get_categories(c, prof)}
        paras = [p for p in db.get_passages(c, doc) if p["passage_type"] == "paragraph"]
        river = ops.create_entity(c, prof, "ইচ্ছামতী", cats["River or hydrological feature"])
        town = ops.create_entity(c, prof, "বনগাঁ", cats["Place"])
        p0 = paras[0]["passage_id"]
        db.save_mention(c, entity_id=river, doc_id=doc, passage_id=p0, surface_form="ইচ্ছামতী", char_start=0, char_end=8)
        i = paras[0]["plain_text"].find("বনগাঁ")
        db.save_mention(c, entity_id=town, doc_id=doc, passage_id=p0, surface_form="বনগাঁ", char_start=i, char_end=i + 5)
    return path, doc, prof, cats, river, town, [p["passage_id"] for p in paras]


def _mentions(c, eid):
    return [dict(r) for r in c.execute("""SELECT m.*, p.plain_text FROM mentions m JOIN passages p ON p.passage_id=m.passage_id
                                          WHERE entity_id=? AND deleted_at IS NULL""", (eid,))]


def test_annotate_once_marks_the_rest_and_takes_case_endings(world):
    path, doc, _p, _c, river, _t, _ps = world
    with db.get_connection(path) as c:
        hits = cx.occurrences(c, doc, "ইচ্ছামতী", river)
        assert len(hits) == 2                                  # ইচ্ছামতীর and the second paragraph; the first is annotated
        assert cx.link_occurrences(c, doc, river, "ইচ্ছামতী", hits) == 2
        assert cx.occurrences(c, doc, "ইচ্ছামতী", river) == []
        assert all(m["plain_text"][m["char_start"]:m["char_end"]] == "ইচ্ছামতী" for m in _mentions(c, river))


def test_fix_span_in_place(world):
    path, _d, _p, _c, river, _t, _ps = world
    with db.get_connection(path) as c:
        mid = _mentions(c, river)[0]["mention_id"]
        assert cx.set_mention_span(c, mid, 0, 12) == "ইচ্ছামতী নদী"
        with pytest.raises(ValueError):
            cx.set_mention_span(c, mid, 0, 9)                   # ends with a space


def test_merge_categories_keeps_entities_and_mentions(world):
    path, _d, prof, cats, river, _t, _ps = world
    with db.get_connection(path) as c:
        cx.rename_category(c, cats["Place"], "স্থান")
        with pytest.raises(ValueError):
            cx.rename_category(c, cats["Place"], "Person")
        moved = cx.merge_categories(c, [cats["River or hydrological feature"]], cats["Place"])
        assert moved == 1
        assert c.execute("SELECT category_id FROM entities WHERE entity_id=?", (river,)).fetchone()[0] == cats["Place"]
        assert len(_mentions(c, river)) == 1
        assert not c.execute("SELECT 1 FROM entity_categories WHERE category_id=?", (cats["River or hydrological feature"],)).fetchone()


def test_wikidata_rejection_only_trims_the_local_cache(world):
    from modules import wikidata_lookup
    path = world[0]
    wikidata_lookup.save_cache({"বনগাঁ": {"items": [{"qid": "Q1"}, {"qid": "Q2"}]}, "অন্য": {"items": [{"qid": "Q2"}]}}, path)
    assert cx.reject_wikidata([("বনগাঁ", "Q1")], db_path=path) == 1
    assert [i["qid"] for i in wikidata_lookup.load_cache(path)["বনগাঁ"]["items"]] == ["Q2"]
    assert cx.reject_wikidata([("বনগাঁ", "Q2")], everywhere=True, db_path=path) == 2
    assert wikidata_lookup.load_cache(path)["অন্য"]["items"] == []
    with db.get_connection(path) as c:
        assert not c.execute("SELECT 1 FROM sqlite_master WHERE name='wikidata_rejections'").fetchone()


def test_bulk_correction_moves_annotations_and_undoes(world):
    path, doc, _p, _c, river, town, ps = world
    with db.get_connection(path) as c:
        before = {p: c.execute("SELECT plain_text FROM passages WHERE passage_id=?", (p,)).fetchone()[0] for p in ps}
        hits = cx.find_word(c, "ইচ্ছামতী", doc_id=doc)
        assert len(hits) == 3
        with pytest.raises(ValueError):
            cx.replace_all(c, hits, "ইচ্ছামতী", "ইছামতী", kind="ocr", reason="  ")
        batch, done, problems = cx.replace_all(c, hits, "ইচ্ছামতী", "ইছামতী", kind="ocr", reason="OCR misreading; printed ইছামতী")
        assert done == 3 and not problems
        for m in _mentions(c, river) + _mentions(c, town):
            assert m["plain_text"][m["char_start"]:m["char_end"]] == m["surface_form"]
        assert _mentions(c, river)[0]["surface_form"] == "ইছামতী"
        assert "ইচ্ছামতী" not in "".join(r[0] for r in c.execute("SELECT plain_text FROM passages"))
        assert c.execute("SELECT COUNT(*) FROM passage_search WHERE passage_search MATCH ?", ('"ইছামতী"',)).fetchone()[0] >= 1
        assert cx.undo_batch(c, batch) == 3
        after = {p: c.execute("SELECT plain_text FROM passages WHERE passage_id=?", (p,)).fetchone()[0] for p in ps}
        assert after == before
        assert _mentions(c, river)[0]["surface_form"] == "ইচ্ছামতী"
        assert cx.redo_batch(c, batch) == 3
        assert len(cx.edits(c, doc)) == 3


def test_paragraph_edit_is_one_minimal_change_and_comments_follow(world):
    path, _d, _p, _c, _r, town, ps = world
    with db.get_connection(path) as c:
        text = c.execute("SELECT plain_text FROM passages WHERE passage_id=?", (ps[0],)).fetchone()[0]
        i = text.find("ইচ্ছামতীর")
        cid = cx.add_comment(c, ps[0], i, i + 9, "the bank, not the river", "reading")
        eid = cx.edit_passage(c, ps[0], text.replace("নদী,", "নদী —"), kind="emend", reason="punctuation of the 1920 edition")
        row = c.execute("SELECT * FROM text_edits WHERE edit_id=?", (eid,)).fetchone()
        assert (row["old_text"], row["new_text"]) == (",", " —")
        com = [x for x in cx.comments(c) if x["comment_id"] == cid][0]
        new = c.execute("SELECT plain_text FROM passages WHERE passage_id=?", (ps[0],)).fetchone()[0]
        assert new[com["char_start"]:com["char_end"]] == "ইচ্ছামতীর"
        m = _mentions(c, town)[0]
        assert new[m["char_start"]:m["char_end"]] == "বনগাঁ"
        cx.undo_edit(c, eid)
        with pytest.raises(ValueError):
            cx.undo_edit(c, eid)
        cx.delete_comment(c, cid)
        assert cx.comments(c) == []


def test_an_edit_cutting_across_an_annotation_is_refused(world):
    path, _d, _p, _c, _r, _t, ps = world
    with db.get_connection(path) as c:
        with pytest.raises(ValueError):
            cx.edit_text(c, ps[0], 6, "তী নদী", "তি নদি", kind="typo", reason="x")


def test_annotating_a_span_whose_annotation_was_deleted_restores_it(world):
    path, doc, _p, _c, river, _t, ps = world
    with db.get_connection(path) as c:
        mid = _mentions(c, river)[0]["mention_id"]
        ops.trash_mention(c, mid)
        again = db.save_mention(c, entity_id=river, doc_id=doc, passage_id=ps[0], surface_form="ইচ্ছামতী", char_start=0, char_end=8)
        assert again == mid and len(_mentions(c, river)) == 1
        assert len(ops.linked_pending(c, doc)) == ops.linked_pending_count(c, doc)


def test_merge_relationship_types_keeps_relationships(world):
    path, doc, prof, _c, river, town, _ps = world
    with db.get_connection(path) as c:
        def make(name):
            return db.save_relationship_type(c, profile_id=prof, group_name="Regression test", name=name,
                                             description=name + " description", directed=1)
        src_a, src_b, target, other = make("Merge source A"), make("Merge source B"), make("Merge target"), make("Unrelated type")
        r1 = db.save_relationship(c, river, town, src_a, "flows by", doc_id=doc, confidence="high", research_assessment="supported")
        r2 = db.save_relationship(c, town, river, src_b, "on the bank of", doc_id=doc, confidence="low")
        r3 = db.save_relationship(c, river, town, other, "unrelated", doc_id=doc)
        before = {r["relationship_id"]: dict(r) for r in c.execute("SELECT * FROM relationships")}

        assert cx.merge_relationship_types(c, [src_a, src_b], target) == 2

        after = {r["relationship_id"]: dict(r) for r in c.execute("SELECT * FROM relationships")}
        assert set(after) == set(before)
        for rid in (r1, r2):
            assert after[rid]["type_id"] == target
            assert {k: v for k, v in after[rid].items() if k != "type_id"} == {k: v for k, v in before[rid].items() if k != "type_id"}
        assert (after[r1]["source_entity_id"], after[r1]["target_entity_id"]) == (river, town)
        assert (after[r2]["source_entity_id"], after[r2]["target_entity_id"]) == (town, river)
        assert after[r3] == before[r3]
        gone = [r[0] for r in c.execute("SELECT type_id FROM relationship_types WHERE type_id IN (?, ?)", (src_a, src_b))]
        assert gone == []
        assert c.execute("SELECT COUNT(*) FROM relationship_types WHERE type_id IN (?, ?)", (target, other)).fetchone()[0] == 2
        assert cx.merge_relationship_types(c, [target], target) == 0
