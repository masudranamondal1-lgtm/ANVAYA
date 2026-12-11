"""Network (mentioned together / recorded relationships) and the export checks."""
import json
from pathlib import Path

import networkx as nx
import pytest

from database import db, entity_ops as ops
from modules import export_checks, exporter, network, parser

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def world(tmp_path):
    path = tmp_path / "textencode.db"
    db.init_db(path)
    src = "# নদী\n\nরাম আর শ্যাম ইছামতী পার হল।\n\nরাম আর শ্যাম বনগাঁ গেল।\n\nযদু একা।\n"
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="নদী", original_filename="n.md", source_text=src, passages=parser.parse_markdown(src), corpus_id=1)
        prof = db.get_profiles(c)[0]["profile_id"]
        cats = {r["name"]: r["category_id"] for r in db.get_categories(c, prof)}
        ids = {n: ops.create_entity(c, prof, n, cats[k]) for n, k in
               (("রাম", "Person"), ("শ্যাম", "Person"), ("যদু", "Person"), ("ইছামতী", "River or hydrological feature"), ("বনগাঁ", "Place"))}
        for p in db.get_passages(c, doc):
            if p["passage_type"] != "paragraph":
                continue
            for name, eid in ids.items():
                text = p["plain_text"]
                if name in text:
                    i = text.index(name)
                    db.save_mention(c, entity_id=eid, doc_id=doc, passage_id=p["passage_id"], surface_form=name, char_start=i, char_end=i + len(name))
    return path, doc, prof, ids


def test_together_counts_shared_passages(world):
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        nodes, edges = network.build(c, [doc], "together")
    by_pair = {frozenset((e["source"], e["target"])): e["weight"] for e in edges}
    assert by_pair[frozenset((ids["রাম"], ids["শ্যাম"]))] == 2
    assert by_pair[frozenset((ids["রাম"], ids["ইছামতী"]))] == 1
    assert not any(ids["যদু"] in pair for pair in by_pair)          # alone in its passage
    assert nodes[ids["রাম"]]["mentions"] == 2


def test_deleted_entities_and_mentions_are_left_out(world):
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        c.execute("UPDATE entities SET deleted_at = '2026-01-01' WHERE entity_id = ?", (ids["শ্যাম"],))
        nodes, edges = network.build(c, [doc], "together")
    assert ids["শ্যাম"] not in nodes and all(ids["শ্যাম"] not in (e["source"], e["target"]) for e in edges)


def test_filters(world):
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        nodes, edges = network.build(c, [doc], "together")
    n, e = network.filter_graph(nodes, edges, min_weight=2)
    assert set(n) == {ids["রাম"], ids["শ্যাম"]} and len(e) == 1
    n, e = network.filter_graph(nodes, edges, categories={"Person"})
    assert set(n) == {ids["রাম"], ids["শ্যাম"]}                       # যদু has no link, so it is not drawn
    n, e = network.filter_graph(nodes, edges, focus=ids["ইছামতী"])
    assert set(n) == {ids["ইছামতী"], ids["রাম"], ids["শ্যাম"]}
    n, e = network.filter_graph(nodes, edges, limit=2)
    assert set(n) == {ids["রাম"], ids["শ্যাম"]}
    links = network.neighbours(ids["রাম"], nodes, edges)
    assert links[0]["entity_id"] == ids["শ্যাম"] and links[0]["weight"] == 2


def test_relationship_mode_and_gexf(world):
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        type_id = c.execute("SELECT type_id FROM relationship_types LIMIT 1").fetchone()[0]
        ops.create_relationship(c, ids["রাম"], ids["যদু"], type_id, doc_id=doc) if hasattr(ops, "create_relationship") else \
            db.save_relationship(c, source_entity_id=ids["রাম"], target_entity_id=ids["যদু"], type_id=type_id, doc_id=doc)
        nodes, edges = network.build(c, [doc], "relationships")
    assert len(edges) == 1 and {edges[0]["source"], edges[0]["target"]} == {ids["রাম"], ids["যদু"]}
    G = nx.read_gexf(__import__("io").BytesIO(network.to_gexf(nodes, edges, "relationships")))
    assert G.number_of_edges() == 1
    with db.get_connection(path) as c:
        nodes, edges = network.build(c, [doc], "together")
    G = nx.read_gexf(__import__("io").BytesIO(network.to_gexf(nodes, edges, "together")))
    assert G.nodes[ids["রাম"]]["label"] == "রাম"
    assert max(d["weight"] for *_, d in G.edges(data=True)) == 2
    nodes_csv, edges_csv = network.to_csv(nodes, edges)
    assert nodes_csv.startswith("﻿".encode()) and "রাম".encode() in nodes_csv and b"weight" in edges_csv


def test_dataset_and_offset_checks(world):
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        found = {k: lvl for lvl, k, _ in export_checks.dataset(c)}
        assert found["offsets.ok"] == "ok"
        c.execute("UPDATE mentions SET surface_form = 'ভুল' WHERE entity_id = ?", (ids["যদু"],))
        found = {k: v for _, k, v in export_checks.dataset(c)}
    assert found["offsets.bad"]["count"] == 1


def test_tei_checks(world):
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        xml = exporter.generate_tei_xml(c, doc)
        found = {k: (lvl, v) for lvl, k, v in export_checks.tei_after(xml, c, doc)}
        assert found["tei.well_formed"][0] == "ok" and "tei.not_schema" in found
        assert found["tei.encoded"][1]["encoded"] == found["tei.encoded"][1]["total"] == 7
        assert "tei.skipped" not in found and "tei.dangling" not in found
        assert export_checks.tei_after("<TEI><broken>", c, doc)[0][1] == "tei.not_well_formed"


def test_geojson_check_and_category(world):
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        c.execute("UPDATE entities SET latitude = 23.04, longitude = 88.82 WHERE entity_id = ?", (ids["বনগাঁ"],))
        text = exporter.generate_qgis_geojson(c)
        found = {k: v for _, k, v in export_checks.geojson(c, text)}
    assert json.loads(text)["features"][0]["properties"]["category"] == "Place"
    assert found["geo.counts"]["count"] == 1
    assert found["geo.unlocated"]["count"] == 1                          # the river has no location yet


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


@pytest.mark.parametrize("lang,page", [("en", "Network Analysis"), ("bn", "সম্পর্ক-জাল বিশ্লেষণ"),
                                       ("en", "Export"), ("bn", "রপ্তানি")])
def test_pages_render(world, lang, page):
    from streamlit.testing.v1 import AppTest
    path, doc, prof, ids = world
    at = AppTest.from_string(WRAPPER.format(root=ROOT, db=path, app=ROOT / "app.py", lang=lang, page=page), default_timeout=90)
    at.run()
    assert not at.exception, at.exception
    text = " ".join(m.value for m in at.markdown) + " ".join(c.value for c in at.caption)
    if "Network" in page or "জাল" in page:
        assert at.session_state["net_mode"] == "together"                 # no relationships → the together network
        if lang == "bn":
            assert "একসঙ্গে" in text
    else:
        assert ("TEI" in text) and (lang == "en" or "রপ্তানি" in text or "নথি" in text)


def test_tei_warns_about_mentions_it_could_not_encode(world):
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        m = c.execute("SELECT * FROM mentions WHERE entity_id = ? LIMIT 1", (ids["রাম"],)).fetchone()
        # a second mention overlapping the first cannot be nested in TEI <rs>
        db.save_mention(c, entity_id=ids["শ্যাম"], doc_id=doc, passage_id=m["passage_id"], surface_form="রাম আর",
                        char_start=m["char_start"], char_end=m["char_start"] + 6)
        found = {k: v for _, k, v in export_checks.tei_after(exporter.generate_tei_xml(c, doc), c, doc)}
    assert found["tei.skipped"]["count"] == 1


def test_skipped_mentions_list_matches_the_tei_count(world):
    path, doc, prof, ids = world
    with db.get_connection(path) as c:
        m = c.execute("SELECT * FROM mentions WHERE entity_id = ? LIMIT 1", (ids["রাম"],)).fetchone()
        db.save_mention(c, entity_id=ids["শ্যাম"], doc_id=doc, passage_id=m["passage_id"], surface_form="রাম আর",
                        char_start=m["char_start"], char_end=m["char_start"] + 6)
        skipped = export_checks.skipped_mentions(c, doc)
        found = {k: v for _, k, v in export_checks.tei_after(exporter.generate_tei_xml(c, doc), c, doc)}
    assert len(skipped) == found["tei.skipped"]["count"] == 1
    assert skipped[0]["reason"] == "overlap" and skipped[0]["other"] == "শ্যাম" and skipped[0]["words"] == "রাম"
