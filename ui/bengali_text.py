"""Display helpers that never split a Bengali letter cluster.

A stored mention may end in the middle of a written syllable, for example
when a suffix was split off: the mention নীলকুঠি inside নীলকুঠির is fine, but
a mention ending before a vowel sign (গাছ + ে + র) would leave the vowel sign
on its own, and the browser draws it on a dotted circle (◌ে).

These helpers widen only the *drawn* highlight to the nearest cluster
boundary. Offsets stored in the database are never changed.
"""
from __future__ import annotations

import html
import unicodedata

HASANTA = "্"          # ্  joins the next consonant into a conjunct
ZWJ, ZWNJ = "‍", "‌"


def _joins_previous(text: str, i: int) -> bool:
    """True when the character at i belongs to the cluster before it."""
    if i <= 0 or i >= len(text):
        return False
    ch = text[i]
    if unicodedata.category(ch) in ("Mn", "Mc", "Me") or ch in (ZWJ, ZWNJ):
        return True
    prev = text[i - 1]
    # consonant after a hasanta (optionally after ZWJ/ZWNJ) continues a conjunct
    if prev == HASANTA or (prev in (ZWJ, ZWNJ) and i >= 2 and text[i - 2] == HASANTA):
        return unicodedata.category(ch) == "Lo"
    return False


def cluster_start(text: str, i: int) -> int:
    i = max(0, min(i, len(text)))
    while 0 < i < len(text) and _joins_previous(text, i):
        i -= 1
    return i


def cluster_end(text: str, i: int) -> int:
    i = max(0, min(i, len(text)))
    while i < len(text) and _joins_previous(text, i):
        i += 1
    return i


def display_span(text: str, start: int, end: int) -> tuple[int, int]:
    """The (start, end) to draw for a stored span, widened to whole clusters."""
    return cluster_start(text, start), cluster_end(text, end)


def highlight_html(text: str, spans: list[tuple[int, int, str]], css_class: str = "") -> str:
    """Escape text and wrap each (start, end, title) span in <mark>.

    Spans are widened to whole clusters; a span that overlaps an earlier one
    is skipped, as before.
    """
    valid = []
    for start, end, title in spans:
        if 0 <= start < end <= len(text):
            s, e = display_span(text, start, end)
            valid.append((s, e, title))
    valid.sort(key=lambda item: (item[0], item[1]))
    cls = f" class='{html.escape(css_class, quote=True)}'" if css_class else ""
    out, cursor = [], 0
    for s, e, title in valid:
        if s < cursor:
            continue
        out.append(html.escape(text[cursor:s]))
        t = f" title='{html.escape(title, quote=True)}'" if title else ""
        out.append(f"<mark{cls}{t}>{html.escape(text[s:e])}</mark>")
        cursor = e
    out.append(html.escape(text[cursor:]))
    return "".join(out)


def snippet_html(text: str, start, end, width: int = 90) -> str:
    """A window of text around one span, with the span highlighted."""
    if start is None or end is None:
        stop = cluster_end(text, min(len(text), width * 2))
        return html.escape(text[:stop])
    s, e = display_span(text, int(start), int(end))
    a = cluster_start(text, max(0, s - width))
    b = cluster_end(text, min(len(text), e + width))
    return (("…" if a else "") + html.escape(text[a:s]) + "<mark>" + html.escape(text[s:e]) + "</mark>"
            + html.escape(text[e:b]) + ("…" if b < len(text) else ""))
