"""One comparison form for searching text, with a map back to the original positions.

The same Bengali word can be stored in several ways: য় as one code point or as য + nukta, ো as one
code point or as ে + া, with or without an invisible joiner. `search_form` gives one form for all of
them; `find_all` returns positions in the ORIGINAL text, so what is found can be marked or quoted
exactly. Nothing here ever changes a stored text.
"""
from __future__ import annotations

import unicodedata

_JOINERS = "\u200c\u200d\ufeff\u00ad"
_KHANDA_TA = "\u09a4\u09cd\u200d"                       # the older encoding of ৎ
_PRE = {"\u09dc": "\u09a1\u09bc", "\u09dd": "\u09a2\u09bc", "\u09df": "\u09af\u09bc"}   # ড় ঢ় য়
_PAIRS = {"\u09c7\u09be": "\u09cb", "\u09c7\u09d7": "\u09cc"}                              # ে+া, ে+ৗ


def _simple(text: str) -> bool:
    return not any(c in text for c in _JOINERS) and not any(c in text for c in _PRE) and unicodedata.is_normalized("NFC", text)


def search_form(text: str) -> str:
    return mapped(text)[0]


def mapped(text: str) -> tuple[str, list[int] | None]:
    """(form, starts). starts[i] is the original position of form[i], with one final entry for the end;
    None means that the form is the text itself."""
    text = text or ""
    if _simple(text):
        return text, None
    out: list[str] = []
    starts: list[int] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if text.startswith(_KHANDA_TA, i):
            out.append("\u09ce"); starts.append(i); i += 3
        elif c in _JOINERS:
            i += 1
        elif c in _PRE:
            for x in _PRE[c]:
                out.append(x); starts.append(i)
            i += 1
        elif text[i:i + 2] in _PAIRS:
            out.append(_PAIRS[text[i:i + 2]]); starts.append(i); i += 2
        else:
            j = i + 1
            if not "\u0980" <= c <= "\u09ff":             # other scripts: compose a letter with its marks
                while j < n and unicodedata.combining(text[j]):
                    j += 1
            for x in unicodedata.normalize("NFC", text[i:j]) if j > i + 1 or not unicodedata.is_normalized("NFC", c) else c:
                out.append(x); starts.append(i)
            i = j
    starts.append(n)
    return "".join(out), starts


def find_all(text: str, needle: str, *, ignore_case: bool = False) -> list[tuple[int, int]]:
    """Every non-overlapping place where `needle` occurs, as (start, end) in the original text."""
    form, starts = mapped(text)
    want = search_form(needle)
    if not want:
        return []
    if ignore_case:
        # lower() can change the length of a few letters; those texts are compared as they are
        low, w = form.lower(), want.lower()
        if len(low) == len(form):
            form, want = low, w
    out, i = [], form.find(want)
    while i >= 0:
        j = i + len(want)
        # a match may not begin with, or stop just before, the dot of ড় ঢ় য়
        if not (form[i] == "\u09bc" or (j < len(form) and form[j] == "\u09bc")):
            if starts is None:
                out.append((i, j))
            else:
                end = starts[j]
                while end > starts[i] + 1 and text[end - 1] in _JOINERS:
                    end -= 1
                out.append((starts[i], end))
        i = form.find(want, j)
    return out



def context(text: str, start: int, end: int, width: int) -> tuple[str, str]:
    """The words before and after a place, cut between words so that no Bengali letter is split."""
    a, b = max(0, start - width), min(len(text), end + width)
    if a > 0:
        cut = next((i for i in range(a, start) if text[i].isspace()), None)
        a = cut + 1 if cut is not None else start
    if b < len(text):
        cut = next((i for i in range(b, end, -1) if text[i].isspace()), None)
        b = cut if cut is not None else end
    return ("…" if a > 0 else "") + text[a:start], text[end:b] + ("…" if b < len(text) else "")
