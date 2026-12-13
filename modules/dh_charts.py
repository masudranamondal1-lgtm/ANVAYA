"""Data for the Digital Humanities charts: where words fall, how they rise and fall, which entities keep company,
and how close the parts of a text are in style. Computed on this computer; nothing is sent anywhere."""
from __future__ import annotations

import math
import re
from collections import Counter

from modules.linguistics import tokenize


def _matches(token: str, words: list[str], endings: bool) -> str | None:
    for w in words:
        if token == w or (endings and token.startswith(w)):
            return w
    return None


def split_words(raw: str) -> list[str]:
    return [w for w in re.split(r"[,\s;|]+", raw or "") if w][:8]


def dispersion(texts: list[tuple[str, str]], words: list[str], endings: bool = True) -> list[dict]:
    """One tick per occurrence: the word and its place in the text as a percentage (documents read one after another)."""
    tokens = [t for _label, text in texts for t in tokenize(text)]
    n = max(len(tokens), 1)
    return [{"word": w, "position": round(100 * i / n, 2)} for i, t in enumerate(tokens) if (w := _matches(t, words, endings))]


def trend(texts: list[tuple[str, str]], words: list[str], segments: int = 10, endings: bool = True) -> list[dict]:
    """Occurrences per 1,000 words in each of `segments` equal parts of the text."""
    tokens = [t for _label, text in texts for t in tokenize(text)]
    segments = max(2, min(segments, len(tokens) or 2))
    size = len(tokens) / segments if tokens else 1
    counts = [Counter() for _ in range(segments)]
    for i, t in enumerate(tokens):
        w = _matches(t, words, endings)
        if w:
            counts[min(int(i / size), segments - 1)][w] += 1
    return [{"segment": str(s + 1), "word": w, "per_1000": round(1000 * counts[s][w] / size, 2)} for s in range(segments) for w in words]


def cooccurrence(conn, doc_ids: list[str], top: int = 15) -> tuple[list[dict], list[str]]:
    """How often two entities are marked in the same paragraph. Returns cells (a, b, together) and the names, most frequent first."""
    if not doc_ids:
        return [], []
    marks = ",".join("?" * len(doc_ids))
    rows = conn.execute(f"""SELECT m.passage_id, e.entity_id, e.canonical_name FROM mentions m
        JOIN entities e ON e.entity_id = m.entity_id AND e.deleted_at IS NULL
        WHERE m.deleted_at IS NULL AND m.doc_id IN ({marks})""", doc_ids).fetchall()
    freq = Counter(r["entity_id"] for r in rows)
    keep = [e for e, _ in freq.most_common(top)]
    name = {r["entity_id"]: r["canonical_name"] for r in rows}
    per: dict[str, set] = {}
    for r in rows:
        if r["entity_id"] in keep:
            per.setdefault(r["passage_id"], set()).add(r["entity_id"])
    pair: Counter = Counter()
    for ents in per.values():
        for a in ents:
            for b in ents:
                if a != b:
                    pair[(a, b)] += 1
    names = [name[e] for e in keep]
    return [{"a": name[a], "b": name[b], "together": pair[(a, b)]} for a in keep for b in keep], names


def style_map(texts: list[tuple[str, str]], chunk: int = 800, words: int = 100) -> tuple[list[dict], tuple[float, float]]:
    """Principal components of the most frequent words' relative frequencies in chunks of the text: chunks close together
    are written alike. Returns points (document, pc1, pc2) and the share of variation each axis explains."""
    import numpy as np
    parts: list[tuple[str, Counter, int]] = []
    for label, text in texts:
        toks = tokenize(text)
        for i in range(0, len(toks) - chunk // 2, chunk):
            part = toks[i:i + chunk]
            parts.append((label, Counter(part), len(part)))
    if len(parts) < 3:
        return [], (0.0, 0.0)
    total = Counter()
    for _l, c, _n in parts:
        total.update(c)
    vocab = [w for w, _ in total.most_common(words)]
    mat = np.array([[c[w] / n for w in vocab] for _l, c, n in parts], dtype=float)
    sd = mat.std(axis=0)
    mat = (mat - mat.mean(axis=0)) / np.where(sd == 0, 1, sd)
    u, s, _vt = np.linalg.svd(mat, full_matrices=False)
    var = s ** 2 / max((s ** 2).sum(), 1e-12)
    pts = u[:, :2] * s[:2]
    return [{"document": parts[i][0][:40], "pc1": round(float(pts[i, 0]), 3), "pc2": round(float(pts[i, 1]), 3)} for i in range(len(parts))], \
           (float(var[0]), float(var[1]) if len(var) > 1 else 0.0)
