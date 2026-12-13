"""Digital Humanities charts: data, images, and the Reader page image."""
import pytest

from database import db, entity_ops as ops
from modules import dh_charts as dh, figures, parser

TEXT = "নদী বন নদী ঘর নদী বন ঘর নদীর তীরে বন নদী ঘর বন নদী বন। " * 6


def test_dispersion_and_trend_count_words_with_endings():
    ticks = dh.dispersion([("a", TEXT)], ["নদী"])
    assert ticks and all(0 <= t["position"] <= 100 for t in ticks) and {t["word"] for t in ticks} == {"নদী"}
    assert len(dh.dispersion([("a", TEXT)], ["নদী"], endings=False)) < len(ticks)        # নদীর counted only with endings
    rows = dh.trend([("a", TEXT)], ["নদী", "বন"], segments=6)
    assert len(rows) == 12 and {r["segment"] for r in rows} == {str(i) for i in range(1, 7)}
    assert all(r["per_1000"] >= 0 for r in rows)


def test_style_map_needs_enough_text_and_returns_two_axes():
    pts, (v1, v2) = dh.style_map([("a", TEXT * 8), ("b", "ঘর বন " * 400)], chunk=200, words=20)
    assert len(pts) >= 6 and 0 < v1 <= 1 and 0 <= v2 <= 1 and {p["document"] for p in pts} == {"a", "b"}
    assert dh.style_map([("a", "ছোট")])[0] == []


def test_cooccurrence_counts_entities_in_the_same_paragraph(tmp_path):
    path = tmp_path / "t.db"
    db.init_db(path)
    src = "# নদী\n\nইছামতী বনগাঁ পাশে।\n\nইছামতী একা।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="n", original_filename="n.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cat = db.get_categories(c, prof)[0]["category_id"]
        paras = [p for p in db.get_passages(c, doc) if p["passage_type"] == "paragraph"]
        a, b = ops.create_entity(c, prof, "ইছামতী", cat), ops.create_entity(c, prof, "বনগাঁ", cat)
        db.save_mention(c, entity_id=a, doc_id=doc, passage_id=paras[0]["passage_id"], surface_form="ইছামতী", char_start=0, char_end=6)
        db.save_mention(c, entity_id=b, doc_id=doc, passage_id=paras[0]["passage_id"], surface_form="বনগাঁ", char_start=7, char_end=12)
        db.save_mention(c, entity_id=a, doc_id=doc, passage_id=paras[1]["passage_id"], surface_form="ইছামতী", char_start=0, char_end=6)
        cells, names = dh.cooccurrence(c, [doc], 5)
        assert names[0] == "ইছামতী" and {x["together"] for x in cells if x["a"] != x["b"]} == {1}


@pytest.mark.skipif(not figures.available(), reason="matplotlib missing")
def test_images_are_made():
    png = b"\x89PNG"
    line = figures.Chart("line", [{"s": str(i), "v": i, "w": w} for i in range(1, 5) for w in "ab"], x="s", y="v", colour_field="w")
    heat = figures.Chart("heat", [{"a": a, "b": b, "v": i} for i, (a, b) in enumerate((x, y) for x in "ab" for y in "ab")], x="a", y="b", value="v")
    dots = figures.Chart("scatter", [{"x": i, "y": i * 2, "d": "p"} for i in range(5)], x="x", y="y", colour_field="d")
    for chart in (line, heat, dots):
        assert figures.render(chart, "png", 60).startswith(png) and figures.render(chart, "jpeg", 60)[:2] == b"\xff\xd8"
    assert figures.word_cloud([("নদী", 9), ("বন", 5), ("ঘর", 3)], dpi=60).startswith(png)
    page = figures.page_image([{"passage_id": "P", "passage_type": "paragraph", "plain_text": "নদী বন ঘর " * 30}],
                              {"P": [{"start": 0, "end": 3, "colour": "#3E5C9A"}]}, {"P": "1"}, title="t", subtitle="s", dpi=60)
    assert page.startswith(png)
