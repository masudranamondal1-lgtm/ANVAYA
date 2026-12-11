"""Kāraka-based discovery of personal names that no dictionary knows.

Bengali does not capitalise, so a name cannot be recognised by its shape.  What marks a
name is the grammatical *role* it plays, repeatedly, across the text:

  kartā (agent)      X বলল / বলল X / X ভাবল / X এল     -> animate agent of a verb
  karma (object)     X-কে                              -> weak (inanimate nouns take -কে too)
  sambandha (gen.)   X-র সঙ্গে / X-র মা / X-র কাছে       -> possessor + kin/relational word
  title adjacency    X সাহেব / X দিদি, fused X-দাদু / X-বাবু / X-দা
  coordination       দেবব্রত-মেধা                      -> weak
  vocative           'দেব, ...'                         -> weak
and, against a name, the grammar of common nouns: classifier/plural forms (কথাটা, ছেলেগুলো)
and a preceding determiner or adjective (এই কথা, বড় মানুষ).

`discover_names` makes one pass over the whole document, keeps a per-word tally of these frames
and returns the words whose evidence is strong enough.  The engine then proposes every occurrence
of such a word (also in -কে / -র / -ের / -দের forms, with the suffix left out of the span), which
is how a name like সুজাতা is found even where its own sentence gives little evidence.
"""
import math
import re
from collections import Counter, defaultdict

from .morphology.compound_analyzer import is_function_word
from .morphology.exceptions import CLASSIFIERS, HEAD_NOUNS, TITLES
from .morphology.lexicon import (DETERMINERS_ADJ, FUSED_TITLES, FUSED_TITLES_SHORT, GENERIC_ANIMATE_VERBS,
                                 GENERIC_NOUNS, INTERJECTIONS, KIN_AND_RELATIONAL, OFFICE_ROLES,
                                 SPEECH_MENTAL_VERBS)
from .morphology.verb_analyzer import is_verb

WEIGHTS = {"agent_speech": 3.0, "agent_action": 1.0, "title_adjacent": 3.0, "fused_title": 3.0,
           "karma": 1.0, "possessor_relational": 1.5, "coordination": 1.5, "vocative": 1.0}
CLASS_SUFFIXES = ("টা", "টি", "গুলো", "গুলি", "খানা", "খানি", "রা")
VOWEL_SIGNS = "ািীুূ"
MIN_SCORE = 3.0
OCCURRENCE_SUFFIXES = ("দের", "কে", "ের", "র", "ও", "ই")   # forms in which an accepted name is proposed
_ALL_HEADS = {w for words in HEAD_NOUNS.values() for w in words}
_QUOTE_OPEN = "'\"‘“—–-(["


def decompose(word: str):
    """[(stem, kind)] readings of a token: bare, objective (-কে), genitive (-র/-ের/-দের)."""
    out = [(word, "bare")]
    if word.endswith("দের") and len(word) > 4:
        out.append((word[:-3], "gen"))
    if word.endswith("কে") and len(word) > 3:
        out.append((word[:-2], "karma"))
    if word.endswith("ের") and len(word) > 4:
        out.append((word[:-2], "gen"))
    if word.endswith("র") and len(word) > 3 and word[-2] in VOWEL_SIGNS:
        out.append((word[:-1], "gen"))
    return out


def _plain_function_or_generic(word: str) -> bool:
    return is_function_word(word) or word in GENERIC_NOUNS or word in INTERJECTIONS


def _name_shaped(word: str) -> bool:
    if len(word) < 3 or _plain_function_or_generic(word) or word in TITLES or word in OFFICE_ROLES:
        return False
    # pronoun/adverb/generic noun carrying a clitic or case ending: আমাকেও, নিজেকে, এটাই, ভাষায়
    for sfx in ("ই", "ও", "কে", "কেই", "কেও", "র", "ের", "য়", "তে", "ে", "দের"):
        if word.endswith(sfx) and len(word) > len(sfx) and _plain_function_or_generic(word[: -len(sfx)]):
            return False
    if word.endswith("ে") and len(word) >= 3 and not word.endswith("্যে"):
        return False   # participles and locatives: ভেবে, গিয়ে, উঠে  (but বাঁড়ুয্যে, চাটুজ্যে are surnames)
    if word.endswith(("ের", "দের", "েই", "েও")):
        return False   # genitive of some other noun, or participle + clitic: নীলকুঠির, স্কুলের, এসেই
    if word.endswith(("ই", "ও")) and len(word) > 4 and not _name_shaped(word[:-1]):
        return False
    if word.endswith("তে") or word.endswith("তেই"):   # infinitives: যেতে, খুঁজতে
        return False
    if word in INTERJECTIONS or word in _ALL_HEADS or is_verb(word):
        return False
    return not any(word.endswith(sfx) and len(word) > len(sfx) + 1 for sfx in CLASS_SUFFIXES[:-1])


def _adjacent(text, a, b):
    return text[a["end"]:b["start"]].strip(" \t\r\n") == ""


class Evidence:
    __slots__ = ("frames", "bare", "gen", "neg", "forms", "fused_full")

    def __init__(self):
        self.frames = Counter()
        self.bare = 0
        self.gen = 0
        self.neg = 0
        self.forms = set()
        self.fused_full = Counter()

    def score(self):
        return sum(WEIGHTS[k] * n for k, n in self.frames.items()) + (0.5 * self.gen if self.bare else 0)


def discover_names(passages, tokenize, norm, known: dict, rejected=frozenset()):
    """Return {stem: {"score", "frames", "bare", "confidence"}} for words that behave like personal names."""
    ev = defaultdict(Evidence)
    class_forms = defaultdict(int)
    for p in passages:
        text = p["plain_text"]
        toks = tokenize(text)
        n = len(toks)
        for i, t in enumerate(toks):
            w = t["surface"]
            prev = toks[i - 1] if i else None
            nxt = toks[i + 1] if i + 1 < n else None
            # --- classifier / plural forms of a stem count against it ----------------------------
            for sfx in CLASS_SUFFIXES:
                if w.endswith(sfx) and len(w) > len(sfx) + 1:
                    class_forms[w[: -len(sfx)]] += 1
            # --- fused honorific/kinship endings -------------------------------------------------
            for stem, kind in decompose(w):
                if kind != "bare":
                    ev[stem].gen += 1 if kind == "gen" else 0
                    if kind == "karma" and _name_shaped(stem):
                        ev[stem].frames["karma"] += 1
                        ev[stem].forms.add(kind)
                    if kind == "gen" and _name_shaped(stem) and nxt and _adjacent(text, t, nxt) and nxt["surface"] in KIN_AND_RELATIONAL:
                        ev[stem].frames["possessor_relational"] += 1
                    continue
                for title in sorted(FUSED_TITLES + FUSED_TITLES_SHORT, key=len, reverse=True):
                    if stem.endswith(title) and len(stem) - len(title) >= 3:   # longest title only
                        base = stem[: -len(title)]
                        if _name_shaped(base) and not base.endswith("\u09cd"):
                            e = ev[base]
                            e.frames["fused_title"] += 1
                            e.fused_full[stem] += 1
                            e.forms.add("fused" if title not in FUSED_TITLES_SHORT else "fused_short")
                        break
            # --- bare token frames ---------------------------------------------------------------
            if not _name_shaped(w):
                continue
            e = ev[w]
            e.bare += 1
            if nxt and _adjacent(text, t, nxt):
                v = nxt["surface"]
                if v in SPEECH_MENTAL_VERBS:
                    e.frames["agent_speech"] += 1
                elif v in GENERIC_ANIMATE_VERBS:
                    e.frames["agent_action"] += 1
                elif v in TITLES:
                    e.frames["title_adjacent"] += 1
            if prev and _adjacent(text, prev, t) and prev["surface"] in SPEECH_MENTAL_VERBS and prev["surface"] not in ("জিজ্ঞেস",):
                e.frames["agent_speech"] += 1  # dialogue tag after the quotation: বলল দেবব্রত
            if prev and prev["surface"] in DETERMINERS_ADJ and _adjacent(text, prev, t):
                e.neg += 1
            if prev and text[prev["end"]:t["start"]] == "-" and _name_shaped(prev["surface"]):
                e.frames["coordination"] += 1
            if nxt and text[t["end"]:nxt["start"]] == "-" and _name_shaped(nxt["surface"]):
                e.frames["coordination"] += 1
            before = text[max(0, t["start"] - 1):t["start"]]
            if (not prev or before in _QUOTE_OPEN or text[prev["end"]:t["start"]].strip() in ("'", '"', "‘", "“", "—")) and text[t["end"]:t["end"] + 1] == ",":
                e.frames["vocative"] += 1
    found = {}
    for stem, e in ev.items():
        # genitive of a word that also occurs bare (নীলকুঠির -> নীলকুঠি) is not a separate name
        if stem.endswith("র") and len(stem) > 3 and stem[-2] in VOWEL_SIGNS + "েোৈৌ" and ev.get(stem[:-1]) is not None and ev[stem[:-1]].bare:
            continue
        if norm(stem) in known or norm(stem) in rejected or e.bare == 0 and not e.fused_full:
            continue
        if class_forms.get(stem, 0) >= 1 and e.score() < 12:
            continue
        if e.bare and e.neg / e.bare > 0.15:
            continue
        # a short honorific (সুনীল+দা) needs the base to be seen on its own as well
        if e.frames["fused_title"] and e.forms <= {"fused_short"} and e.bare < 2:
            continue
        s = e.score()
        strong = e.frames["agent_speech"] + e.frames["title_adjacent"] + e.frames["fused_title"]
        if s >= MIN_SCORE and (strong >= 1 or len(e.frames) >= 3):
            conf = min(0.95, 0.62 + 0.07 * math.log(1 + s))
            corroborated = (len(e.frames) >= 2 or e.frames["fused_title"] >= 2 or e.frames["title_adjacent"] >= 2
                            or e.frames["agent_speech"] >= 3)
            if not corroborated:
                conf = min(conf, 0.65)   # one kind of evidence only: keep, but below the default review threshold
            found[stem] = {"score": s, "frames": dict(e.frames), "bare": e.bare, "gen": e.gen,
                           "confidence": round(conf, 3), "fused": dict(e.fused_full)}
    # forms of a name (মেধাও, গৌতমকে) are readings of it, not separate names - also when the base
    # itself was excluded (known, suppressed or rejected), so the base must never resurface as মেধাও
    for stem in list(found):
        for sfx in OCCURRENCE_SUFFIXES:
            base = stem[: -len(sfx)]
            if stem.endswith(sfx) and len(base) >= 2 and (base in found or norm(base) in known or norm(base) in rejected
                                                         or (base in ev and ev[base].bare >= ev[stem].bare)):
                del found[stem]
                break
    return found


FRAME_LABELS = {"agent_speech": "agent of speech/cognition verbs", "agent_action": "agent of action verbs",
                "title_adjacent": "before a title", "fused_title": "fused with a kin-title/honorific",
                "karma": "objective -কে", "possessor_relational": "possessor of kin/relational word",
                "coordination": "hyphen-coordinated with another name", "vocative": "address form"}


def describe(info) -> str:
    parts = [f"{FRAME_LABELS[k]} ×{n}" for k, n in sorted(info["frames"].items(), key=lambda kv: -kv[1])]
    return "Kāraka evidence: " + "; ".join(parts) + f"; {info['bare']} bare occurrence(s)"


def token_readings(word: str, names: dict):
    """If `word` is an accepted name (bare or with a nominal suffix), return (stem, suffix)."""
    if word in names:
        return word, ""
    for sfx in OCCURRENCE_SUFFIXES:
        if word.endswith(sfx) and len(word) - len(sfx) >= 2 and word[: -len(sfx)] in names:
            stem = word[: -len(sfx)]
            if sfx == "র" and stem[-1] not in VOWEL_SIGNS:
                continue
            return stem, sfx
    return None
