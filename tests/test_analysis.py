"""Release 1.5: units at every level, methods, suggestions, patterns, samples, claims and the project check."""
import json

import pytest

from database import db
from modules import analysis as an, claims as cl, corrections as cx, methods as mt, parser, segment, suggest, verbs, versions

STORY = """# নদীর গল্প

ইছামতী বয়ে যায়। মাঝি নৌকা বেঁধে, ঘরে ফিরল। যদি বৃষ্টি হয়, তবে নদী বাড়বে।

“ওপারে কে থাকে?” বলল মাঝি।

## ভাগ

১৯৪৭ সালে গ্রামটি ভাগ করা হয়। কিন্তু নদী ভাগ করা হয় না।
"""


@pytest.fixture()
def w(tmp_path, monkeypatch):
    path = tmp_path / "textencode.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    db.init_db(path)
    ms, notes = mt.load_all(path)
    assert notes == []
    with db.get_connection(path) as c:
        doc = db.save_document(c, title="গল্প", original_filename="g.md", source_text=STORY, passages=parser.parse_markdown(STORY), corpus_id=1)
        yield c, doc, [p["passage_id"] for p in db.get_passages(c, doc)], ms


def _text(c, pid):
    return c.execute("SELECT plain_text FROM passages WHERE passage_id=?", (pid,)).fetchone()[0]


# ---------------------------------------------------------------- segmentation and verbs
def test_sentences():
    cut = lambda t: [t[s:e] for s, e in segment.sentences(t)]
    assert cut("ড. রায় এলেন। দাম ৩.৫ টাকা। কেন? জানি না!") == ["ড. রায় এলেন।", "দাম ৩.৫ টাকা।", "কেন?", "জানি না!"]
    assert cut("“কে?” বলল সে। তারপর… চুপ।") == ["“কে?” বলল সে।", "তারপর…", "চুপ।"]
    assert cut("Mr. Roy came. He sat at 5.30 p.m. and left") == ["Mr. Roy came.", "He sat at 5.30 p.m. and left"]
    assert cut("") == cut("।।") == []


def test_lines_also_from_texts_imported_earlier():
    raw = "কে যেন ডাকে\nনদীর ওপারে"
    assert [raw.replace("\n", " ")[s:e] for s, e in segment.lines(raw.replace("\n", " "), raw)] == raw.split("\n")
    assert len(segment.lines(raw)) == 2 and segment.lines("এক ছত্র", "এক ছত্র") == [(0, 7)]


@pytest.mark.parametrize("word,tense,non_finite,register", [
    ("করেছিলেন", "past_perfect", None, "chalit"), ("করিয়াছিল", "past_perfect", None, "sadhu"), ("যাচ্ছে", "present_continuous", None, "chalit"),
    ("করলে", None, "conditional", "chalit"), ("করিতে", None, "infinitive", "sadhu"), ("দাঁড়িয়ে", None, "perfective", "chalit"), ("বলে", "present_simple", "perfective", "chalit"),
    ("চলিল", "past_simple", None, "sadhu"), ("করতাম", "past_habitual", None, "chalit"), ("ছিল", "past_simple", None, None)])
def test_verb_forms(word, tense, non_finite, register):
    v = verbs.analyse(word)
    assert (v["tense"], v["non_finite"], v["register"]) == (tense, non_finite, register)


def test_words_that_only_look_like_verbs():
    assert [w for w in "জল কাল মতো রাত ফল নদী মানুষ সকাল কথা কিছু মধ্যে হাত".split() if verbs.analyse(w)] == []


def test_clauses_need_a_verb_on_each_side():
    t = "যদি বৃষ্টি হয়, তবে নদী বাড়বে।"
    assert [(t[a:b], k) for a, b, k, _w in segment.clauses(t, 0, len(t))] == [("যদি বৃষ্টি হয়", "conditional"), ("তবে নদী বাড়বে", "main")]
    assert segment.clauses("রাম, শ্যাম আর যদু এল।", 0, 21) == []


def test_verse_counts_and_rhyme():
    v = "মহাভারতের কথা অমৃত সমান\nকাশীরাম দাস কহে শুনে পুণ্যবান"
    assert [p["value"] for p in suggest.line_letters(v)] == ["14", "14"] and len(suggest.rhyme(v)) == 2
    assert suggest.line_letters("একটি সাধারণ বাক্য।") == []


# ---------------------------------------------------------------- methods
def test_every_built_in_method_is_complete_in_both_languages():
    ms, _ = mt.load_all("/nowhere/x.db")
    assert len(ms) == 15 and {"rhetoric", "theme", "time_place", "quotation", "versions", "prosody"} <= set(ms)
    for m in ms.values():
        named = [m["name"], m["description"]] + [x for c in m["categories"] for x in [c["name"], c["guide"]] + [v["name"] for v in c.get("values", [])]] + [l["name"] for l in m["links"]]
        assert all(n.get("en") and n.get("bn") for n in named), m["id"]


def test_rules_only_propose_values_their_method_knows(w):
    c, doc, _p, ms = w
    for m in ms.values():
        an.run_suggestions(c, m, [doc])
    for f in an.features(c):
        cat = mt.category(ms[f["method_id"]], f["category"])
        assert cat.get("free") or f["value"] in [v["key"] for v in cat["values"]], (f["tool"], f["value"])
        assert f["level"] in cat["levels"], (f["tool"], f["level"])
        assert f["char_start"] is None or f["plain_text"][f["char_start"]:f["char_end"]] == f["surface_form"]


def test_your_own_method(w, tmp_path):
    c, doc, ps, _ms = w
    mine = {"format": "anvaya-method", "id": "border", "version": "1.0", "name": "সীমান্ত", "categories": [{"key": "side", "name": "পার", "levels": ["sentence"], "values": [{"key": "here", "name": "এপার"}]}]}
    mt.save_user_method(json.dumps(mine).encode())
    m = mt.load_all()[0]["border"]
    assert m["mine"] and mt.value_label(m, "side", "here", "bn") == "এপার"
    u = an.get_unit(c, doc_id=doc, level="paragraph", passage_id=ps[1])
    an.add_feature(c, u, m, "side", "here")
    changed = mt.save_user_method(mine | {"name": "অন্য"})
    assert mt.remember(c, changed).startswith("1.0+")                        # changed without a new version number: kept apart
    with pytest.raises(ValueError, match="levels"):
        mt.save_user_method({**mine, "categories": [{"key": "a", "name": "ক", "levels": ["chapter"], "free": True}]})


# ---------------------------------------------------------------- features and decisions
def test_suggestions_wait_for_you_and_a_rejection_lasts(w):
    c, doc, _p, ms = w
    m = ms["verb"]
    assert an.run_suggestions(c, m, [doc])["voice"] == 2
    voice = an.features(c, method_id="verb", category="voice")
    assert {(f["produced_by"], f["decision"]) for f in voice} == {("rule", "open")}
    an.decide(c, [voice[0]["feature_id"]], "accepted")
    an.decide(c, [voice[1]["feature_id"]], "rejected")
    assert an.run_suggestions(c, m, [doc]) == {}
    assert len(an.features(c, method_id="verb", category="voice")) == 1
    (row,) = [r for r in an.rule_accuracy(c) if r["category"] == "voice"]
    assert (row["checked"], row["right"], row["share"]) == (2, 1, 0.5) and row["low"] < 0.5 < row["high"]
    before = len(an.features(c))
    assert an.clear_open_suggestions(c, "verb", [doc]) == before - 1


def test_marking_what_a_rule_proposed_accepts_it_once(w):
    c, doc, ps, ms = w
    an.run_suggestions(c, ms["verb"], [doc], ["voice"])
    f = an.features(c, category="voice")[0]
    assert an.add_feature(c, f["unit_id"], ms["verb"], "voice", "passive") == f["feature_id"]
    assert an.features(c, category="voice")[0]["decision"] == "accepted"
    with pytest.raises(ValueError):
        an.add_feature(c, f["unit_id"], ms["verb"], "voice", "sideways")


def test_a_story_marked_at_every_level_survives_a_correction(w):
    c, doc, ps, ms = w
    p = ps[1]
    text = _text(c, p)
    at = lambda s: (text.index(s), text.index(s) + len(s))
    marks = [("word", *at("মাঝি"), "verb", "role", "agent"), ("phrase", *at("মাঝি নৌকা"), "plot", "event", "নৌকা বাঁধা"), ("clause", *at("ঘরে ফিরল"), "grammar", "clause_type", "main"),
             ("sentence", *at("মাঝি নৌকা বেঁধে, ঘরে ফিরল।"), "logic", "role", "example"), ("line", 0, len(text), "prosody", "caesura", "৮"),
             ("paragraph", None, None, "plot", "pace", "scene")]
    marks = [m if m[0] != "phrase" else ("clause",) + m[1:] for m in marks]
    for level, s, e, m, cat, val in marks:
        an.add_feature(c, an.get_unit(c, doc_id=doc, level=level, passage_id=p, start=s, end=e), ms[m], cat, val)
    an.add_feature(c, an.get_unit(c, doc_id=doc, level="section", passage_id=ps[0]), ms["structure"], "function", "introduction")
    an.add_feature(c, an.get_unit(c, doc_id=doc, level="text"), ms["structure"], "frame", "linear")
    assert len(an.features(c)) == 8
    edits = [cx.edit_text(c, p, 0, "ইছামতী", "ইচ্ছামতী নদী", kind="emend", reason="x")]
    edits.append(cx.edit_text(c, p, _text(c, p).index("নৌকা"), "নৌকা", "ডিঙি নৌকা", kind="emend", reason="x"))
    assert [x for x in cl.check_project(c) if x["level"] == "fault"] == []
    got = {f["level"]: f["surface_form"] for f in an.features(c) if f["char_start"] is not None}
    assert got["word"] == "মাঝি" and got["sentence"] == "মাঝি ডিঙি নৌকা বেঁধে, ঘরে ফিরল।" and got["line"].startswith("ইচ্ছামতী নদী")
    for e in reversed(edits):
        cx.undo_edit(c, e)
    assert _text(c, p) == text and len(an.features(c)) == 8 and cl.check_project(c) == []


def test_undecided_suggestions_do_not_block_a_correction_but_your_marks_do(w):
    c, doc, ps, ms = w
    an.run_suggestions(c, ms["grammar"], [doc])
    text = _text(c, ps[1])
    i = text.index("যায়। মাঝি")
    e = cx.edit_text(c, ps[1], i, "যায়। মাঝি", "যায়, আর মাঝি", kind="emend", reason="x")
    assert [x for x in cl.check_project(c) if x["level"] == "fault"] == []
    cx.undo_edit(c, e)
    s, t = segment.sentences(text)[0]
    an.add_feature(c, an.get_unit(c, doc_id=doc, level="sentence", passage_id=ps[1], start=s, end=t), ms["grammar"], "sentence_type", "simple")
    with pytest.raises(ValueError, match="cuts across"):
        cx.edit_text(c, ps[1], i, "যায়। মাঝি", "যায়, আর মাঝি", kind="emend", reason="x")


def test_words_moved_behind_the_programs_back_are_found_again(w):
    c, doc, ps, ms = w
    text = _text(c, ps[4])
    s = text.rindex("ভাগ")
    u = an.get_unit(c, doc_id=doc, level="word", passage_id=ps[4], start=s, end=s + 3)
    c.execute("UPDATE passages SET plain_text=? WHERE passage_id=?", ("নতুন। " + text, ps[4]))
    assert [x["kind"] for x in cl.check_project(c)] == ["quotation"]
    assert an.find_again(c, u) == (s + 6, s + 9)
    an.move_unit(c, u, s + 6, s + 9)
    assert cl.check_project(c) == []


# ---------------------------------------------------------------- patterns and samples
def test_patterns_count_compare_and_combine(w):
    c, doc, _p, ms = w
    other = db.save_document(c, title="অন্য", original_filename="o.md", source_text="ঘর তৈরি করা হয়। সে এল।", passages=parser.parse_markdown("ঘর তৈরি করা হয়। সে এল।"), corpus_id=1)
    for m in ("verb", "time_place"):
        an.run_suggestions(c, ms[m], [doc, other])
    spec = {"method_id": "verb", "category": "voice", "value": "passive", "doc_ids": [doc, other], "decisions": ["open", "accepted"], "group": "document", "base": "sentences"}
    r = an.pattern(c, spec)
    assert r["total"] == r["by_rule"] == 3
    assert {x["group"][:7]: (x["count"], x["size"]) for x in r["rows"]} == {"DOC-001": (2, 6), "DOC-002": (1, 2)}
    assert r["rows"][0]["rate"] == 500.0 and r["rows"][0]["group"].startswith("DOC-002")
    near = an.pattern(c, spec | {"near": {"method_id": "time_place", "category": "time", "value": "date"}})
    assert [h["surface_form"] for h in near["hits"]] == ["১৯৪৭ সালে গ্রামটি ভাগ করা হয়।"]
    assert an.pattern(c, spec | {"group": "section"})["total"] == 3 and an.pattern(c, spec | {"group": "value"})["rows"][0]["count"] == 3
    pid = an.save_pattern(c, "আড়ালে থাকা কর্তা", spec)
    an.decide(c, [near["hits"][0]["feature_id"]], "rejected")
    assert an.rerun_pattern(c, pid, keep=False) == (3, 2)


def test_samples_repeat_and_report_what_is_unmarked(w):
    c, doc, _p, ms = w
    a, b = (an.draw_sample(c, "s", [doc], "sentence", 4, 7) for _ in range(2))
    by = {s["sample_id"]: s for s in an.samples(c)}
    assert by[a]["items"] == by[b]["items"] and by[a]["population"] == 6 and len(by[a]["items"]) == 4
    an.run_suggestions(c, ms["grammar"], [doc])
    assert an.sample_result(c, by[a], "grammar", "sentence_mood")["marked"] == 0      # a rule's proposal is not a mark
    first = an.sample_result(c, by[a], "grammar", "sentence_mood")["next"]
    an.add_feature(c, first, ms["grammar"], "sentence_mood", "statement")
    r = an.sample_result(c, by[a], "grammar", "sentence_mood")
    assert (r["marked"], r["size"], r["rows"][0]["share"]) == (1, 4, 1.0) and r["rows"][0]["low"] < 0.5 and r["next"] != first


# ---------------------------------------------------------------- claims
def test_a_thesis_opens_down_to_its_passages(w):
    c, doc, ps, ms = w
    text = _text(c, ps[4])
    u = an.get_unit(c, doc_id=doc, level="sentence", passage_id=ps[4], start=0, end=text.index("।") + 1)
    against = an.get_unit(c, doc_id=doc, level="paragraph", passage_id=ps[1])
    thesis = cl.save(c, statement="নদীই গল্পের কর্তা", kind="thesis")
    claim = cl.save(c, statement="ভাগের কর্তা আড়ালে থাকে", kind="claim")
    hyp = cl.save(c, statement="সংলাপে কর্তা স্পষ্ট", kind="hypothesis")
    cl.link(c, claim, thesis, "supports")
    cl.link(c, hyp, claim, "objects")
    with pytest.raises(ValueError, match="circular"):
        cl.link(c, thesis, claim, "supports")
    with pytest.raises(ValueError, match="circular"):
        cl.link(c, claim, thesis, "depends")
    cl.add_evidence(c, claim, "for", unit_id=u)
    cl.add_evidence(c, claim, "against", unit_id=against)
    assert [(d, r, x["claim_id"], bare) for d, r, x, bare in cl.tree(c, thesis)] == [(0, "", thesis, False), (1, "supports", claim, False), (2, "objects", hyp, True)]
    out = cl.report(c, thesis)
    assert "১৯৪৭ সালে গ্রামটি ভাগ করা হয়।" in out and "Against" in out and "No evidence yet" in out
    assert sorted(x["kind"] for x in cl.check_project(c)) == ["bare", "no_test"]
    cl.save(c, claim_id=claim, statement="ভাগের কর্তা আড়ালে থাকে", kind="claim", decision="rejected")
    cl.save(c, claim_id=thesis, statement="নদীই গল্পের কর্তা", kind="thesis", decision="accepted")
    assert {"rests_on_rejected", "one_sided"} <= {x["kind"] for x in cl.check_project(c)}
    cx.edit_text(c, ps[4], 0, "১৯৪৭ সালে", "সাতচল্লিশে", kind="emend", reason="x")
    assert "সাতচল্লিশে গ্রামটি ভাগ করা হয়।" in cl.report(c, thesis) and not any(x["kind"] == "quotation" for x in cl.check_project(c))


def test_a_count_used_as_evidence_is_checked_again(w):
    c, doc, _p, ms = w
    an.run_suggestions(c, ms["verb"], [doc])
    pat = an.save_pattern(c, "p", {"method_id": "verb", "category": "voice", "value": None, "doc_ids": [doc], "decisions": ["open", "accepted"]})
    claim = cl.save(c, statement="x")
    cl.add_evidence(c, claim, "for", pattern_id=pat)
    assert cl.check_project(c) == []
    an.decide(c, [an.features(c, category="voice")[0]["feature_id"]], "rejected")
    (f,) = cl.check_project(c)
    assert f["kind"] == "count_changed" and "2 → 1" in f["detail"]
    cl.recount(c, claim)
    assert cl.check_project(c) == []


# ---------------------------------------------------------------- versions
def test_two_editions_and_a_translation(w):
    c, doc, _p, _ms = w
    second = STORY.replace("ইছামতী", "ইচ্ছামতী").replace("কিন্তু নদী ভাগ করা হয় না।", "নদী ভাগ হয় না।").replace("“ওপারে কে থাকে?” বলল মাঝি।\n\n", "") + "\nনতুন অনুচ্ছেদ এখানে।\n"
    b = db.save_document(c, title="২", original_filename="b.md", source_text=second, passages=parser.parse_markdown(second), corpus_id=1)
    r = versions.compare_editions(c, doc, b)
    assert r["counts"] == {"same": 2, "punctuation": 0, "changed": 2, "added": 1, "removed": 1}
    changed = next(x for x in r["rows"] if x["kind"] == "changed")
    assert ("spelling", "ইছামতী", "ইচ্ছামতী") in changed["changes"]
    en = "# The river\n\nThe Ichhamati flows. The boatman went home.\n\nWho lives there?\n\n## Partition\n\nIt was divided.\n"
    e = db.save_document(c, title="en", original_filename="e.md", source_text=en, passages=parser.parse_markdown(en), corpus_id=1)
    rows = versions.align_translation(c, doc, e)
    assert len(rows) == 5 and rows[1]["sentences"] == (3, 2) and rows[3]["b"]["plain_text"] == "Partition"


def test_the_json_export_holds_the_analysis(w):
    from modules import exporter
    c, doc, ps, ms = w
    an.add_feature(c, an.get_unit(c, doc_id=doc, level="paragraph", passage_id=ps[1]), ms["plot"], "pace", "scene")
    cl.save(c, statement="x")
    data = json.loads(exporter.generate_json_export(c))
    assert len(data["analysis_units"]) == len(data["analysis_features"]) == len(data["claims"]) == 1 and data["analysis_methods"][0]["method_id"] == "plot"
