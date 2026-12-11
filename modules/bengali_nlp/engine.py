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

from . import karaka, named_heads
from .categories import category_for
from .variants import spelling_key
from .morphology.compound_analyzer import is_function_word, is_numeral_like, is_valid_compound_modifier
from .morphology.exceptions import CLASSIFIERS, HEAD_NOUNS, STOPWORDS, TITLES
from .morphology.lexicon import DETERMINERS_ADJ, EPITHETS, GENERIC_NOUNS, INTERJECTIONS, OFFICE_ROLES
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
        if "auto_suggest" in e.keys() and e["auto_suggest"] == 0:
            continue   # the researcher switched automatic suggestion off for this entity (e.g. a generic noun like নদী)
        known[_norm(e["canonical_name"])] = e["category_id"]
        alt = e["alt_names"]
        if alt:
            for name in alt.split(","):
                if name.strip():
                    known[_norm(name)] = e["category_id"]
    return known


def _passage_candidates(p, cat_map, known, person_cat_id, names=None, places=None, phrases=None, lex=None):
    text = p["plain_text"]
    known_spelling = {spelling_key(k): v for k, v in known.items()}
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
            lw = last["surface"]
            if _norm(prefix + lw) not in known and (is_function_word(lw) or is_verb(lw)):
                continue  # আমরা is not আম + রা, বাড়িয়ে is not বাড়ি + য়ে
            stem, suffix, label = base_form(lw, accept=lambda s: _norm(prefix + s) in known)
            variant = False
            if not stem:
                stem, suffix, label = base_form(lw, accept=lambda s: spelling_key(prefix + s) in known_spelling and len(prefix + s) >= 4)
                variant = bool(stem)
            if not stem:
                continue
            start, end = window[0]["start"], last["start"] + len(stem)
            surface = text[start:end]
            key = _norm(prefix + stem)
            cat = known[key] if key in known else known_spelling[spelling_key(prefix + stem)]
            note = "Matched known entity" + (" (spelling variant)" if variant else "")
            if suffix:
                note += f"; case suffix '-{suffix}' ({label}) left out of the span"
            found.append(_make_cand(p, surface, start, end, cat, 0.85 if variant else 0.95, "dictionary", note))
            covered_by_known.update(range(i, i + size))
            i += size
            matched = True
            break
        if not matched:
            i += 1

    # 2a. researcher's lexicon (birds, fish, plants, places ...): known kinds of things, in any inflected form
    if lex:
        lex_exact, lex_spell, max_words = lex
        i = 0
        while i < n:
            if i in covered_by_known:
                i += 1
                continue
            hit = None
            for size in range(min(max_words, n - i), 0, -1):
                window = tokens[i:i + size]
                if any(not _adjacent(text, window[k], window[k + 1]) for k in range(size - 1)) or any((i + k) in covered_by_known for k in range(size)):
                    continue
                last = window[-1]["surface"]
                prefix = " ".join(t["surface"] for t in window[:-1])
                prefix = prefix + " " if prefix else ""
                if size == 1:   # joined kind-word: আমগাছে, কাশফুলের, রুইমাছ -> the species part
                    for head in ("গাছ", "ফুল", "মাছ", "পাখি", "লতা", "পোকা"):
                        pos = last.find(head)
                        if pos >= 2 and _norm(last[:pos]) in lex_exact:
                            rest = last[pos + len(head):]
                            if rest in ("", "ে", "ের", "র", "েরা", "রা", "টা", "টি", "গুলো", "তে", "কে", "য়"):
                                hit = (1, last[:pos], head + rest, f"joined '{head}'", lex_exact[_norm(last[:pos])])
                                break
                    if hit:
                        break
                if _norm(prefix + last) not in lex_exact and (is_function_word(last) or is_verb(last)):
                    continue
                stem, suffix, label = base_form(last, accept=lambda x: _norm(prefix + x) in lex_exact)
                entry = lex_exact.get(_norm(prefix + stem)) if stem else None
                if not stem:
                    stem, suffix, label = base_form(last, accept=lambda x: len(prefix + x) >= 4 and spelling_key(prefix + x) in lex_spell)
                    entry = lex_spell.get(spelling_key(prefix + stem)) if stem else None
                if entry:
                    hit = (size, stem, suffix, label, entry)
                    break
            if hit:
                size, stem, suffix, label, entry = hit
                start, end = tokens[i]["start"], tokens[i + size - 1]["start"] + len(stem)
                note = f"Lexicon: {entry.get('group_label') or 'word list'}"
                if entry.get("scientific_name"):
                    note += f" · {entry['scientific_name']}"
                if entry.get("wikidata_id"):
                    note += f" · Wikidata {entry['wikidata_id']}"
                note += f" · source: {entry.get('source', '?')}"
                if suffix:
                    note += f"; case suffix '-{suffix}' ({label}) left out of the span"
                found.append(_make_cand(p, text[start:end], start, end, entry["category_id"], 0.8, "lexicon", note))
                covered_by_known.update(range(i, i + size))
                i += size
            else:
                i += 1

    # 2b. names discovered from kāraka evidence over the whole document -------------------------
    for i, tok in enumerate(tokens):
        if i in covered_by_known or not names:
            continue
        hit = karaka.token_readings(tok["surface"], names)
        if hit:
            stem, suffix = hit
            info = names[stem]
            end = tok["start"] + len(stem)
            note = karaka.describe(info)
            if suffix:
                note += f"; suffix '-{suffix}' left out of the span"
            k_start, k_end, trimmed = _trim_dangling_joiner(text, tok["start"], end)
            found.append(_make_cand(p, text[k_start:k_end], k_start, k_end, person_cat_id, info["confidence"], "karaka_person", note))
        else:
            # fused name+honorific, e.g. সনাতনদাদু: propose the whole token (genitive stripped), editable by the researcher
            for stem2, kind in karaka.decompose(tok["surface"]):
                for base, info in ((b, names[b]) for b in names if b and stem2.startswith(b) and stem2 != b):
                    if stem2 in info.get("fused", {}) and kind in ("bare", "gen"):
                        end = tok["start"] + len(stem2)
                        found.append(_make_cand(p, text[tok["start"]:end], tok["start"], end, person_cat_id, min(0.9, info["confidence"]), "karaka_fused_title",
                                                f"Name '{base}' + kin-title/honorific '{stem2[len(base):]}'; " + karaka.describe(info)))
                        break

    # 2c. discovered institution/event phrases and place/river names ---------------------------
    if phrases:
        for phrase, info in phrases.items():
            start = text.find(phrase)
            while start != -1:
                end = start + len(phrase)
                left_ok = start == 0 or not text[start - 1].isalnum() and text[start - 1] not in "\u09cd\u200c\u200d"
                if left_ok:
                    found.append(_make_cand(p, phrase, start, end, category_for(info["cls"], cat_map), info["confidence"], f"named_{info['cls']}", info["evidence"]))
                    covered_by_known.update(k for k, tk in enumerate(tokens) if tk["start"] >= start and tk["end"] <= end + 6)
                start = text.find(phrase, end)
    if places:
        for i, tok in enumerate(tokens):
            if i in covered_by_known:
                continue
            hit = named_heads.place_reading(tok["surface"], places)
            if hit:
                stem, suffix = hit
                info = places[stem]
                end = tok["start"] + len(stem)
                note = info["evidence"] + (f"; suffix '-{suffix}' left out of the span" if suffix else "")
                found.append(_make_cand(p, text[tok["start"]:end], tok["start"], end, category_for(info["cls"], cat_map), info["confidence"], f"named_{info['cls']}", note))
                covered_by_known.add(i)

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
            before = tokens[i - 1]["surface"] if i else ""
            if _is_name_like(word) and not (before in DETERMINERS_ADJ or is_numeral_like(before)):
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
                cat_id = category_for(category, cat_map)
                found.append(_make_cand(p, text[start:end], start, end, cat_id, base, "grammar_compound", note))
    return found


def _lexicon_index(lexicon, known, rejected):
    """(exact {norm form: entry}, spelling {key: entry}, longest phrase in words). Entity names in `known` win."""
    exact, spell, longest = {}, {}, 1
    for e in lexicon:
        forms = [e["term"]] + [v.strip() for v in str(e.get("variants") or "").split(",") if v.strip()]
        for f in forms:
            k = _norm(f)
            if len(k) < 2 or k in known or k in rejected or is_function_word(f) or (" " not in f and is_verb(f)):
                continue
            exact.setdefault(k, e)
            spell.setdefault(spelling_key(f), e)
            longest = max(longest, len(f.split()))
    return exact, spell, min(longest, MAX_PHRASE_TOKENS)


def _resolve_overlaps(cands):
    """Keep the strongest of any overlapping spans (higher confidence, then longer)."""
    ordered = sorted(cands, key=lambda c: (-c["confidence_score"], -(c["char_end"] - c["char_start"]), c["char_start"]))
    kept = []
    for c in ordered:
        if all(c["char_end"] <= k["char_start"] or c["char_start"] >= k["char_end"] for k in kept):
            kept.append(c)
    return sorted(kept, key=lambda c: c["char_start"])


def extract_candidates(passages: list, cat_map: dict, existing_entities: list, progress_callback=None, rejected_surfaces=None, lexicon=None) -> list[dict]:
    """`rejected_surfaces`: forms the researcher already rejected; they are never proposed again."""
    known = _known_roots(existing_entities)
    rejected = {_norm(x) for x in (rejected_surfaces or [])}
    person_cat_id = category_for("person", cat_map)
    total = len(passages)
    all_candidates = []
    lex = _lexicon_index(lexicon, known, rejected) if lexicon else None
    names = karaka.discover_names(passages, tokenize, _norm, known, rejected) if person_cat_id is not None else {}
    if lex:   # a word the lexicon knows (শালিক, রুই) is a kind of thing, not a personal name
        for term in list(names):
            if _norm(term) in lex[0]:
                names.pop(term)
    places, phrases = named_heads.discover(passages, tokenize, _norm, known, rejected)
    for stem in list(names):
        if stem in places:   # used both as an agent and as a place: compare the two kinds of evidence
            f = names[stem]["frames"]
            agentive = f.get("agent_speech", 0) + f.get("title_adjacent", 0) + f.get("fused_title", 0)
            placeness = places[stem]["head_total"] + (3 if places[stem]["toponym"] else 0)
            if placeness >= agentive:
                names.pop(stem)
            else:
                places.pop(stem)

    for idx, p in enumerate(passages):
        if p["plain_text"].strip():
            all_candidates.extend(_resolve_overlaps(_passage_candidates(p, cat_map, known, person_cat_id, names, places, phrases, lex)))
        if progress_callback:
            progress_callback(idx + 1, total)

    if rejected:
        all_candidates = [c for c in all_candidates if _norm(c["surface_form"]) not in rejected]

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
        if c["recognition_method"] == "grammar_compound" and n == 1:
            c["confidence_score"] = min(c["confidence_score"], 0.6)   # a one-off modifier+noun is rarely a name
            c["contextual_evidence"] += "; single occurrence, unconfirmed"
        elif not c["recognition_method"].startswith(("dictionary", "karaka_", "named_", "lexicon")) and n > 1:
            c["confidence_score"] = round(min(0.97, c["confidence_score"] + min(0.08, 0.02 * (n - 1))), 3)
            c["contextual_evidence"] += f"; same form recurs {n}× in this run"
    return unique
