"""Release 1.4: Word and PDF files become passages, with an honest note on what may be wrong."""
import io
from pathlib import Path

import docx
import pytest
from docx.oxml import OxmlElement

from modules import doc_import as di, parser

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _docx(build) -> bytes:
    d = docx.Document()
    build(d)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _plain(result):
    return [(p["passage_type"], p["heading_level"], p["plain_text"]) for p in parser.parse_markdown(result.markdown)]


NASTY = ["*তারা* # [x](y) <b>x</b> & a_b `c` \\ d", "# না শিরোনাম নয়", "1. শুরুতে সংখ্যা", "- ড্যাশ দিয়ে শুরু", "> উদ্ধৃতি নয়", "১৯৪৭) সাল", "---", "~~~", "a | b"]


def test_word_text_comes_through_exactly():
    r = di.read(_docx(lambda d: [d.add_paragraph(x) for x in NASTY]), "x.docx")
    assert [p[2] for p in _plain(r)] == NASTY and r.grade == "good"


def test_word_structure_verse_tables_and_tracked_changes():
    def build(d):
        d.add_heading("ইছামতী", 1)
        d.add_heading("প্রথম ভাগ", 2)
        d.add_paragraph("একটি", style="List Bullet")
        d.add_paragraph("উদ্ধৃতি", style="Quote")
        p = d.add_paragraph("কে যেন ডাকে")
        p.add_run().add_break()
        p.add_run("নদীর ওপারে")
        t = d.add_table(1, 2)
        t.cell(0, 0).text, t.cell(0, 1).text = "ক", "খ"
        p = d.add_paragraph("রাখা ")
        for tag, inner, word in (("w:ins", "w:t", "নতুন"), ("w:del", "w:delText", "পুরনো")):
            box, run, text = OxmlElement(tag), OxmlElement("w:r"), OxmlElement(inner)
            text.text = word
            run.append(text); box.append(run); p._p.append(box)
    r = di.read(_docx(build), "x.docx")
    assert _plain(r) == [("heading", 1, "ইছামতী"), ("heading", 2, "প্রথম ভাগ"), ("list_item", None, "একটি"), ("blockquote", None, "উদ্ধৃতি"),
                         ("paragraph", None, "কে যেন ডাকে\nনদীর ওপারে"), ("paragraph", None, "ক | খ"), ("paragraph", None, "রাখা নতুন")]
    assert any("tables" in n for n in r.notes)


def test_a_font_from_before_unicode_is_reported():
    def build(d):
        d.styles["Normal"].font.name = "SutonnyMJ"
        d.add_paragraph("Avwg evsjvq Mvb MvB")
    r = di.read(_docx(build), "x.docx")
    assert r.grade == "bad" and "SutonnyMJ" in r.notes[0]
    assert di.assess("আমি বাংলায় গান গাই", ["SutonnyOMJ"])[0] == "good"


def test_broken_bengali_is_noticed():
    broken = "নদীটি খুব ছো ট। কিন্তু তা র থা বনগাঁ র ছো কে ন । র য়ব ব বকেতান। " * 8
    whole = "নদীটি খুব ছোট। কিন্তু তার কথা বনগাঁর লোকে ভোলে না। ও আর এ কথা ঐ। " * 8
    assert di.assess(broken)[0] == "bad" and di.assess(whole)[0] == "good"
    assert di.assess("িকছু েকউ েগল " * 30)[0] == "bad"


def test_a_unicode_bengali_pdf():
    r = di.read((FIXTURES / "bengali.pdf").read_bytes(), "b.pdf")
    text = " ".join(p[2] for p in _plain(r))
    assert "কিন্তু তার কথা বনগাঁর লোকে ভোলে না।" in text and "কে যেন ডাকে\nনদীর ও পারে" in text and r.pages == 1


def test_running_heads_and_paragraphs():
    pages = [["নদীর ইতিহাস ১২", "ক", "১"], ["নদীর ইতিহাস ১৩", "খ", "২"], ["নদীর ইতিহাস ১৪", "গ", "৩"], ["অন্য", "ঘ", "৪"]]
    assert di._running_lines(pages) == {("top", "নদীর ইতিহাস #"), ("end", "#")}
    lines = ["a" * 60, "b" * 60, "শেষ।", "c" * 60, "", "এক ছত্র", "আর এক ছত্র"]
    assert di._paragraphs(lines, 60) == [f"{'a' * 60} {'b' * 60} শেষ।", "c" * 60, "এক ছত্র\nআর এক ছত্র"]


@pytest.mark.parametrize("name,data,words", [("a.doc", b"x", "old .doc"), ("a.docx", b"x", "valid"), ("a.pdf", b"x", "could not be read"), ("a.txt", b"\xff\xfe\x00", "UTF-8")])
def test_files_that_cannot_be_read_say_why(name, data, words):
    with pytest.raises(di.ImportProblem, match=words):
        di.read(data, name)
