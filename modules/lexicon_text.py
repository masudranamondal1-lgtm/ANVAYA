"""Propose lexicon words from the researcher's own texts.

A kind-word keeps company with its species: "দোয়েল পাখি", "রুই মাছ", "ছাতিম গাছ", "কাশফুল", "বটগাছ".
The word before (or fused with) such a head is proposed for the head's category, with counts and
example contexts, for the researcher to accept or ignore. Nothing is added automatically.
"""
from __future__ import annotations

from collections import Counter, defaultdict

import regex

from modules.bengali_nlp.morphology.compound_analyzer import is_function_word, is_numeral_like
from modules.bengali_nlp.morphology.lexicon import ADJECTIVES, DETERMINERS_ADJ, GENERIC_NOUNS
from modules.bengali_nlp.morphology.suffixes import is_oblique
from modules.bengali_nlp.morphology.verb_analyzer import is_verb

_TOKEN = regex.compile(r"\p{Script=Bengali}[\p{Script=Bengali}\p{M}‌‍]*")

# head word (bare or inflected) -> class
HEADS = {
    "bird": ("পাখি", "পাখী", "পক্ষী"),
    "fish": ("মাছ",),
    "insect": ("পোকা", "পতঙ্গ", "মাছি", "প্রজাপতি", "ফড়িং"),
    "snake": ("সাপ",),
    "plant": ("গাছ", "ফুল", "লতা", "শাক", "ঘাস"),
    "animal": ("জন্তু", "পশু", "হরিণ"),
}
HEAD_SUFFIXES = ("", "ের", "র", "েরা", "রা", "কে", "টা", "টি", "গুলো", "গুলি", "ে", "তে", "য়")
FUSED_HEADS = {"plant": ("গাছ", "ফুল"), "fish": ("মাছ",), "bird": ("পাখি",)}   # বটগাছ, কাশফুল, খয়রামাছ (not -লতা: চঞ্চলতা)
COLOUR_SIZE = {"লাল", "নীল", "সাদা", "কালো", "হলদে", "হলুদ", "সবুজ", "বুনো", "জংলি", "বন", "ছোট", "বড়", "টাটকা", "বিলিতি", "দেশি", "কাঁচা", "পাকা", "শুকনো", "ভাজা", "রাঙা"}


def _head_class(word):
    for cls, heads in HEADS.items():
        for h in heads:
            for s in HEAD_SUFFIXES:
                if word == h + s:
                    return cls
    return None


def _candidate_ok(w: str) -> bool:
    if len(w) < 2 or is_function_word(w) or is_numeral_like(w) or is_verb(w) or is_oblique(w):
        return False
    if w in GENERIC_NOUNS or w in ADJECTIVES or w in DETERMINERS_ADJ or w in COLOUR_SIZE:
        return False
    if _head_class(w):
        return False
    return not w.endswith(("ে", "তে", "য়"))   # locatives / participles: গাছে, নদীতে, ডুবিয়ে


def propose(passages, known_terms=frozenset(), min_count=1, min_share=0.0) -> list[dict]:
    """[{term, cls, count, share, heads, examples}] sorted by count.

    share = how many of the word's uses stand before a kind-word. Species names score high (সোঁদালি গাছ);
    adjectives and common nouns score low (ঘন বন, ঘন মেঘ, ঘন কুয়াশা).
    """
    counts = defaultdict(Counter)
    total_uses = Counter()
    heads_seen = defaultdict(Counter)
    examples = defaultdict(list)
    for p in passages:
        text = p["plain_text"] or ""
        toks = list(_TOKEN.finditer(text))
        for i, m in enumerate(toks):
            w = m.group()
            total_uses[w] += 1
            cls = _head_class(w)
            if cls and i:
                prev = toks[i - 1]
                if text[prev.end():m.start()].strip() == "" and _candidate_ok(prev.group()):
                    counts[prev.group()][cls] += 1
                    heads_seen[prev.group()][w] += 1
                    if len(examples[prev.group()]) < 2:
                        examples[prev.group()].append(text[max(0, prev.start() - 40):m.end() + 40])
            for fcls, fheads in FUSED_HEADS.items():
                for h in fheads:
                    for s in HEAD_SUFFIXES:
                        if w.endswith(h + s) and len(w) - len(h + s) >= 2:
                            base = w[: len(w) - len(h + s)]
                            if _candidate_ok(base) and not base.endswith("্"):
                                counts[base][fcls] += 1
                                heads_seen[base][h + " (joined)"] += 1
                                if len(examples[base]) < 2:
                                    examples[base].append(text[max(0, m.start() - 40):m.end() + 40])
                            break
    # genitive before a head ("কলার গাছ", "কচুর শাক") is a form of the bare word
    for term in list(counts):
        for sfx in ("ের", "র"):
            base = term[: -len(sfx)]
            if term.endswith(sfx) and len(base) >= 2 and (base in counts or total_uses[base]):
                counts[base].update(counts.pop(term))
                heads_seen[base].update(heads_seen.pop(term, Counter()))
                examples[base] = (examples[base] + examples.pop(term, []))[:2]
                total_uses[base] += total_uses[term]
                break
    out = []
    for term, c in counts.items():
        if term in known_terms:
            continue
        total = sum(c.values())
        share = total / max(total, total_uses[term])
        if total < min_count or share < min_share:
            continue
        out.append({"term": term, "cls": c.most_common(1)[0][0], "count": total, "share": round(share, 2),
                    "heads": ", ".join(f"{h}×{n}" for h, n in heads_seen[term].most_common(3)), "examples": examples[term]})
    return sorted(out, key=lambda r: (-r["count"], r["term"]))
