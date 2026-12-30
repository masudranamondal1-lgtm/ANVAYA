"""Reading .docx and .pdf files into the Markdown that `parser` reads, with a check of the result.

Nothing is saved here. `read` returns the text, notes on what was left out or changed, and a quality
grade, so the researcher sees a preview first:
    "good"    the text looks sound
    "check"   something may be wrong; the notes say what
    "bad"     the text is not usable as it is (an old non-Unicode font, or pages that are only pictures)
"""
from __future__ import annotations

import io
import re
import statistics
import zipfile
from collections import Counter
from dataclasses import dataclass, field

from utils import safe_zip

MAX_BYTES = 200 * 1024 * 1024
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_MC_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
# Bengali fonts from before Unicode: the file stores Latin letters that only look Bengali in that font
_LEGACY_FONT = re.compile(r"(Sutonny(?!OMJ)|Sulekha|Bijoy|BanglaWord|Boishakhi|Chandrabati.*MJ|[A-NP-Za-z]MJ\b|AdarshaLipi(?!.*Unicode)|STM[- ]?Bengali|Aakash(?!.*Unicode)|Bengali-?DhakaMJ)")
_BENGALI = re.compile(r"[\u0980-\u09ff]")
_SIGN_ALONE = re.compile(r"(?<![\u0985-\u09b9\u09bc-\u09ce\u09d7\u09dc-\u09e3\u09f0\u09f1\u200c\u200d])[\u09be-\u09cc\u09cd\u09d7]")
_BULLET = re.compile(r"^[\u2022\u25aa\u25cf\u25e6\uf0a7\uf0b7]\s*")
_END = re.compile(r"[।॥!?.:;”’\"')\]…—–]$")


class ImportProblem(ValueError):
    pass


@dataclass
class Result:
    markdown: str
    notes: list[str] = field(default_factory=list)
    grade: str = "good"
    pages: int | None = None


def read(data: bytes, filename: str, *, page_headings: bool = False) -> Result:
    if len(data) > MAX_BYTES:
        raise ImportProblem(f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB.")
    ext = filename.rsplit(".", 1)[-1].lower()
    if ext == "docx":
        return _docx(data)
    if ext == "pdf":
        return _pdf(data, page_headings)
    if ext in ("md", "markdown", "txt"):
        try:
            return Result(data.decode("utf-8-sig"))
        except UnicodeDecodeError as exc:
            raise ImportProblem("The file is not saved as UTF-8 text. Save it again with UTF-8 encoding.") from exc
    if ext == "doc":
        raise ImportProblem("The old .doc format cannot be read. Open it in Word or LibreOffice and save it as .docx.")
    raise ImportProblem(f"Files of type .{ext} cannot be imported.")


# ---------------------------------------------------------------- Markdown
def escape(text: str) -> str:
    """Text that Markdown gives back exactly as it was."""
    text = re.sub(r"([\\`*_\[\]<>&])", r"\\\1", text)
    text = re.sub(r"^(\s*)([#+\-=~])", r"\1\\\2", text)
    return re.sub(r"^(\s*\d{1,9})([.)])", r"\1\\\2", text)


def _block(text: str, prefix: str = "") -> str:
    """One paragraph; line breaks inside it (verse, addresses) are kept as Markdown hard breaks."""
    lines = [escape(" ".join(x.split())) for x in text.split("\n")]
    lines = [x for x in lines if x]
    if not lines:
        return ""
    if prefix.startswith("#"):
        return prefix + " ".join(lines)
    return prefix + ("\\\n" + " " * len(prefix)).join(lines)


# ---------------------------------------------------------------- quality
def assess(text: str, fonts=()) -> tuple[str, list[str]]:
    notes, grade = [], "good"
    letters = sum(ch.isalpha() for ch in text)
    bengali = len(_BENGALI.findall(text))
    legacy = sorted({f for f in fonts if f and _LEGACY_FONT.search(f)})
    if legacy:
        notes.append("The file uses a Bengali font from before Unicode (" + ", ".join(legacy[:4]) + "). Its letters come out as Latin "
                     "characters. Convert the text to Unicode first, or wait for page-image reading (OCR).")
        grade = "bad" if bengali < 0.5 * max(letters, 1) else "check"
    odd = sum(text.count(c) for c in "\ufffd") + len(re.findall(r"[\ue000-\uf8ff]|\(cid:\d+\)", text))
    if odd and odd > 0.002 * max(len(text), 1):
        notes.append(f"{odd} characters could not be read as letters.")
        grade = "bad" if odd > 0.05 * len(text) else max(grade, "check", key=("good", "check", "bad").index)
    if bengali > 200:
        alone = len(_SIGN_ALONE.findall(text))
        found = re.findall(r"[\u0980-\u09ff]+", text)
        words = max(1, len(found))
        # letters torn from their words leave many one-letter pieces; ও এ ঐ and digits are real ones
        pieces = sum(1 for x in found if len(x) == 1 and "\u0995" <= x <= "\u09b9")
        if pieces > 0.02 * words:
            notes.append(f"{pieces} of {words} Bengali words are single letters, so words are probably broken. Compare the preview with the page.")
            grade = "bad" if pieces > 0.08 * words else max(grade, "check", key=("good", "check", "bad").index)
        if alone > 0.01 * words:
            notes.append(f"In {alone} places a vowel sign stands without its letter. This PDF stores Bengali in the order it is drawn, not the order it is read; compare the preview with the page.")
            grade = "bad" if alone > 0.08 * words else max(grade, "check", key=("good", "check", "bad").index)
    return grade, notes


# ---------------------------------------------------------------- DOCX
def _run_text(node, notes_seen: list[str]) -> str:
    out = []
    for el in node:
        tag = el.tag
        if tag in (_W + "del", _W + "moveFrom", _MC_FALLBACK, _W + "pPr", _W + "rPr", _W + "instrText"):
            continue                                             # deleted (tracked) text and duplicates of drawings
        if tag == _W + "t":
            out.append(el.text or "")
        elif tag == _W + "tab":
            out.append(" ")
        elif tag in (_W + "br", _W + "cr"):
            out.append("\n" if el.get(_W + "type") in (None, "textWrapping") else " ")
        elif tag == _W + "noBreakHyphen":
            out.append("-")
        elif tag in (_W + "footnoteReference", _W + "endnoteReference"):
            kind = "f" if tag.endswith("footnoteReference") else "e"
            notes_seen.append(kind + (el.get(_W + "id") or ""))
            out.append(f"[{len(notes_seen)}]")
        else:
            out.append(_run_text(el, notes_seen))
    return "".join(out)


def _heading_level(p) -> int:
    style = p.style
    seen = 0
    while style is not None and seen < 10:
        name = (style.name or "").lower()
        if name == "title":
            return 1
        m = re.match(r"heading (\d)", name)
        if m:
            return min(6, int(m.group(1)))
        ppr = style.element.find(_W + "pPr")
        lvl = ppr.find(_W + "outlineLvl") if ppr is not None else None
        if lvl is not None and int(lvl.get(_W + "val", 9)) < 9:
            return min(6, int(lvl.get(_W + "val")) + 1)
        style, seen = style.base_style, seen + 1
    return 0


def _docx(data: bytes) -> Result:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    from lxml import etree
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            safe_zip.check(z)
            parts = {k: safe_zip.read(z, f"word/{n}.xml") for k, n in (("f", "footnotes"), ("e", "endnotes")) if f"word/{n}.xml" in z.namelist()}
        d = docx.Document(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ImportProblem("This is not a valid .docx file.") from exc
    except (KeyError, ValueError) as exc:
        raise ImportProblem(f"This .docx file could not be read: {exc}") from exc

    out, refs, fonts, pictures, tables = [], [], set(), 0, 0
    for el in d.element.body.iter(_W + "rFonts"):
        fonts |= {el.get(_W + a) for a in ("ascii", "hAnsi", "cs") if el.get(_W + a)}
    for s in d.styles:
        f = getattr(getattr(s, "font", None), "name", None)
        if f and s.name == "Normal":
            fonts.add(f)

    def paragraph(p):
        nonlocal pictures
        pictures += sum(1 for _ in p._p.iter(_W + "drawing")) + sum(1 for _ in p._p.iter(_W + "pict"))
        text = _run_text(p._p, refs)
        level = _heading_level(p)
        if level:
            return _block(text, "#" * level + " ")
        ppr = p._p.pPr
        listed = (ppr is not None and ppr.numPr is not None) or "list" in (p.style.name or "").lower()
        quoted = "quote" in (p.style.name or "").lower()
        return _block(text, "- " if listed else "> " if quoted else "")

    for item in d.element.body.iterchildren():
        if item.tag == _W + "p":
            out.append(paragraph(Paragraph(item, d)))
        elif item.tag == _W + "tbl":
            tables += 1
            for row in Table(item, d).rows:
                cells, last = [], None
                for c in row.cells:
                    if c._tc is not last:                       # a merged cell is listed once
                        cells.append(" ".join(_run_text(p._p, refs) for p in c.paragraphs).strip())
                    last = c._tc
                out.append(_block(" | ".join(cells)) if any(cells) else "")
        elif item.tag == _W + "sdt":                             # content controls, for example a table of contents
            for p in item.iter(_W + "p"):
                out.append(paragraph(Paragraph(p, d)))
    notes = []
    if refs:
        texts = {}
        for kind, xml in parts.items():
            root = etree.fromstring(xml, parser=etree.XMLParser(resolve_entities=False, no_network=True))
            for n in root:
                texts[kind + (n.get(_W + "id") or "")] = " ".join(_run_text(p, []) for p in n.iter(_W + "p")).strip()
        out.append("# Notes")
        for i, r in enumerate(refs, 1):
            out.append(escape(f"[{i}] {texts.get(r, '')}".strip()))
        notes.append(f"{len(refs)} footnotes or endnotes were placed at the end, under 'Notes'.")
    if tables:
        notes.append(f"{tables} tables were turned into lines, with | between the cells.")
    if pictures:
        notes.append(f"{pictures} pictures or drawings were left out.")
    text = "\n\n".join(x for x in out if x) + "\n"
    grade, found = assess(text, fonts)
    if not text.strip():
        raise ImportProblem("No text was found in this file.")
    return Result(text, found + notes, grade)


# ---------------------------------------------------------------- PDF
def _running_lines(pages: list[list[str]]) -> set[tuple[str, str]]:
    """Headers and footers: the same first or last line (page numbers aside) on more than half of the pages."""
    if len(pages) < 4:
        return set()
    key = lambda s: re.sub(r"[\d০-৯]+", "#", " ".join(s.split()))
    seen = Counter()
    for lines in pages:
        if lines:
            seen[("top", key(lines[0]))] += 1
            seen[("end", key(lines[-1]))] += 1
    return {k for k, n in seen.items() if n > len(pages) / 2 and k[1]}


def _paragraphs(lines: list[str], width: float) -> list[str]:
    """Lines into paragraphs. An empty line, or a short line that ends a sentence, closes a paragraph;
    a short line that does not (verse, a list, a title) keeps its line break."""
    out, cur = [], ""
    short = False
    for line in lines:
        s = " ".join(line.split())
        if not s:
            if cur:
                out.append(cur)
            cur, short = "", False
            continue
        if re.search(r"[A-Za-z]-$", cur) and s[:1].islower() and not short:
            cur = cur[:-1] + s
        else:
            cur = cur + ("\n" if short else " ") + s if cur else s
        short = len(s) < 0.72 * width
        if short and _END.search(s):
            out.append(cur)
            cur, short = "", False
    return out + ([cur] if cur else [])


def _page_lines(page, fonts: set) -> list[str]:
    """The lines of one page, with an empty line where the space between two lines is clearly larger."""
    import ctypes
    import pypdfium2.raw as raw
    tp = page.get_textpage()
    n = tp.count_chars()
    if n <= 0:
        return []
    for i in range(0, n, 150):
        buf = ctypes.create_string_buffer(256)
        size = raw.FPDFText_GetFontInfo(tp.raw, i, buf, 256, None)
        if 0 < size <= 256:
            fonts.add(buf.raw[:size - 1].decode("utf-8", "replace"))
    text = tp.get_text_bounded().replace("\x00", "").replace("\ufffe", "-").replace("\r\n", "\n").replace("\r", "\n")
    rows, tops = text.split("\n"), []
    # the vertical place of each line, read from its own characters; if the count does not match, no gaps are used
    chars, line_box = [], []
    for i in range(n):
        code = raw.FPDFText_GetUnicode(tp.raw, i)
        if code in (10, 13):
            if chars:
                line_box.append(chars)
            chars = []
        elif code > 32 and not raw.FPDFText_IsGenerated(tp.raw, i):
            left, bottom, right, top = tp.get_charbox(i)
            if top > bottom:
                chars.append((bottom + top) / 2)
    if chars:
        line_box.append(chars)
    full = [r for r in rows if r.strip()]
    if len(line_box) != len(full) or len(full) < 3:
        return rows
    tops = [statistics.median(c) for c in line_box]
    gaps = [a - b for a, b in zip(tops, tops[1:]) if a - b > 0]
    if not gaps:
        return rows
    usual = statistics.median_low(gaps)
    out = [full[0]]
    for prev, cur, line in zip(tops, tops[1:], full[1:]):
        if prev - cur > 1.35 * usual:
            out.append("")
        out.append(line)
    return out


def _pdf(data: bytes, page_headings: bool) -> Result:
    import pypdfium2
    try:
        reader = pypdfium2.PdfDocument(data)
    except pypdfium2.PdfiumError as exc:
        locked = "password" in str(exc).lower()
        raise ImportProblem("This PDF is locked with a password." if locked else f"This PDF could not be read: {exc}") from exc
    try:
        pages, fonts, empty = [], set(), []
        for i, page in enumerate(reader, 1):
            lines = _page_lines(page, fonts)
            text = "".join(lines)
            while lines and not lines[0].strip():
                lines.pop(0)
            while lines and not lines[-1].strip():
                lines.pop()
            if sum(ch.isalpha() for ch in text) < 10:
                empty.append(i)
            pages.append(lines)
    except pypdfium2.PdfiumError as exc:
        raise ImportProblem(f"This PDF could not be read: {exc}") from exc
    finally:
        reader.close()
    if not pages or len(empty) == len(pages):
        raise ImportProblem("No text was found: the pages of this PDF are pictures. Reading page images (OCR) is planned for a later release.")

    running = _running_lines(pages)
    key = lambda s: re.sub(r"[\d০-৯]+", "#", " ".join(s.split()))
    widths = [len(" ".join(l.split())) for lines in pages for l in lines if l.strip()]
    width = statistics.quantiles(widths, n=10)[-1] if len(widths) > 1 else (widths or [80])[0]
    out: list[str] = []
    for n, lines in enumerate(pages, 1):
        lines = list(lines)
        if lines and ("top", key(lines[0])) in running:
            lines = lines[1:]
        if lines and ("end", key(lines[-1])) in running:
            lines = lines[:-1]
        if lines and re.fullmatch(r"[\s\d০-৯\-–—|]+", lines[-1]):
            lines = lines[:-1]                                   # a page number alone
        paras = _paragraphs(lines, width)
        if page_headings:
            out.append(f"# Page {n}")
        elif out and paras and not _END.search(out[-1]):         # a paragraph that runs over the page
            out[-1] += " " + paras.pop(0)
        out += paras
    body = "\n\n".join(p if page_headings and re.fullmatch(r"# Page \d+", p) else _block(_BULLET.sub("", p), "- " if _BULLET.match(p) else "") for p in out) + "\n"
    # র never stands alone in Bengali: a space before it is a fault of the PDF (বনগাঁ র → বনগাঁর)
    body, joined = re.subn(r"(?<=[\u0980-\u09ff]) \u09b0(?![\u0980-\u09ff])", "\u09b0", body)
    grade, notes = assess(body, fonts)
    if joined:
        notes.append(f"In {joined} places a lone র was joined to the word before it.")
    if empty:
        shown = ", ".join(map(str, empty[:12])) + ("…" if len(empty) > 12 else "")
        notes.insert(0, f"{len(empty)} of {len(pages)} pages have no text ({shown}). They may be pictures and are missing here.")
        grade = "bad" if len(empty) > len(pages) / 2 else max(grade, "check", key=("good", "check", "bad").index)
    if running:
        notes.append("Lines repeated at the top or bottom of the pages were left out: " + "; ".join(sorted({k[1] for k in running}))[:200])
    notes.append("A PDF does not record paragraphs. They were worked out from line lengths, so check them against the page.")
    return Result(body, notes, grade, pages=len(pages))
