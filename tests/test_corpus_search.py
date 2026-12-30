"""Release 1.4: corpus search and the way back to the passage."""
import pytest

from database import db
from modules import corpus_search as cs, corrections, parser


@pytest.fixture()
def conn(tmp_path):
    path = tmp_path / "s.db"
    db.init_db(path)
    texts = ["# নদী\n\nইছামতীর জল। ইছামতী, নদী।\n\nআমি ইছামতী দেখি।", "আম পাকে। আমার আমের গাছ। River bank and riverside.", "রা\u09dfবাবু এলেন। মহাইছামতী।"]
    with db.get_connection(path) as c:
        for i, t in enumerate(texts):
            db.save_document(c, title=f"বই {i}", original_filename="a.md", source_text=t, passages=parser.parse_markdown(t), corpus_id=1)
        yield c


def test_modes(conn):
    n = lambda q, mode: cs.search(conn, q, mode=mode)["total"]
    assert (n("ইছামতী", "start"), n("ইছামতী", "word"), n("ইছামতী", "anywhere")) == (3, 2, 4)
    assert (n("আম", "word"), n("আম", "start")) == (1, 4)
    assert n("river", "start") == 2 and n("RIVER", "word") == 1
    assert n("রায়", "start") == n("রা\u09dfবাবু এলেন", "word") == 1
    assert n("মতী,", "anywhere") == 1 and n("।", "word") > 0 and n('"', "start") == n(" ", "start") == 0


def test_hits_point_at_the_text_and_pages_do_not_overlap(conn):
    every = cs.search(conn, "ইছামতী", mode="anywhere", limit=None)
    for h in every["hits"]:
        text = conn.execute("SELECT plain_text FROM passages WHERE passage_id=?", (h["passage_id"],)).fetchone()[0]
        assert text[h["start"]:h["end"]] == h["match"] == "ইছামতী"
    pages = [cs.search(conn, "ইছামতী", mode="anywhere", offset=o, limit=3)["hits"] for o in (0, 3)]
    assert pages[0] + pages[1] == every["hits"]
    assert every["documents"][0][2] == 3 and every["passages"] == 3


def test_scope_deleted_documents_and_corrections(conn):
    assert cs.search(conn, "ইছামতী", mode="anywhere", doc_ids=["DOC-003"])["total"] == 1
    assert cs.search(conn, "ইছামতী", doc_ids=[])["total"] == 0
    hits = corrections.find_word(conn, "ইছামতী", doc_id="DOC-001")
    corrections.replace_all(conn, hits, "ইছামতী", "যমুনা", kind="other", reason="x")
    assert cs.search(conn, "যমুনা")["total"] == 3 and cs.search(conn, "ইছামতী")["total"] == 0
    db.soft_delete_document(conn, "DOC-001")
    assert cs.search(conn, "যমুনা")["total"] == 0
