"""Chart, map and network images: valid PNG/JPEG, Bengali shaped correctly, and the pages that offer them."""
import io
from pathlib import Path

import pytest

pytest.importorskip("matplotlib")        # the installer installs it; without it the app hides image downloads
from PIL import Image

from database import db, entity_ops as ops
from modules import figures, parser
from ui import text_analysis_page as tap

ROOT = Path(__file__).resolve().parent.parent
COL = {"Person": "#762F3C", "River": "#3F6C86", "Place": "#477354"}


def _img(data: bytes, fmt: str):
    im = Image.open(io.BytesIO(data))
    assert im.format == {"png": "PNG", "jpeg": "JPEG"}[fmt]
    return im


@pytest.mark.parametrize("fmt", ["png", "jpeg"])
@pytest.mark.parametrize("kind", figures.KINDS)
def test_every_chart_kind_renders(kind, fmt):
    rows = [{"label": "ভবানী বাঁড়ুয্যে", "n": 5, "s": "Person", "pos": 10}, {"label": "ইছামতী", "n": 3, "s": "River", "pos": 40},
            {"label": "ভবানী বাঁড়ুয্যে", "n": 2, "s": "River", "pos": 70}]
    if kind in ("barh",):
        chart = figures.Chart(kind, rows[:2], x="n", y="label", colour_field="s", colours=COL, title="শিরোনাম")
    elif kind == "bar":
        chart = figures.Chart(kind, rows[:2], x="label", y="n", title="শিরোনাম")
    elif kind == "stacked_barh":
        chart = figures.Chart(kind, rows, x="n", y="label", colour_field="s", colours=COL)
    elif kind == "stacked_bar":
        chart = figures.Chart(kind, rows, x="label", y="n", colour_field="s", colours=COL)
    elif kind == "heat":
        chart = figures.Chart(kind, [{"a": a, "b": b, "v": i} for i, (a, b) in enumerate((x, y) for x in "ab" for y in "ab")], x="a", y="b", value="v")
    elif kind == "line":
        chart = figures.Chart(kind, [{"s": str(i), "v": i, "w": w} for i in range(1, 4) for w in "ab"], x="s", y="v", colour_field="w")
    elif kind == "scatter":
        chart = figures.Chart(kind, [{"x": i, "y": i * 2, "d": "p"} for i in range(5)], x="x", y="y", colour_field="d")
    else:
        chart = figures.Chart(kind, rows, x="pos", y="label", colour_field="s", colours=COL, x_max=100)
    im = _img(figures.render(chart, fmt), fmt)
    assert im.size[0] >= 1600                                   # print resolution (9 in at 200 dpi)


def test_unknown_kind_and_format_are_refused():
    with pytest.raises(ValueError):
        figures.Chart("pie", [], x="a", y="b")
    with pytest.raises(ValueError):
        figures.render(figures.Chart("bar", [{"a": "x", "b": 1}], x="a", y="b"), "gif")


@pytest.mark.skipif(not figures.shaping_ok(), reason="matplotlib < 3.11 does not shape Bengali")
def test_bengali_spaces_and_vowel_signs_take_width():
    """The failure seen in other renderers: া and ী drawn with no width, spaces between Bengali words lost."""
    plt = figures._setup()
    fig = plt.figure()
    renderer = fig.canvas.get_renderer()
    width = lambda s: fig.text(0, 0, s, fontsize=40).get_window_extent(renderer).width
    assert width("ক খ") > width("কখ") + 5
    assert width("ভবানী") > width("ভবনী") + 5
    assert width("ভবানী বাঁড়ুয্যে") > width("ভবানীবাঁড়ুয্যে") + 5
    plt.close(fig)


def test_chart_font_holds_both_scripts():
    from fontTools.ttLib import TTFont
    for w in ("400", "600"):
        cmap = TTFont(figures.FONT_DIR / f"anvaya-chart-{w}.ttf").getBestCmap()
        assert all(ord(c) in cmap for c in "Aa0 —°কখাীৎঁ্")


def test_map_image_draws_points_lines_and_areas():
    feats = [{"name": "ইছামতী", "colour": "#3F6C86", "mentions": 30, "geometry": {"type": "LineString", "coordinates": [[88.95, 22.4], [88.8, 23.2]]}},
             {"name": "বনগাঁ", "colour": "#477354", "mentions": 12, "geometry": {"type": "Polygon", "coordinates": [[[88.78, 23.0], [88.86, 23.0], [88.86, 23.08], [88.78, 23.0]]]}},
             {"name": "চরপাড়া", "colour": "#477354", "mentions": 5, "geometry": {"type": "Point", "coordinates": [88.6, 22.8]}},
             {"name": "দুই নদী", "colour": "#3F6C86", "mentions": 1, "geometry": {"type": "MultiLineString", "coordinates": [[[88.5, 22.5], [88.6, 22.6]], [[88.7, 22.7], [88.75, 22.8]]]}}]
    for fmt in ("png", "jpeg"):
        _img(figures.map_image(feats, title="স্থান", legend_labels={"নদী": "#3F6C86"}, fmt=fmt), fmt)
    with pytest.raises(ValueError):
        figures.map_image([])


def test_network_image_is_reproducible():
    nodes = {str(i): {"canonical_name": n, "mentions": m} for i, (n, m) in enumerate([("ভবানী", 6), ("তিলু", 4), ("খোকন", 3)])}
    edges = [{"source": "0", "target": "1", "weight": 3}, {"source": "1", "target": "2", "weight": 1}]
    a = figures.network_image(nodes, edges, colours={}, title="জাল")
    b = figures.network_image(nodes, edges, colours={}, title="জাল")
    assert a == b                                               # seeded layout: same network, same picture
    _img(figures.network_image(nodes, edges, colours={}, fmt="jpeg"), "jpeg")


def test_text_position_charts():
    rows = [{"entity_id": "E1", "canonical_name": "রাম", "category_name": "Person", "sequence": s} for s in (1, 2, 9)] + \
           [{"entity_id": "E2", "canonical_name": "রাম", "category_name": "Place", "sequence": 5},
            {"entity_id": "E3", "canonical_name": "যদু", "category_name": "Person", "sequence": 10}]
    chart = tap.dispersion_chart(rows, 10, top=2, categories=None, title="t", subtitle="s")
    assert chart.order[0] == "রাম" and len(chart.order) == 2 and len(set(chart.order)) == 2   # same name kept apart
    assert {r["passage"] for r in chart.rows if r["entity"] == "রাম"} == {1, 2, 9}
    seg = tap.segments_chart(rows, total=10, parts=2, title="t", subtitle="s")
    by = {(r["part"], r["key"]): r["mentions"] for r in seg.rows}
    assert by[(1, "Person")] == 2 and by[(2, "Person")] == 2 and by[(1, "Place")] == 1
    assert sum(r["mentions"] for r in seg.rows) == len(rows)
    occ = tap.occurrences([("A", "নদী আর নদী"), ("B", "কিছু না")], "নদী")
    assert [o["position"] for o in occ] == [0.0, 70.0]


@pytest.fixture()
def world(tmp_path):
    path = tmp_path / "textencode.db"
    db.init_db(path)
    src = "# নদী\n\nরাম আর শ্যাম ইছামতী পার হল।\n\nরাম আর শ্যাম বনগাঁ গেল।\n\nযদু একা ইছামতী দেখল।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="নদী", original_filename="n.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        doc2 = db.save_document(c, title="দ্বিতীয়", original_filename="m.md", source_text="# ক\n\nরাম এল।\n", passages=parser.parse_markdown("# ক\n\nরাম এল।\n"), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cats = {r["name"]: r["category_id"] for r in db.get_categories(c, prof)}
        ids = {n: ops.create_entity(c, prof, n, cats[k]) for n, k in
               (("রাম", "Person"), ("শ্যাম", "Person"), ("যদু", "Person"), ("ইছামতী", "River or hydrological feature"), ("বনগাঁ", "Place"))}
        for d in (doc, doc2):
            for p in db.get_passages(c, d):
                if p["passage_type"] != "paragraph":
                    continue
                for name, eid in ids.items():
                    if name in p["plain_text"]:
                        i = p["plain_text"].index(name)
                        db.save_mention(c, entity_id=eid, doc_id=d, passage_id=p["passage_id"], surface_form=name, char_start=i, char_end=i + len(name))
        c.execute("UPDATE entities SET latitude = 23.04, longitude = 88.82 WHERE entity_id = ?", (ids["বনগাঁ"],))
        c.execute("UPDATE entities SET geometry_json = ?, geometry_type = 'LineString' WHERE entity_id = ?",
                  ('{"type": "LineString", "coordinates": [[88.9, 22.6], [88.8, 22.9]]}', ids["ইছামতী"]))
    return path, doc, ids


WRAPPER = '''
import sys, pathlib, streamlit as st
sys.path.insert(0, r"{root}")
from database import db
db.DB_PATH = pathlib.Path(r"{db}")
st.session_state["_settings_loaded"] = True
st.session_state["language"] = "{lang}"
_pages = []
st.Page = lambda fn, title=None, **kw: _pages.append((title, fn))
class _Nav:
    def run(self):
        dict(_pages)["{page}"]()
st.navigation = lambda *a, **k: _Nav()
exec(compile(open(r"{app}", encoding="utf-8").read(), "app.py", "exec"))
'''

PAGES = {"en": ["Dashboard", "Text Analysis", "Network Analysis", "Spatial Analysis"],
         "bn": ["ড্যাশবোর্ড", "পাঠ বিশ্লেষণ", "সম্পর্ক-জাল বিশ্লেষণ", "স্থানিক বিশ্লেষণ"]}


@pytest.mark.parametrize("lang,index", [(l, i) for l in ("en", "bn") for i in range(4)])
def test_pages_show_charts_with_image_downloads(world, lang, index):
    from streamlit.testing.v1 import AppTest
    path, doc, ids = world
    page = PAGES[lang][index]
    at = AppTest.from_string(WRAPPER.format(root=ROOT, db=path, app=ROOT / "app.py", lang=lang, page=page), default_timeout=90)
    at.run()
    assert not at.exception, at.exception
    assert at.get("vega_lite_chart"), f"no chart on {page}"
    keys = [b.proto.id for b in at.get("download_button")]
    assert any(k.endswith("_png") for k in keys) and any(k.endswith("_jpg") for k in keys), keys


def test_without_matplotlib_the_buttons_are_replaced_by_a_note(world, monkeypatch):
    from streamlit.testing.v1 import AppTest
    path, doc, ids = world
    script = WRAPPER.format(root=ROOT, db=path, app=ROOT / "app.py", lang="en", page="Dashboard").replace(
        "exec(compile", "from modules import figures as _f\n_f.available = lambda: False\nexec(compile", 1)
    original = figures.available
    try:
        at = AppTest.from_string(script, default_timeout=90)
        at.run()
    finally:
        figures.available = original      # the app runs in this process: never leak the patch into other tests
    assert figures.available()
    assert not at.exception
    assert not [b for b in at.get("download_button") if b.proto.id.endswith(("_png", "_jpg"))]
    assert any("matplotlib" in c.value for c in at.caption)
