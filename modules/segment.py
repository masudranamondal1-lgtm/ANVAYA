"""Cutting a passage into sentences, lines and (as a suggestion) clauses. All positions are (start, end)
in the passage text; the text is never changed."""
from __future__ import annotations

import re

from modules.linguistics import tokenize_with_offsets

LEVELS = ("word", "phrase", "clause", "sentence", "line", "paragraph", "section", "text")
_CLOSERS = "”’\"'»)]}"
_STOP = re.compile(r"[।॥!?…]+|\.+")
# a full stop after these does not end a sentence
_ABBREVIATIONS = {"ড", "ডা", "মি", "মিসেস", "মো", "মোঃ", "মু", "মুঃ", "সং", "পৃ", "খ্রি", "খ্রিঃ", "খ্রী", "বি", "দ্র", "প্রা", "লি", "কো", "নং", "রেভা", "এ", "বি", "এম",
                  "mr", "mrs", "ms", "dr", "prof", "st", "vol", "no", "pp", "p", "ed", "eds", "etc", "cf", "e.g", "i.e", "fig", "ch", "vs"}


def _trim(text: str, s: int, e: int) -> tuple[int, int] | None:
    while s < e and text[s].isspace():
        s += 1
    while e > s and text[e - 1].isspace():
        e -= 1
    return (s, e) if s < e and any(c.isalnum() for c in text[s:e]) else None


def sentences(text: str) -> list[tuple[int, int]]:
    out, start = [], 0
    for m in _STOP.finditer(text):
        e = m.end()
        if m.group() == ".":
            before = re.search(r"([\w\u0980-\u09ff.]+)$", text[start:m.start()])
            word = before.group(1).lower() if before else ""
            following = text[e:e + 1]
            if following and not following.isspace() and following not in _CLOSERS:
                continue                                         # 3.5, example.org
            if re.match(r"\s+[a-z]", text[e:]):
                continue                                         # 5.30 p.m. and
            if word in _ABBREVIATIONS or (len(word) == 1 and word.isalpha()):
                continue
        while e < len(text) and text[e] in _CLOSERS:
            e += 1
        rest = text[e:].lstrip()
        if m.group()[0] in "?!…" and re.match(r"[,—–-]|(?:বলে|বলল|বললেন|বলিল|বলিলেন|said|asked)\b", rest):
            continue                                             # “কে?” বলল সে।
        span = _trim(text, start, e)
        if span:
            out.append(span)
        start = e
    span = _trim(text, start, len(text))
    if span:
        out.append(span)
    return out


def lines(text: str, raw: str | None = None) -> list[tuple[int, int]]:
    """The lines of a passage. Texts imported before release 1.4 lost their line breaks in the reading
    text; those are recovered from the imported source (`raw`) where its words still agree."""
    if "\n" not in text and raw and "\n" in raw.strip():
        out, pos = [], 0
        for part in raw.strip().split("\n"):
            part = part.strip().rstrip("\\").strip()
            if not part:
                continue
            i = text.find(part, pos)
            if i < 0:
                return [x for x in [_trim(text, 0, len(text))] if x]
            out.append((i, i + len(part)))
            pos = i + len(part)
        return [x for x in (_trim(text, *s) for s in out) if x]
    out, pos = [], 0
    for part in text.split("\n"):
        span = _trim(text, pos, pos + len(part))
        if span:
            out.append(span)
        pos += len(part) + 1
    return out


def words(text: str) -> list[tuple[int, int]]:
    return [(t.start, t.end) for t in tokenize_with_offsets(text)]


def clauses(text: str, start: int, end: int) -> list[tuple[int, int, str, str]]:
    """Suggested clauses of one sentence: (start, end, type, reason). A cut is proposed at a joining word
    or after a non-finite verb with a comma, and kept only if each side has a verb of its own."""
    from modules import verbs
    toks = [t for t in tokenize_with_offsets(text[start:end])]
    if len(toks) < 3:
        return []
    info = [verbs.analyse(t.surface) for t in toks]
    cuts: list[tuple[int, str, str]] = [(0, "main", "")]
    for i, t in enumerate(toks[1:], 1):
        gap = text[start + toks[i - 1].end:start + t.start]
        kind = verbs.JOINERS.get(t.normalised)
        if kind and (any(c in gap for c in ",;—–:") or kind in ("main", "causal", "conditional")
                     or (kind == "nominal" and info[i - 1] and info[i - 1]["tense"])):
            cuts.append((i, kind, t.surface))
        elif any(c in gap for c in ",;—–"):
            prev = info[i - 1]
            if prev and prev["non_finite"] in ("perfective", "conditional", "infinitive"):
                cuts[-1] = (cuts[-1][0], "conditional" if prev["non_finite"] == "conditional" else "non_finite", toks[i - 1].surface)
                cuts.append((i, "main", ""))
            elif prev and prev["tense"]:
                cuts.append((i, "main", ","))
    first = verbs.JOINERS.get(toks[0].normalised)
    if first and (cuts[0][1] == "main" or first != "main"):
        cuts[0] = (0, "relative" if first == "nominal" else first, toks[0].surface)
    parts = []
    for n, (i, kind, why) in enumerate(cuts):
        j = cuts[n + 1][0] if n + 1 < len(cuts) else len(toks)
        if not any(x and (x["tense"] or x["non_finite"]) for x in info[i:j]) and parts:
            parts[-1][1] = j                                     # no verb: it belongs to the clause before it
        else:
            parts.append([i, j, kind, why])
    if len(parts) < 2:
        return []
    out = []
    for i, j, kind, why in parts:
        out.append((start + toks[i].start, start + toks[j - 1].end, kind, why))
    return out
