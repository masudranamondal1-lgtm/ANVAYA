"""Bulk import of entities, relationships and places, linked to a document."""
import io
import pytest
from database import db
from modules import bulk_import as bi, parser


@pytest.fixture()
def world(tmp_path):
    path = tmp_path / "textencode.db"
    db.init_db(path)
    src = "# নদী\n\nইচ্ছামতী নদী বনগাঁ শহরের পাশে। ইছামতীর তীরে বনগাঁ।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="নদী", original_filename="n.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cats = [r["name"] for r in db.get_categories(c, prof)]
    return path, doc, prof, cats


def _tables(cats, place="Place"):
    return {"entities": [{"name": "ইছামতী", "category": cats[0], "aliases": "ইচ্ছামতী; ইছামতীর", "description": "a river", "wikidata_id": "Q42"},
                         {"name": "বনগাঁ", "category": place, "aliases": "", "description": "", "wikidata_id": ""}],
            "relationships": [{"source": "ইছামতী", "type": "flows through", "target": "বনগাঁ", "description": "", "confidence": "medium"}],
            "places": [{"name": "বনগাঁ", "latitude": "23.04", "longitude": "88.83", "note": "centre"}]}


def test_plan_reports_problems_and_apply_links_everything(world):
    path, doc, prof, cats = world
    place = next(c for c in cats if c.lower() == "place")
    bad = _tables(cats, place)
    bad["entities"].append({"name": "X", "category": "", "aliases": "", "description": "", "wikidata_id": ""})
    bad["relationships"].append({"source": "ইছামতী", "type": "t", "target": "Nobody", "description": "", "confidence": ""})
    bad["places"].append({"name": "বনগাঁ", "latitude": "99", "longitude": "1", "note": ""})
    with db.get_connection(path) as c:
        pl = bi.plan(c, prof, bad, [doc])
        assert len(pl["problems"]) == 3 and len(pl["entities"]) == 2 and len(pl["relationships"]) == 1
        assert pl["links"]["ইছামতী"] >= 1
        assert c.execute("SELECT COUNT(*) FROM entities").fetchone()[0] == 0          # planning writes nothing
    with db.get_connection(path) as c:
        pl = bi.plan(c, prof, _tables(cats, place), [doc])
        done = bi.apply(c, prof, pl, [doc])
        assert done["entities"] == 2 and done["relationships"] == 1 and done["places"] == 1 and done["types"] == 1
        assert done["links"] == 4                                                      # two spellings of the river, two of the town
        for m in c.execute("SELECT m.*, p.plain_text FROM mentions m JOIN passages p ON p.passage_id=m.passage_id"):
            assert m["plain_text"][m["char_start"]:m["char_end"]] == m["surface_form"]
        row = c.execute("SELECT latitude, longitude FROM entities WHERE canonical_name='বনগাঁ'").fetchone()
        assert (row[0], row[1]) == (23.04, 88.83)
        assert c.execute("SELECT COUNT(*) FROM entity_geometries").fetchone()[0] == 1
        # a second import adds nothing
        pl2 = bi.plan(c, prof, _tables(cats, place), [doc])
        assert all(e["action"] == "exists" for e in pl2["entities"]) and pl2["relationships"][0]["action"] == "exists"
        assert bi.apply(c, prof, pl2, [doc])["links"] == 0


def test_workbook_round_trip_and_csv(world):
    path, doc, prof, cats = world
    place = next(c for c in cats if c.lower() == "place")
    with db.get_connection(path) as c:
        t = bi.read_tables([("template.xlsx", bi.export_workbook(c, prof, template=True))])[0]
        assert len(t["entities"]) == 2 and len(t["relationships"]) == 1 and len(t["places"]) == 1
        bi.apply(c, prof, bi.plan(c, prof, _tables(cats, place), [doc]), [doc])
        back = bi.read_tables([("out.xlsx", bi.export_workbook(c, prof))])[0]
        assert {e["name"] for e in back["entities"]} == {"ইছামতী", "বনগাঁ"} and back["relationships"][0]["type"] == "flows through"
    tables, notes = bi.read_tables([("people.csv", "name,category\nএকজন,Person\n".encode()), ("x.pdf", b"")])
    assert tables["entities"][0]["name"] == "একজন" and notes


def test_wikidata_confirms_and_categorises_rule_based_suggestions(world, monkeypatch):
    from modules import wikidata_lookup as wl
    path, doc, prof, cats = world
    with db.get_connection(path) as c:
        categories = db.get_categories(c, prof)
        from ui import tokens
        place = next(x["category_id"] for x in categories if tokens.category_key(x["name"]) == "Place")
        para = [p for p in db.get_passages(c, doc) if p["passage_type"] == "paragraph"][0]["passage_id"]
        for form, cat in (("বনগাঁ", place), ("অজানা", None)):
            c.execute("""INSERT INTO entity_candidates (doc_id, passage_id, surface_form, char_start, char_end, suggested_category_id,
                         confidence_score, recognition_method, review_status, created_at) VALUES (?, ?, ?, 0, 1, ?, 0.6, 'rules', 'pending', 'now')""",
                      (doc, para, form, cat))
        monkeypatch.setattr(wl, "cached", lambda words, db_path=None: {w: {"items": [{"qid": "Q1", "category_key": "Place"}]} for w in words})
        monkeypatch.setattr(wl, "useful_items", lambda entry: entry["items"])
        got = wl.enrich_candidates(c, doc, categories)
        assert got == {"confirmed": 1, "categorised": 1}
        rows = {r["surface_form"]: dict(r) for r in c.execute("SELECT * FROM entity_candidates")}
        assert rows["বনগাঁ"]["confidence_score"] == pytest.approx(0.75) and "Wikidata" in rows["বনগাঁ"]["recognition_method"]
        assert rows["অজানা"]["suggested_category_id"] == place and rows["অজানা"]["review_status"] == "pending"


def test_import_is_recorded_for_review_and_can_be_relinked(tmp_path):
    from database import db
    path = tmp_path / "r.db"
    db.init_db(path)
    src = "# নদী\n\nইছামতী বনগাঁ পাশে।\n"
    from modules import parser
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="n", original_filename="n.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cat = db.get_categories(c, prof)[0]["name"]
        tables = {"entities": [{"name": "ইছামতী", "category": cat}, {"name": "অন্যনাম", "category": cat}], "relationships": [], "places": []}
        done = bi.apply(c, prof, bi.plan(c, prof, tables, [doc]), [doc])
        b = bi.batches(c)[0]
        assert b["batch"] == done["batch"] and len(b["entities"]) == 2
        rows = {r["name"]: r for r in bi.review_rows(c, b)}
        assert rows["ইছামতী"]["marks"] == 1 and rows["অন্যনাম"]["marks"] == 0
        assert bi.relink(c, b) == 0


def test_other_column_names_numeric_confidence_and_new_categories(tmp_path):
    from database import db
    from modules import parser
    path = tmp_path / "s.db"
    db.init_db(path)
    src = "# ক\n\nইছামতী বনগাঁ পাশে।\n"
    files = [("ichhamati_entities.csv", "Entity,Kind,Alternative Names\nইছামতী,নদী-শ্রেণি,\nবনগাঁ,শহর,\n".encode()),
             ("ichhamati_relationships.csv", "From,Relation,To,Certainty\nইছামতী,flows past,বনগাঁ,0.9\n".encode()),
             ("ichhamati_places.csv", "Name,Lat,Lon\nবনগাঁ,23.19,88.83\n".encode())]
    tables, notes = bi.read_tables(files)
    assert len(tables["entities"]) == 2 and tables["relationships"][0]["confidence"] == "high" and tables["places"][0]["latitude"] == "23.19"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="n", original_filename="n.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        pl = bi.plan(c, prof, tables, [doc])
        assert not pl["problems"] and set(pl["new_categories"]) == {"নদী-শ্রেণি", "শহর"}
        done = bi.apply(c, prof, pl, [doc])
        assert done["entities"] == 2 and done["relationships"] == 1 and done["places"] == 1 and done["categories"] == 2 and done["links"] == 2


def test_a_name_is_not_found_inside_other_words(tmp_path):
    from database import db
    from modules import corrections as cx, parser
    path = tmp_path / "m.db"
    db.init_db(path)
    src = "# ক\\n\\nআমি আমার আমের আমকে আম।\\n".replace("\\n", "\n")
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="n", original_filename="n.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cat = db.get_categories(c, prof)[0]["name"]
        done = bi.apply(c, prof, bi.plan(c, prof, {"entities": [{"name": "আম", "category": cat}], "relationships": [], "places": []}, [doc]), [doc])
        assert done["links"] == 3                                    # আমের, আমকে, আম - not আমি, আমার
        assert cx.partial_marks(c) == []
        eid = db.get_entities(c, prof)[0]["entity_id"]
        p0 = db.get_passages(c, doc)[-1]["passage_id"]
        db.save_mention(c, entity_id=eid, doc_id=doc, passage_id=p0, surface_form="আম", char_start=0, char_end=2)     # a wrong mark, as before
        bad = cx.partial_marks(c)
        assert len(bad) == 1 and bad[0]["word"] == "আমি"
        cx.remove_marks(c, [bad[0]["mention_id"]])
        assert cx.partial_marks(c) == []
