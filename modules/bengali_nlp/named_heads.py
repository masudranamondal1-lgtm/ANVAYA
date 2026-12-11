"""Discovery of named places, rivers, institutions and events.

Proper names of places and waters are recognised the way a reader recognises them: by the
classifying noun that keeps company with them, across the document.

  * apposition with a head noun     মরালী বিল, তুরাগ নদ, মাজদিয়া গ্রাম, হাসনাবাদ খাল
  * a naming clause                 এই নদীর নাম মরালী  /  গ্রামের নাম চরপাড়া
  * (support only) locative or ablative use with a motion verb   মাজদিয়ায় গেল, হাসনাবাদ থেকে এল

A word that does this is then proposed at all its occurrences (also মাজদিয়ায়, তুরাগের ...), with
the suffix left out of the span.

Institutions and events are usually multi-word ("নদী রক্ষা কমিশন", "ইছামতী বাঁচাও আন্দোলন"),
so for those the whole phrase ending in the head noun is collected and proposed when it recurs,
or when it contains an already known or discovered name.
"""
import math
from collections import Counter, defaultdict

from .karaka import _name_shaped
from .morphology.compound_analyzer import is_function_word
from .morphology.exceptions import TITLES
from .morphology.lexicon import GENERIC_NOUNS, INTERJECTIONS, OFFICE_ROLES, VERB_ROOTS
from .morphology.suffixes import is_oblique
from .morphology.verb_analyzer import is_verb

SINGLE_NAME_HEADS = {
    "river": {"নদী", "নদ", "খাল", "বিল", "বাঁওড়", "হ্রদ", "জলা", "দিঘি", "পুকুর", "সাগর", "উপনদী", "শাখানদী"},
    "place": {"গ্রাম", "জেলা", "শহর", "পাড়া", "হাট", "বাজার", "ঘাট", "মাঠ", "স্টেশন", "থানা", "মহকুমা", "ব্লক",
              "রাজ্য", "অঞ্চল", "পল্লি", "পল্লী", "কুঠি", "নীলকুঠি", "মৌজা", "নগর", "দ্বীপ", "চর", "জঙ্গল"},
}
PHRASE_HEADS = {
    "institution": {"কমিশন", "সংসদ", "পঞ্চায়েত", "আদালত", "পত্রিকা", "সমিতি", "সংঘ", "কলেজ", "বিদ্যালয়", "স্কুল",
                    "বিশ্ববিদ্যালয়", "দপ্তর", "মন্ত্রক", "পরিষদ", "ট্রাস্ট", "ক্লাব", "কোম্পানি", "পার্টি", "মঞ্চ",
                    "ফোরাম", "কমিটি", "বোর্ড", "ব্যাংক", "হাসপাতাল", "গ্রন্থাগার", "লাইব্রেরি", "প্রকাশনী", "সংস্থা"},
    "event": {"আন্দোলন", "মিছিল", "দিবস", "উৎসব", "মেলা", "পুজো", "পূজা", "যুদ্ধ", "বিদ্রোহ", "সম্মেলন", "সেমিনার",
              "ওয়াক", "অভিযান", "ধর্মঘট", "অনশন", "বন্যা", "দুর্ভিক্ষ", "মামলা"},
}
HEAD_SUFFIXES = ("গুলোর", "গুলো", "দের", "টির", "টার", "টি", "টা", "েরা", "ের", "য়ের", "কে", "তে", "েতে", "য়", "য়ে", "ে", "র", "রা")
PLACE_SUFFIXES = ("েতে", "য়ের", "ের", "তে", "য়ে", "য়", "ে", "র", "কে")
MOTION_AFTER = {"গেল", "গেলেন", "গিয়ে", "গিয়েছি", "এল", "এলেন", "এসে", "ফিরল", "ফিরলেন", "যাব", "যাবে", "যাই", "যাচ্ছি",
                "থাকে", "থাকেন", "থাকত", "পৌঁছল", "পৌঁছে", "নামল", "বেড়াতে", "ঘুরতে"}
NAMING_WORDS = {"নাম", "নামে"}
_ALL_SINGLE = {h: cls for cls, heads in SINGLE_NAME_HEADS.items() for h in heads}
_ALL_PHRASE = {h: cls for cls, heads in PHRASE_HEADS.items() for h in heads}
MAX_PHRASE = 4
# Toponymic endings of Bengali place names (শিমুলপুর, মুন্সিগঞ্জ, রামনগর, মোল্লাহাটি, বনসিমতলা, পাবাখালি ...)
TOPONYM_ENDINGS = ("পুর", "গঞ্জ", "নগর", "গ্রাম", "গাঁ", "ডাঙা", "ডাঙ্গা", "হাটি", "হাট", "তলা", "পাড়া", "খালি",
                   "ঘাটা", "ঘাট", "বাড়িয়া", "দহ", "কান্দি", "দিয়া", "াবাদ", "নাড়া")
TIME_WORDS = {"দিন", "দিনে", "বছর", "সময়", "আজ", "কাল", "রাত", "সকাল", "বিকেল", "সন্ধ্যা", "মাস", "সপ্তাহ"}
VOWEL_SIGNS = "ািীুূেৈোৌ"


def genitive_stem(word: str):
    """মোল্লাহাটির -> মোল্লাহাটি, মড়িঘাটার -> মড়িঘাটা, তুরাগের -> তুরাগ (None if not genitive)."""
    if word.endswith("ের") and len(word) > 4:
        return word[:-2]
    if word.endswith("র") and len(word) > 3 and word[-2] in VOWEL_SIGNS:
        return word[:-1]
    return None


def split_head(word: str):
    """(head, class, kind) if `word` is a head noun, bare or with a case/classifier suffix."""
    for table, kind in ((_ALL_SINGLE, "single"), (_ALL_PHRASE, "phrase")):
        if word in table:
            return word, table[word], kind
        for sfx in HEAD_SUFFIXES:
            if word.endswith(sfx) and word[: -len(sfx)] in table:
                stem = word[: -len(sfx)]
                return stem, table[stem], kind
    return None


def _proper_shaped(word: str) -> bool:
    if not _name_shaped(word) or word in TITLES or word in VERB_ROOTS or split_head(word):
        return False
    return not word.endswith(("টা", "টি", "গুলো", "গুলি"))


def _phrase_word_ok(word: str) -> bool:
    if is_function_word(word) or word in INTERJECTIONS or is_oblique(word) or split_head(word) or word in TIME_WORDS:
        return False
    if len(word) > 2 and word.endswith(("ে", "য়", "তে")):   # locatives and participles end a name phrase
        return False
    if is_verb(word) and not word.endswith("াও"):   # slogan imperatives are part of names: ইছামতী বাঁচাও আন্দোলন
        return False
    return len(word) >= 2


def _adjacent(text, a, b):
    return text[a["end"]:b["start"]].strip(" \t\r\n") == ""


def place_reading(word: str, places: dict):
    """(stem, suffix) when `word` is a discovered place/river name, bare or inflected."""
    if word in places:
        return word, ""
    for sfx in PLACE_SUFFIXES:
        if word.endswith(sfx) and word[: -len(sfx)] in places:
            return word[: -len(sfx)], sfx
    return None


def discover(passages, tokenize, norm, known: dict, rejected=frozenset(), person_names=None):
    """Return (places, phrases).

    places:  {stem: {"cls", "confidence", "evidence"}}            single-word river/place names
    phrases: {phrase_text: {"cls", "confidence", "evidence", "count"}}   institution/event names
    """
    head_hits = defaultdict(Counter)       # stem -> Counter(class)
    gen_hits = Counter()                   # of those, how many were genitive (মোল্লাহাটির কুঠি)
    final_pos = Counter()                  # occurrences NOT followed by a noun (so not a genitive modifier)
    next_content = Counter()               # how often a word stands before any content word
    naming = Counter()
    motion = Counter()
    bare = Counter()
    phrase_count = Counter()
    phrase_cls = {}
    person_names = person_names or {}
    final_pos_hint = Counter()
    bare_hint = Counter()
    for p in passages:   # where does each word stand at the END of a noun phrase (before punctuation, verb, postposition)?
        text = p["plain_text"]
        toks = tokenize(text)
        for i, t in enumerate(toks):
            bare_hint[t["surface"]] += 1
            nxt = toks[i + 1] if i + 1 < len(toks) else None
            if not nxt or not _adjacent(text, t, nxt) or is_function_word(nxt["surface"]) or is_verb(nxt["surface"]):
                final_pos_hint[t["surface"]] += 1
    for p in passages:
        text = p["plain_text"]
        toks = tokenize(text)
        n = len(toks)
        for i, t in enumerate(toks):
            w = t["surface"]
            if _proper_shaped(w):
                bare[w] += 1
                nxt = toks[i + 1] if i + 1 < n else None
                if nxt and _adjacent(text, t, nxt):
                    if nxt["surface"] in MOTION_AFTER:
                        motion[w] += 1
                    elif not is_function_word(nxt["surface"]) and not is_verb(nxt["surface"]):
                        next_content[w] += 1
            g = genitive_stem(w)
            if g and _proper_shaped(g) and i + 1 < n and _adjacent(text, t, toks[i + 1]) and not split_head(toks[i + 1]["surface"]) \
                    and not is_function_word(toks[i + 1]["surface"]) and not is_verb(toks[i + 1]["surface"]):
                next_content[g] += 1
            for sfx in PLACE_SUFFIXES:
                if w.endswith(sfx) and _proper_shaped(w[: -len(sfx)]) and i + 1 < n and toks[i + 1]["surface"] in MOTION_AFTER | {"থেকে"}:
                    motion[w[: -len(sfx)]] += 1
                    break
            head = split_head(w)
            if not head:
                continue
            _stem, cls, kind = head
            prev = toks[i - 1] if i else None
            if kind == "single":
                if prev and _adjacent(text, prev, t):
                    pw = prev["surface"]
                    g = genitive_stem(pw)
                    if g and _proper_shaped(g) and (not _proper_shaped(pw) or final_pos_hint.get(pw, 0) <= 0.2 * max(1, bare_hint[pw])):
                        head_hits[g][cls] += 1
                        gen_hits[g] += 1
                    elif _proper_shaped(pw):
                        head_hits[pw][cls] += 1
                # "<head>-র নাম X" / "নাম X <head>"
                nxt, nxt2 = (toks[i + 1] if i + 1 < n else None), (toks[i + 2] if i + 2 < n else None)
                if nxt and nxt2 and nxt["surface"] in NAMING_WORDS and _proper_shaped(nxt2["surface"]) and w != _stem:
                    naming[nxt2["surface"]] += 1
                    head_hits[nxt2["surface"]][cls] += 1
            else:
                words, j = [], i - 1
                while j >= 0 and len(words) < MAX_PHRASE - 1 and _adjacent(text, toks[j], toks[j + 1]) and _phrase_word_ok(toks[j]["surface"]):
                    words.insert(0, toks[j])
                    j -= 1
                if words:
                    phrase = text[words[0]["start"]:t["start"] + len(_stem)]
                    phrase_count[phrase] += 1
                    phrase_cls[phrase] = cls
    # toponymic endings: a word like শিমুলপুর used as a place (bare, inflected, with motion) is a place name
    locative = Counter()
    for p in passages:
        for t in tokenize(p["plain_text"]):
            for sfx in ("েতে", "তে", "য়", "ে", "ের", "র"):
                w = t["surface"]
                if w.endswith(sfx) and bare[w[: -len(sfx)]]:
                    locative[w[: -len(sfx)]] += 1
                    break
    for w, nb in bare.items():
        if w.endswith(TOPONYM_ENDINGS) and len(w) >= 5 and w not in head_hits and nb + locative[w] >= 3 and (locative[w] or motion[w]):
            head_hits[w]["place"] += 0   # register with zero head hits; accepted below on the toponym rule
    places = {}
    for stem, hits in head_hits.items():
        if norm(stem) in known or norm(stem) in rejected:
            continue
        toponym = stem.endswith(TOPONYM_ENDINGS) and len(stem) >= 5 and (bare[stem] + locative[stem] >= 3) and (locative[stem] or motion[stem] or sum(hits.values()))
        if toponym and not sum(hits.values()):
            hits = Counter({"place": 1})
        total = sum(hits.values())
        if toponym:
            total = max(total, 2)
        # a modifier (ঘন, দূর, সাদা) stands before many different nouns; a name stands before its head
        share = total / max(1, next_content[stem])
        if not naming[stem] and not toponym and (total < 2 or share < 0.4):
            continue
        if not naming[stem] and gen_hits[stem] == total and (total < 3 or share < 0.6):
            continue   # only ever a genitive modifier of a head (স্নানের ঘাট): weak, needs more
        # genitive of a place already seen bare (নদীয়ার -> নদীয়া) is a form of it, not a new name
        g = genitive_stem(stem)
        if g and (bare[g] or g in head_hits):
            continue
        score = total + 2 * naming[stem] + 0.5 * min(motion[stem], 4)
        cls = hits.most_common(1)[0][0]
        conf = min(0.93, 0.62 + 0.08 * math.log(1 + score) + (0.04 if share >= 0.7 else 0))
        ev = [f"with a {cls} head noun ×{sum(head_hits[stem].values())} ({share:.0%} of its uses before a noun)"]
        if toponym:
            ev.append(f"toponymic ending; used in locative/genitive ×{locative[stem]}")
        if naming[stem]:
            ev.append(f"in a naming clause (নাম …) ×{naming[stem]}")
        if motion[stem]:
            ev.append(f"as a destination/source of motion ×{motion[stem]}")
        places[stem] = {"cls": cls, "confidence": round(conf, 3), "head_total": total, "toponym": bool(toponym),
                        "evidence": "Named-head evidence: " + "; ".join(ev) + f"; {bare[stem]} bare occurrence(s)"}
    phrases = {}
    for phrase, count in phrase_count.items():
        if norm(phrase) in known or norm(phrase) in rejected:
            continue
        inner = phrase.split()
        anchored = any(norm(w) in known or w in person_names or w in places for w in inner[:-1])
        # two-word "modifier + head" (উচ্চ আদালত, রাজনৈতিক দল) is a description unless it carries a name
        if anchored or (len(inner) >= 3 and count >= 2):
            conf = min(0.9, 0.66 + 0.06 * math.log(1 + count) + (0.06 if anchored else 0))
            reason = f"Phrase ending in {phrase_cls[phrase]} head '{inner[-1]}' recurs ×{count}"
            if anchored:
                reason += "; contains a known or discovered name"
            phrases[phrase] = {"cls": phrase_cls[phrase], "confidence": round(conf, 3), "evidence": reason, "count": count}
    # a shorter phrase that only ever occurs inside a longer accepted one is dropped
    for short in list(phrases):
        for long in phrases:
            if long != short and long.endswith(" " + short) and phrases[long]["count"] >= phrase_count[short]:
                phrases.pop(short, None)
                break
    return places, phrases
