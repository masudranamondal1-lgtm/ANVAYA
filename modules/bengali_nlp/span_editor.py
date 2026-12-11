"""Researcher-controlled editing of a candidate span before it is linked to an entity.

All edits only ever *shrink* the span inside the original passage text, so the stored
mention stays an exact substring of the source (source preservation) and its offsets
stay valid.  Offsets are Unicode code points in the passage text.
"""
import re

from .morphology.suffixes import suffix_splits

EDGE_PUNCTUATION = " \t\r\n—–-,.;:!?।'\"‘’“”()[]{}…"
TRAILING_JOINERS = "্‌‍"  # hasanta (virama), ZWNJ, ZWJ left dangling at a word end


def word_spans(text: str, start: int, end: int) -> list[tuple[int, int]]:
    """Whitespace-separated word spans inside text[start:end], as absolute offsets."""
    return [(start + m.start(), start + m.end()) for m in re.finditer(r"\S+", text[start:end])]


def last_word_suffix_options(text: str, start: int, end: int) -> list[tuple[str, str, str]]:
    """Suffix choices for the last word of the span: [(suffix, label, kind)], longest first."""
    spans = word_spans(text, start, end)
    if not spans:
        return []
    ws, we = spans[-1]
    word = text[ws:we].rstrip(EDGE_PUNCTUATION)
    return [(suffix, label, kind) for _stem, suffix, label, kind in suffix_splits(word)]


def edit_span(text: str, start: int, end: int, *, drop_left_words: int = 0, drop_right_words: int = 0,
              strip_suffix: str = "", drop_trailing_chars: int = 0, drop_dangling_joiner: bool = False) -> tuple[int, int]:
    """Return a new (start, end) inside text[start:end] after the requested trims.

    Order: drop whole words left/right, trim edge punctuation, remove a named suffix from
    the last word, remove N characters from the end, drop a dangling hasanta/ZWNJ/ZWJ.
    Raises ValueError with a readable message when the edit would leave nothing or the
    suffix is not actually at the end.
    """
    if not (0 <= start < end <= len(text)):
        raise ValueError("The candidate span is outside the passage text.")
    if min(drop_left_words, drop_right_words, drop_trailing_chars) < 0:
        raise ValueError("Trim amounts cannot be negative.")
    words = word_spans(text, start, end)
    if drop_left_words + drop_right_words >= len(words):
        raise ValueError("That would remove every word of the span.")
    new_start = words[drop_left_words][0]
    new_end = words[len(words) - 1 - drop_right_words][1]
    while new_start < new_end and text[new_start] in EDGE_PUNCTUATION:
        new_start += 1
    while new_end > new_start and text[new_end - 1] in EDGE_PUNCTUATION:
        new_end -= 1
    if strip_suffix:
        if not text[new_start:new_end].endswith(strip_suffix) or new_end - len(strip_suffix) <= new_start:
            raise ValueError(f"The last word does not end with '{strip_suffix}', or nothing would remain.")
        new_end -= len(strip_suffix)
    if drop_trailing_chars:
        if new_end - drop_trailing_chars <= new_start:
            raise ValueError("Removing that many characters would leave nothing.")
        new_end -= drop_trailing_chars
    if drop_dangling_joiner:
        while new_end - 1 > new_start and text[new_end - 1] in TRAILING_JOINERS:
            new_end -= 1
    if new_end <= new_start or not text[new_start:new_end].strip():
        raise ValueError("Nothing is left after editing.")
    return new_start, new_end
