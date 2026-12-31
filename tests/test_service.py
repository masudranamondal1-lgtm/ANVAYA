"""The desktop app's local service: every call works on real data, and only the window can reach it."""
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest
import requests

from database import db
from service import calls

ROOT = Path(__file__).resolve().parent.parent
TEXT = ("# গল্প\n\nগ্রামটি ভাগ করা হয়। মাঝি ইছামতীর জলে নামল।\n\nইছামতী বয়ে যায়। বনগাঁ দূরে।\n\n## দুই\n\nমাঝি আর ইছামতী। বনগাঁয় হাট বসে।\n")


@pytest.fixture()
def go(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "textencode.db")
    db.init_db()
    p = calls.preview_import(TEXT.encode(), "গল্প.md")
    go = lambda name, /, **a: json.loads(json.dumps(calls.REGISTRY[name](**a)))          # through JSON, as the window sees it
    assert p["title"] == "গল্প" and p["grade"] == "good" and p["already"] is None
    assert go("save_import", key=p["key"], title="গল্প", corpus_id=1) == "DOC-001"
    return go


def _place(go, word, nth=0, doc="DOC-001"):
    ps = go("reader_page", doc_id=doc)["passages"]
    found = [(p["id"], m.start(), m.end()) for p in ps for m in re.finditer(word, p["text"])]
    return dict(zip(("passage_id", "start", "end"), found[nth]))


def _cat(go):
    return next(c["id"] for c in go("entities")["categories"] if c["name"] == "Place")


def test_boot_and_settings(go):
    b = go("boot")
    assert b["documents"] == 1 and b["phrases"] and set(b["themes"]) == {"Warm Ivory", "Ink-blue Black"} and b["categories_bn"]["Place"]
    assert go("save_settings", values={"language": "bn", "whg_token": "x", "nonsense": 1})["language"] == "bn"


def test_library_and_import(go):
    assert calls.preview_import(TEXT.encode(), "again.txt")["already"].startswith("DOC-001")
    with pytest.raises(ValueError):
        go("save_import", key="gone", title="x", corpus_id=1)
    pid = go("add_project", name="নদী")
    lib = go("library")
    corpus = next(c["corpus_id"] for c in lib["corpora"] if c["project_id"] == pid)
    go("save_document", doc_id="DOC-001", title="নতুন", author="ক", corpus_id=corpus)
    (d,) = go("library")["documents"]
    assert (d["title"], d["author"], d["corpus_id"], d["passages"]) == ("নতুন", "ক", corpus, 5)
    go("trash_document", doc_id="DOC-001")
    assert go("library")["documents"] == []
    go("trash_document", doc_id="DOC-001", restore=True)


def test_reader_annotation_correction_and_undo(go):
    at = _place(go, "ইছামতী")
    sel = go("selection", doc_id="DOC-001", text="ইছামতীর", **{**at, "end": at["end"] + 1})
    assert [p["text"] for p in sel["parts"]][:2] == ["ইছামতীর", "ইছামতী"] and sel["one_word"]
    also = go("same_name", doc_id="DOC-001", text="ইছামতী", passage_id=at["passage_id"], start=at["start"])
    assert len(also) == 2
    r = go("annotate", doc_id="DOC-001", name="ইছামতী", category={"id": _cat(go)}, also=also, **at)
    assert r["more"] == 2
    page = go("reader_page", doc_id="DOC-001")
    for p in page["passages"]:
        assert "".join(x[0] for x in p["pieces"]) == p["text"] and [x[1] for x in p["pieces"]] == sorted(x[1] for x in p["pieces"])
    mids = [k for k, v in page["marks"].items() if v["kind"] == "entity"]
    assert len(mids) == 3 and page["marks"][mids[0]]["place"]
    go("remove_mention", mention_id=mids[0])
    go("remove_mention", mention_id=mids[0], restore=True)
    m = go("mention", mention_id=mids[0])
    assert m["total"] == 3
    go("comment", text="ইছামতী", body="নদী", **at)
    n = go("find_for_correction", doc_id="DOC-001", text="মাঝি", scope="doc")["total"]
    done = go("correct", doc_id="DOC-001", text="মাঝি", new="নাইয়া", kind="emend", reason="পাঠভেদ", scope="doc", expected=n, **_place(go, "মাঝি"))
    assert done == {"done": 2, "problems": []}
    with pytest.raises(ValueError, match="has changed"):
        go("correct", doc_id="DOC-001", text="মাঝি", new="x", kind="typo", reason="x", passage_id=at["passage_id"], start=22, end=26)
    c = go("corrections", doc_id="DOC-001")
    assert len(c["edits"]) == 2 and len(c["comments"]) == 1
    go("undo_correction", batch_id=c["edits"][0]["batch_id"])
    assert "নাইয়া" not in json.dumps(go("reader_page", doc_id="DOC-001"), ensure_ascii=False)
    assert go("reader_page", doc_id="DOC-001", passage_id="DOC-001-P005")["page"] == 1 and len(go("outline", doc_id="DOC-001")) == 2


def test_workbench(go):
    at = _place(go, "গ্রামটি ভাগ করা হয়।")
    fid = go("mark", doc_id="DOC-001", level="sentence", method_id="verb", category="voice", value="passive", **at)
    assert go("run_rules", method_id="verb", doc_id="DOC-001") > 0
    s = go("suggestions", method_id="verb", doc_ids=["DOC-001"])
    assert s["items"] and s["counts"][0]["category"] == s["category"]
    go("decide", ids=[s["items"][0]["feature_id"]], decision="accepted")
    spec = {"method_id": "verb", "category": "voice", "value": "passive", "doc_ids": ["DOC-001"], "decisions": ["accepted"], "group": "document", "base": "words"}
    r = go("pattern", spec=spec)
    assert r["total"] == 1 and r["hits"][0]["match"] == "গ্রামটি ভাগ করা হয়।"
    pid = go("save_pattern", name="ভাব", spec=spec)
    go("remove_mark", feature_id=fid)
    assert go("recount_pattern", pattern_id=pid) == [1, 0]
    go("remove_mark", feature_id=fid, restore=True)
    go("mark", doc_id="DOC-001", level="text", method_id="structure", category="frame", value="linear")
    assert go("text_marks", doc_id="DOC-001")[0]["value"] == "linear"
    sid = go("draw_sample", name="s", doc_ids=["DOC-001"], level="sentence", size=3, seed=1)
    x = go("sample", sample_id=sid, method_id="grammar", category="sentence_mood")
    go("mark", doc_id="DOC-001", level="sentence", method_id="grammar", category="sentence_mood", value="statement", passage_id=x["unit"]["passage_id"], start=x["unit"]["start"], end=x["unit"]["end"])
    assert go("sample", sample_id=sid, method_id="grammar", category="sentence_mood")["marked"] == 1
    p = calls.preview_import(TEXT.replace("বনগাঁ", "বনগ্রাম").encode(), "b.md")
    go("save_import", key=p["key"], title="২", corpus_id=1)
    c = go("compare", first="DOC-001", second="DOC-002", kind="editions")
    assert c["total"] == c["counts"]["changed"] == 2 and go("compare", first="DOC-001", second="DOC-002", kind="translation")["total"] == 5
    assert go("clear_rules", method_id="verb", doc_ids=["DOC-001"]) > 0
    assert len(go("methods")["methods"]) == 15


def test_claims(go):
    unit = {"doc_id": "DOC-001", "level": "sentence", **_place(go, "ইছামতী বয়ে যায়।")}
    a, b = go("save_claim", statement="নদীই কর্তা", kind="thesis"), go("save_claim", statement="নদী চলে")
    go("add_evidence", claim_id=b, stance="for", unit=unit)
    go("link_claims", source=b, target=a, relation="supports")
    (e,) = go("claim", claim_id=b)
    assert e["match"] == "ইছামতী বয়ে যায়।" and not e["gone"]
    tree = go("argument", claim_id=a)
    assert [(t["depth"], t["relation"]) for t in tree] == [(0, ""), (1, "supports")]
    assert "ইছামতী বয়ে যায়।" in calls.DOWNLOADS["argument_report"]({"claim_id": a, "lang": "bn"})[0].decode()
    assert go("check_project")["found"] == []
    go("trash_claim", claim_id=b)
    assert [c["bare"] for c in go("claims")["claims"]] == [True]


def test_names_are_found_and_decided_together(go):
    p = calls.preview_import("অনিল বাবু কলকাতা শহরে গেলেন। সুনীল বাবু বারাসাত গ্রামে থাকেন। রহিম মিঞা কৃষ্ণনগর শহরে গেলেন।".encode(), "n.md")
    go("save_import", key=p["key"], title="নাম", corpus_id=1)
    assert go("find_names", doc_id="DOC-002") > 0
    words = go("names_waiting", doc_id="DOC-002", min_confidence=0.0)["words"]
    first, second, *rest = words
    done = go("decide_names", doc_id="DOC-002", decisions=[{"word": first["word"], "action": "accept", "text": first["word"], "name": "ক", "category_id": _cat(go)},
                                                          {"word": second["word"], "action": "reject"}] + [{"word": r["word"], "action": "never"} for r in rest[:1]])
    assert done["created"] == 1 and done["linked"] == first["times"] and done["rejected"] >= second["times"]
    after = go("names_waiting", doc_id="DOC-002", min_confidence=0.0)
    assert len(after["words"]) == len(words) - 2 - bool(rest)
    go("restore_names", doc_id="DOC-002", word=second["word"])
    with pytest.raises(ValueError):
        go("decide_names", doc_id="DOC-002", decisions=[{"word": second["word"], "action": "accept", "text": "xyz", "name": "ক", "category_id": _cat(go)}])


def test_relationships(go):
    for word in ("ইছামতী", "মাঝি"):
        at = _place(go, word)
        go("annotate", doc_id="DOC-001", name=word, category={"id": _cat(go)}, also=go("same_name", doc_id="DOC-001", text=word, passage_id=at["passage_id"], start=at["start"]), **at)
    (p,) = go("pairs", at_least=2)
    t = go("relationships")["types"][0]["type_id"]
    rid = go("add_relationship", source=p["a"], target=p["b"], type_id=t, passage_id=p["sample"], assessment="tentative")
    (r,) = go("relationships")["relationships"]
    assert r["evidence_count"] == 1 and go("pairs", at_least=2) == []
    ev = go("relationship_evidence", relationship_id=rid)
    assert len(ev["passages"]) == 1
    go("add_relationship_evidence", relationship_id=rid, text="মানচিত্র", domain="Historical", year="১৯০৫")
    go("verify_evidence", evidence_id=ev["evidence"][0]["evidence_id"], status="checked")
    go("save_relationship", relationship_id=rid, source=p["b"], target=p["a"], type_id=t, description="x", assessment="strong")
    go("trash_relationship", relationship_id=rid)
    go("trash_relationship", relationship_id=rid, restore=True)
    with pytest.raises(ValueError):
        go("add_relationship", source=p["a"], target=p["a"], type_id=t)
    assert "strong" in calls.DOWNLOADS["relationship_table"]({})[0].decode("utf-8-sig")


def test_spreadsheet_formulas_are_neutralised():
    assert calls._csv([{"a": "=1+1", "b": 2}]).decode("utf-8-sig").splitlines()[1] == "'=1+1,2"


def test_bringing_in_an_older_database(go, tmp_path):
    other = tmp_path / "x.incoming"
    with sqlite3.connect(other) as k:
        k.executescript((ROOT / "tests" / "fixtures" / "legacy_v3_0_3_1.sql").read_text(encoding="utf-8"))
    k.close()
    r = calls.replace_database(other)
    assert (tmp_path / r["backup"]).is_file() and not list(tmp_path.glob("x.backup*"))
    assert go("library") and go("boot")["documents"] == r["documents"]
    bad = tmp_path / "bad.incoming"
    bad.write_bytes(b"not a database")
    with pytest.raises(ValueError):
        calls.replace_database(bad)


# ---------------------------------------------------------------- the running program
@pytest.fixture()
def running(tmp_path):
    p = subprocess.Popen([sys.executable, "-m", "service", "--data", str(tmp_path / "ডেটা"), "--with-parent"], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         env=os.environ | {"PYTHONUTF8": "1"}, text=True, encoding="utf-8")
    line = p.stdout.readline()
    assert line.startswith("ANVAYA_READY "), line
    yield p, line.split()[1]
    p.kill()


def test_only_the_window_is_answered_and_the_program_ends_with_it(running):
    p, address = running
    base = address.split("/?")[0]
    head = {"X-Anvaya": "1"}
    assert requests.post(f"{base}/api/boot", headers=head, timeout=10).status_code == 403                    # no key
    s = requests.Session()
    s.get(address, timeout=10, allow_redirects=False)
    cookie = {"Cookie": "anvaya=" + s.cookies["anvaya"]}
    assert requests.post(f"{base}/api/boot", headers=cookie, timeout=10).status_code == 403                   # no header: what another site could send
    assert requests.post(f"{base}/api/boot", headers=head | cookie | {"Host": "evil.example"}, timeout=10).status_code == 403
    r = requests.post(f"{base}/api/boot", headers=head | cookie, timeout=10)
    assert r.json()["data"]["documents"] == 0
    r = requests.post(f"{base}/upload?name=a.md", headers=head | cookie, data="# ক\n\nখ।".encode(), timeout=10)
    assert r.json()["data"]["passages"] == 2
    assert requests.post(f"{base}/api/mention", headers=head | cookie, json={"mention_id": "x"}, timeout=10).status_code == 400
    p.stdin.close()
    assert p.wait(15) == 0


def test_the_old_pages_start_inside_it(running):
    p, address = running
    s = requests.Session()
    s.get(address, timeout=10, allow_redirects=False)
    r = requests.post(address.split("/?")[0] + "/pages", headers={"X-Anvaya": "1", "Cookie": "anvaya=" + s.cookies["anvaya"]}, timeout=90)
    where = r.json()["data"]
    assert requests.get(where + "/_stcore/health", timeout=10).ok
    p.stdin.close()
    p.wait(20)
    for _ in range(40):
        try:
            requests.get(where + "/_stcore/health", timeout=1)
            time.sleep(0.25)
        except requests.RequestException:
            return
    pytest.fail("the old pages kept running")
