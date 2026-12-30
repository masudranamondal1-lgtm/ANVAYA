"""Setting two versions of a text side by side: two editions word by word, or a text and its translation by place."""
from __future__ import annotations

import difflib

from database import db
from modules import segment
from modules.linguistics import tokenize_with_offsets
from utils.search_form import search_form


def _passages(conn, doc_id):
    return [dict(p) for p in db.get_passages(conn, doc_id) if (p["plain_text"] or "").strip()]


def _key(text: str) -> str:
    return " ".join(t.normalised for t in tokenize_with_offsets(search_form(text)))


def word_changes(a: str, b: str) -> list[tuple[str, str, str]]:
    """[(kind, words in a, words in b)] where kind is same, added, removed, spelling or reworded."""
    ta, tb = tokenize_with_offsets(a), tokenize_with_offsets(b)
    ka, kb = [search_form(t.normalised) for t in ta], [search_form(t.normalised) for t in tb]
    cut = lambda text, toks, i, j: text[toks[i].start:toks[j - 1].end] if j > i else ""
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ka, kb, autojunk=False).get_opcodes():
        x, y = cut(a, ta, i1, i2), cut(b, tb, j1, j2)
        if op == "equal":
            out.append(("same", x, y))
        elif op == "insert":
            out.append(("added", "", y))
        elif op == "delete":
            out.append(("removed", x, ""))
        else:
            near = i2 - i1 == j2 - j1 and all(difflib.SequenceMatcher(None, m, n).ratio() >= 0.7 for m, n in zip(ka[i1:i2], kb[j1:j2]))
            out.append(("spelling" if near else "reworded", x, y))
    return out


def _similar(a: str, b: str) -> float:
    m = difflib.SequenceMatcher(None, a.split(), b.split(), autojunk=False)
    return m.ratio() if m.real_quick_ratio() > 0.3 and m.quick_ratio() > 0.3 else 0.0


def compare_editions(conn, doc_a: str, doc_b: str) -> dict:
    """Passages matched in order; each row has a, b (either may be None), kind and the word changes."""
    a, b = _passages(conn, doc_a), _passages(conn, doc_b)
    ka, kb = [_key(p["plain_text"]) for p in a], [_key(p["plain_text"]) for p in b]
    rows = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ka, kb, autojunk=False).get_opcodes():
        if op == "equal":
            for i, j in zip(range(i1, i2), range(j1, j2)):
                same = search_form(a[i]["plain_text"]) == search_form(b[j]["plain_text"])
                rows.append({"kind": "same" if same else "punctuation", "a": a[i], "b": b[j], "changes": []})
            continue
        # inside a changed stretch: the best in-order pairing of passages that still resemble each other
        n, m = i2 - i1, j2 - j1
        if n * m > 250_000:                                    # two unrelated texts: pairing them would say nothing
            rows += [{"kind": "removed", "a": a[i], "b": None, "changes": []} for i in range(i1, i2)]
            rows += [{"kind": "added", "a": None, "b": b[j], "changes": []} for j in range(j1, j2)]
            continue
        sim = [[_similar(ka[i1 + i], kb[j1 + j]) for j in range(m)] for i in range(n)]
        best = [[0.0] * (m + 1) for _ in range(n + 1)]
        for i in range(n - 1, -1, -1):
            for j in range(m - 1, -1, -1):
                pair = sim[i][j] + best[i + 1][j + 1] if sim[i][j] >= 0.4 else 0.0
                best[i][j] = max(pair, best[i + 1][j], best[i][j + 1])
        i = j = 0
        while i < n or j < m:
            if i < n and j < m and sim[i][j] >= 0.4 and best[i][j] == sim[i][j] + best[i + 1][j + 1]:
                pa, pb = a[i1 + i], b[j1 + j]
                rows.append({"kind": "changed", "a": pa, "b": pb, "changes": word_changes(pa["plain_text"], pb["plain_text"])})
                i, j = i + 1, j + 1
            elif i < n and (j == m or best[i][j] == best[i + 1][j]):
                rows.append({"kind": "removed", "a": a[i1 + i], "b": None, "changes": []})
                i += 1
            else:
                rows.append({"kind": "added", "a": None, "b": b[j1 + j], "changes": []})
                j += 1
    counts = {k: sum(r["kind"] == k for r in rows) for k in ("same", "punctuation", "changed", "added", "removed")}
    return {"rows": rows, "counts": counts}


def align_translation(conn, doc_a: str, doc_b: str) -> list[dict]:
    """A text and its translation have no words in common, so passages are paired by section and order only.
    `sentences` gives how many each side has: a large difference is a place to look at."""
    a, b = _passages(conn, doc_a), _passages(conn, doc_b)

    def sections(ps):
        out = [[]]
        for p in ps:
            if p["passage_type"] == "heading" and out[-1]:
                out.append([])
            out[-1].append(p)
        return out
    sa, sb = sections(a), sections(b)
    if len(sa) != len(sb):                                    # divided differently: go by order through the whole text
        sa, sb = [a], [b]
    rows = []
    for x, y in zip(sa, sb):
        for i in range(max(len(x), len(y))):
            p, q = x[i] if i < len(x) else None, y[i] if i < len(y) else None
            rows.append({"a": p, "b": q, "sentences": (len(segment.sentences(p["plain_text"])) if p else 0, len(segment.sentences(q["plain_text"])) if q else 0)})
    return rows
