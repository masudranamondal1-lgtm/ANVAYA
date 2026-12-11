"""Bengali NLP engine orchestrator: turns passages into reviewable entity candidates.

Pipeline per passage
  1. tokenize Bengali words and remember the exact gap between neighbouring tokens;
  2. known-entity matching, longest phrase first, tolerant of case suffixes (suggested span
     excludes the suffix);
  3. title rule  (<name> + সাহেব/মশাই/দিদি ...) with grammar checks on the word before the title;
  4. role+title and epithet+title phrases (দারোগা মশাই, ছোট সাহেব);
  5. head-noun compounds (<bare noun> + নদী/মাঠ/গ্রাম ...), suffix of the head stripped;
  6. overlap resolution, then confidence adjustment by how often the same surface recurs.
Every candidate's [char_start:char_end] equals its surface_form in the passage text.
"""

import re
import unicodedata
from collections import Counter
from datetime import datetime, timezone

import regex

from .morphology.compound_analyzer import is_function_word, is_valid_compound_modifier
from .morphology.exceptions import CLASSIFIERS, HEAD_NOUNS, STOPWORDS, TITLES
from .morphology.lexicon import EPITHETS, GENERIC_NOUNS, INTERJECTIONS, OFFICE_ROLES
from .morphology.noun_analyzer import get_head_noun_category
from .morphology.suffixes import base_form, is_oblique
from .morphology.verb_analyzer import is_verb

_TOKEN = regex.compile(r"\p{Script=Bengali}[\p{Script=Bengali}\p{M}‌‍]*")
_WS_ONLY = re.compile(r"^\s*$")
MAX_PHRASE_TOKENS = 4
KIND_TERM_CATEGORIES = {"plant", "animal"}  # "ভেটকি মাছ", "কচু" : kinds of thing, rarely named entities


def tokenize(text: str) -> list[dict]:
    return [{"surface": m.group(), "start": m.start(), "end": m.end()} for m in _TOKEN.finditer(text)]


def _norm(s: str) -> str:
    return unicodedata.normalize("NFC", s).replace("‌", "").replace("‍", "").lower().strip()


def _make_cand(p, surface, start, end, cat_id, score, method, evidence):
    return {
        "doc_id": p["doc_id"], "passage_id": p["passage_id"],
        "surface_form": surface, "char_start": start, "char_end": end,
        "suggested_category_id": cat_id, "confidence_score": round(score, 3),
        "recognition_method": method, "contextual_evidence": evidence,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def _adjacent(text: str, left: dict, right: dict) -> bool:
    """True when only whitespace separates the two tokens (no dash, comma, danda, quote ...)."""
    return bool(_WS_ONLY.match(text[left["end"]:right["start"]]))


def _trim_dangling_joiner(text: str, start: int, end: int) -> tuple[int, int, bool]:
    """Drop a trailing hasanta/ZWNJ/ZWJ (a typographic variant: শিপ্টন্ -> শিপ্টন)."""
    new_end = end
    while new_end - 1 > start and text[new_end - 1] in "্‌‍":
        new_end -= 1
    return start, new_end, new_end != end


def _is_name_like(word: str) -> bool:
    """Could this single word be (part of) a personal name before a title?"""
    if len(word) < 2 or is_function_word(word) or word in INTERJECTIONS or word in GENERIC_NOUNS:
        return False
    if word in TITLES or is_verb(word) or is_oblique(word):
        return False
    return True


def _known_roots(existing_entities) -> dict:
    known = {}
    for e in existing_entities:
        known[_norm(e["canonical_name"])] = e["category_id"]
        alt = e["alt_names"]
        if alt:
            for name in alt.split(","):
                if name.strip():
                    known[_norm(name)] = e["category_id"]
    return known


def _passage_candidates(p, cat_map, known, person_cat_id):
    text = p["plain_text"]
    tokens = tokenize(text)
    found = []

    def head_category(stem):
        return get_head_noun_category(stem, HEAD_NOUNS)

    covered_by_known = set()
    n = len(tokens)

    # 2. known entities, longest phrase first ----------------------------------------------
    i = 0
    while i < n:
        matched = False
        for size in range(min(MAX_PHRASE_TOKENS, n - i), 0, -1):
            window = tokens[i:i + size]
            if any(not _adjacent(text, window[k], window[k + 1]) for k in range(size - 1)):
                continue
            last = window[-1]
            head_words = " ".join(t["surface"] for t in window[:-1])
            prefix = (head_words + " ") if head_words else ""
            stem, suffix, label = base_form(last["surface"], accept=lambda s: _norm(prefix + s) in known)
            if not stem:
                continue
            start, end = window[0]["start"], last["start"] + len(stem)
            surface = text[start:end]
            note = "Matched known entity"
            if suffix:
                note += f"; case suffix '-{suffix}' ({label}) left out of the span"
            found.append(_make_cand(p, surface, start, end, known[_norm(prefix + stem)], 0.95, "dictionary", note))
            covered_by_known.update(range(i, i + size))
            i += size
            matched = True
            break
        if not matched:
            i += 1

    # 3-5. grammar rules -----------------------------------------------------------------------
    for i, tok in enumerate(tokens):
        if i in covered_by_known:
            continue
        word = tok["surface"]
        nxt = tokens[i + 1] if i + 1 < n else None
        prv = tokens[i - 1] if i > 0 else None

        # title rule and its phrase variants
        if nxt is not None and nxt["surface"] in TITLES and _adjacent(text, tok, nxt) and (i + 1) not in covered_by_known:
            title = nxt["surface"]
            start, end = tok["start"], nxt["end"]
            if word in OFFICE_ROLES:
                found.append(_make_cand(p, text[start:end], start, end, person_cat_id, 0.80, "grammar_role_title",
                                        f"Office/role '{word}' + title '{title}' (a person known by role; confirm who)"))
                continue
            if word in EPITHETS:
                found.append(_make_cand(p, text[start:end], start, end, person_cat_id, 0.72, "grammar_epithet_title",
                                        f"Epithet '{word}' + title '{title}' (a role-label, not a personal name; confirm who)"))
                continue
            if _is_name_like(word):
                s, e, trimmed = _trim_dangling_joiner(text, tok["start"], tok["end"])
                note = f"Name preceded title '{title}'"
                if trimmed:
                    note += "; trailing hasanta dropped"
                found.append(_make_cand(p, text[s:e], s, e, person_cat_id, 0.88, "grammar_title", note))
                continue

        # head-noun compounds
        stem, suffix, label = base_form(word, accept=lambda s: head_category(s) is not None)
        if stem and prv is not None and _adjacent(text, prv, tok) and (i - 1) not in covered_by_known:
            prev_word = prv["surface"]
            prev_root = _norm(prev_word)
            if is_valid_compound_modifier(prev_word, prev_root, known, person_cat_id):
                category = head_category(stem)
                start, end = prv["start"], tok["start"] + len(stem)
                base = 0.62 if category in KIND_TERM_CATEGORIES else 0.78
                note = f"Head noun '{stem}' preceded by bare noun '{prev_word}'"
                if suffix:
                    note += f"; case suffix '-{suffix}' ({label}) left out of the span"
                if category in KIND_TERM_CATEGORIES:
                    note += "; kind-term, probably not a named entity"
                cat_id = cat_map.get(category) or cat_map.get("other")
                found.append(_make_cand(p, text[start:end], start, end, cat_id, base, "grammar_compound", note))
    return found


def _resolve_overlaps(cands):
    """Keep the strongest of any overlapping spans (higher confidence, then longer)."""
    ordered = sorted(cands, key=lambda c: (-c["confidence_score"], -(c["char_end"] - c["char_start"]), c["char_start"]))
    kept = []
    for c in ordered:
        if all(c["char_end"] <= k["char_start"] or c["char_start"] >= k["char_end"] for k in kept):
            kept.append(c)
    return sorted(kept, key=lambda c: c["char_start"])


def extract_candidates(passages: list, cat_map: dict, existing_entities: list, progress_callback=None) -> list[dict]:
    known = _known_roots(existing_entities)
    person_cat_id = cat_map.get("person")
    total = len(passages)
    all_candidates = []

    for idx, p in enumerate(passages):
        if p["plain_text"].strip():
            all_candidates.extend(_resolve_overlaps(_passage_candidates(p, cat_map, known, person_cat_id)))
        if progress_callback:
            progress_callback(idx + 1, total)

    # drop exact duplicates, then reward surfaces that recur (corroboration) --------------------
    seen, unique = set(), []
    for c in all_candidates:
        key = (c["passage_id"], c["char_start"], c["char_end"])
        if key not in seen:
            seen.add(key)
            unique.append(c)
    freq = Counter((c["recognition_method"], _norm(c["surface_form"])) for c in unique)
    for c in unique:
        n = freq[(c["recognition_method"], _norm(c["surface_form"]))]
        if c["recognition_method"] != "dictionary" and n > 1:
            c["confidence_score"] = round(min(0.97, c["confidence_score"] + min(0.08, 0.02 * (n - 1))), 3)
            c["contextual_evidence"] += f"; same form recurs {n}× in this run"
    return unique
