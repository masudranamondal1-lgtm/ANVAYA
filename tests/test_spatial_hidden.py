"""Why a place is missing from the map, and bringing it back."""
from database import db, entity_ops as ops, taxonomy_packs
from modules import parser
from ui import spatial_view as sv


def test_hidden_places_give_reasons_and_include_ids_bring_them_back(tmp_path):
    path = tmp_path / "s.db"
    db.init_db(path)
    src = "# ক\n\nইছামতী বনগাঁ পাশে।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="n", original_filename="n.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cats = {x["name"]: x["category_id"] for x in db.get_categories(c, prof)}
        from modules import spatial
        river = next(v for k, v in cats.items() if spatial.is_place(k))
        person = next(v for k, v in cats.items() if not spatial.is_place(k))
        a = ops.create_entity(c, prof, "ইছামতী", river)                      # a river with no marks
        b = ops.create_entity(c, prof, "বনগাঁ", person)                      # located, but the wrong category
        c.execute("UPDATE entities SET latitude=23.0, longitude=88.8 WHERE entity_id=?", (b,))
        t = ops.create_entity(c, prof, "ত্র্যাশ", river)
        c.execute("UPDATE entities SET latitude=23.1, longitude=88.9 WHERE entity_id=?", (t,))
        ops.trash_entities(c, [t])
        assert sv.place_rows(c, prof, [doc]) == []
        why = {r["entity_id"]: r["why"] for r in sv.hidden_places(c, prof, [doc], set())}
        assert why == {a: "no_marks", b: "category", t: "trash"}
        assert [r["entity_id"] for r in sv.place_rows(c, prof, [doc], {a, b})] == [b, a] or {r["entity_id"] for r in sv.place_rows(c, prof, [doc], {a, b})} == {a, b}
