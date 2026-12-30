"""Rules that propose analysis for a passage. Every proposal names its rule and gives its reason, and
nothing is accepted until the researcher says so. Counted facts (length, letters in a line) come from
the same place, marked as counted.

A suggester takes a passage and returns proposals:
    {level, start, end, category, value, why}
Methods name the suggesters they use ("suggest" in the method file).
"""
from __future__ import annotations

import re

from modules import segment, verbs
from modules.linguistics import tokenize_with_offsets
from utils.search_form import search_form as _f

COUNTED = {"sentence_length", "line_letters"}
_LONG, _SHORT = 25, 5


def _set(words: str) -> frozenset:
    return frozenset(_f(w) for w in words.split())


def _tok(text, s=0, e=None):
    return [(t.normalised, s + t.start, s + t.end) for t in tokenize_with_offsets(text[s:e])]


def _p(level, s, e, category, value, why):
    return {"level": level, "start": s, "end": e, "category": category, "value": value, "why": why}


# ---------------------------------------------------------------- language, grammar, verb
_SADHU = _set("তাহার তাহারা তাহাকে তাঁহার তাঁহারা তাঁহাকে যাহা যাহার যাহারা তাহা ইহা ইহার উহা উহার কাহার কাহাকে ইহারা উহারা তাহাদের তাহাদিগকে হইতে নাই অদ্য কহিলেন কহিল তথাপি")
_CHALIT = _set("তার তারা তাকে তাঁর তাঁরা তাঁকে যার এর ওর এরা ওরা তাদের ওদের এদের থেকে নেই কেউ")


def register(text, raw=None):
    sadhu, chalit = [], []
    for w, s, e in _tok(text):
        v = verbs.analyse(w)
        r = v["register"] if v else None
        if w in _SADHU or r == "sadhu":
            sadhu.append(text[s:e])
        elif w in _CHALIT or (r == "chalit" and not (v["tense"] == "present_simple" and v["non_finite"])):
            chalit.append(text[s:e])
    if len(sadhu) + len(chalit) < 2:
        return []
    value = "sadhu" if len(sadhu) >= 4 * len(chalit) else "chalit" if len(chalit) >= 4 * len(sadhu) else "mixed"
    return [_p("paragraph", None, None, "register", value, f"সাধু {len(sadhu)}: {' '.join(sadhu[:4])} · চলিত {len(chalit)}: {' '.join(chalit[:4])}")]


_SUBORDINATE = {"relative", "conditional", "temporal", "causal", "nominal"}


def sentence_type(text, raw=None):
    out = []
    for s, e in segment.sentences(text):
        parts = segment.clauses(text, s, e)
        finite = sum(1 for w, _a, _b in _tok(text, s, e) if (v := verbs.analyse(w)) and v["tense"])
        dependent = [p for p in parts if p[2] in _SUBORDINATE]
        if dependent:
            out.append(_p("sentence", s, e, "sentence_type", "complex", dependent[0][3]))
        elif sum(p[2] == "main" for p in parts) > 1:
            out.append(_p("sentence", s, e, "sentence_type", "compound", next(p[3] for p in parts[1:] if p[2] == "main")))
        elif finite == 1:
            out.append(_p("sentence", s, e, "sentence_type", "simple", "one finite verb"))
    return out


_ASK = _set("কি কী কে কেন কোথায় কখন কবে কীভাবে কিভাবে কেমন কত কোন কোন্ কার কাকে")


def sentence_mood(text, raw=None):
    out = []
    for s, e in segment.sentences(text):
        end = text[s:e].rstrip("”’\"') ")
        if end.endswith("?"):
            out.append(_p("sentence", s, e, "sentence_mood", "question", "?"))
        elif end.endswith("!"):
            out.append(_p("sentence", s, e, "sentence_mood", "exclamation", "!"))
        else:
            words = _tok(text, s, e)
            v = verbs.analyse(words[-1][0]) if words else None
            if v and v["tense"] == "imperative":
                out.append(_p("sentence", s, e, "sentence_mood", "command", text[words[-1][1]:words[-1][2]]))
    return out


def clauses(text, raw=None):
    return [_p("clause", a, b, "clause_type", kind, why or "a verb of its own")
            for s, e in segment.sentences(text) for a, b, kind, why in segment.clauses(text, s, e)]


def verb_forms(text, raw=None):
    out = []
    for w, s, e in _tok(text):
        v = verbs.analyse(w)
        if not v:
            continue
        both = v["tense"] and v["non_finite"]
        if both:                                                 # করে: decided by what follows it
            rest = text[e:].lstrip()
            final = not rest or rest[0] in "।?!;—" or rest.startswith((_f("না"), _f("নি")))
            if final:
                out.append(_p("word", s, e, "tense", v["tense"], f"{v['stem']}- at the end of the sentence"))
            else:
                out.append(_p("word", s, e, "non_finite", v["non_finite"], f"{v['stem']}- before the end of the sentence"))
        elif v["tense"]:
            out.append(_p("word", s, e, "tense", v["tense"], f"{v['stem']}- + ending"))
        else:
            out.append(_p("word", s, e, "non_finite", v["non_finite"], f"{v['stem']}- + ending"))
        if v["honorific"] and v["tense"]:
            out.append(_p("word", s, e, "honorific", v["honorific"], f"{v['stem']}- + ending"))
    return out


_LIGHT = ("ফেল", "দি", "দে", "নি", "নে", "উঠ", "ওঠ", "পড়", "যা", "আস", "এস", "থাক", "রাখ", "বস", "তুল", "তোল", "ছাড়", "চল", "গে", "গি")
_LIGHT = frozenset(_f(x) for x in _LIGHT)


def compound_verbs(text, raw=None):
    toks, out = _tok(text), []
    for (w1, s, e1), (w2, s2, e) in zip(toks, toks[1:]):
        if text[e1:s2].strip():
            continue
        a, b = verbs.analyse(w1), verbs.analyse(w2)
        if a and b and a["non_finite"] == "perfective" and b["tense"] and (b["stem"] in _LIGHT or b["stem"] in (_f("গেল"), _f("গেলেন"), _f("এল"))):
            out.append(_p("phrase", s, e, "compound_verb", "compound", f"{text[s:e1]} + {text[s2:e]}"))
    return out


_BE = _set("হয় হল হলো হয়েছে হয়েছিল হবে হচ্ছে হচ্ছিল হত হতো হইল হইয়াছে হইয়াছিল হইবে হইতেছে হইত")


def passive(text, raw=None):
    out = []
    for s, e in segment.sentences(text):
        toks = _tok(text, s, e)
        for i, (w, a, b) in enumerate(toks):
            v = verbs.analyse(w)
            if w in _BE and i and (p := verbs.analyse(toks[i - 1][0])) and p["non_finite"] == "verbal_noun" and w not in _set("হবে হইবে"):
                out.append(_p("sentence", s, e, "voice", "passive", text[toks[i - 1][1]:b]))
                break
            if v and v["causative"] and v["tense"]:
                out.append(_p("sentence", s, e, "voice", "causative", text[a:b]))
                break
    return out


# ---------------------------------------------------------------- style
def sentence_length(text, raw=None):
    out = []
    for s, e in segment.sentences(text):
        n = len(_tok(text, s, e))
        if n <= _SHORT or n > _LONG:
            out.append(_p("sentence", s, e, "length", "short" if n <= _SHORT else "long", f"{n} words"))
    return out


def repetition(text, raw=None):
    toks, out = _tok(text), []
    for (w1, s, e1), (w2, s2, e) in zip(toks, toks[1:]):
        if w1 == w2 and len(w1) > 1 and not text[e1:s2].strip(" -–"):
            out.append(_p("phrase", s, e, "repetition", "doubling", text[s:e]))
    sents = [(s, e, _tok(text, s, e)) for s, e in segment.sentences(text)]
    for (s0, e0, a), (s, e, b) in zip(sents, sents[1:]):
        if len(a) > 2 and len(b) > 2:
            if a[0][0] == b[0][0] and a[1][0] == b[1][0]:
                out.append(_p("sentence", s, e, "repetition", "anaphora", text[b[0][1]:b[1][2]]))
            elif a[-1][0] == b[-1][0] and a[-2][0] == b[-2][0]:
                out.append(_p("sentence", s, e, "repetition", "epistrophe", text[b[-2][1]:b[-1][2]]))
    return out


_LIKE = _set("মতো মত মতন ন্যায় সদৃশ তুল্য যেন সমান")


def simile(text, raw=None):
    out = []
    for s, e in segment.sentences(text):
        hit = next(((a, b) for w, a, b in _tok(text, s, e) if w in _LIKE), None)
        if hit:
            out.append(_p("sentence", s, e, "figure", "simile", text[hit[0]:hit[1]]))
    return out


# ---------------------------------------------------------------- narrative
_SAY = _set("বলল বললেন বলে বলেন বলছে বলছেন বলেছিল বলেছিলেন বলিল বলিলেন কহিল কহিলেন জিজ্ঞেস জিজ্ঞাসা শুধাল শুধালেন বলত বলতেন উত্তর জানাল জানালেন চেঁচিয়ে ডাকল ডাকলেন")
_THINK = _set("ভাবল ভাবলেন ভাবে ভাবছে ভাবছিল ভাবত ভাবিল ভাবিলেন")


def speech(text, raw=None):
    out = []
    dash = bool(re.match(r"\s*[—–-]\s*\S", text))
    for i, (s, e) in enumerate(segment.sentences(text)):
        body = text[s:e]
        words = {w for w, _a, _b in _tok(text, s, e)}
        quoted = re.search(r"[“\"‘'][^”\"’']{2,}[”\"’']", body)
        if quoted or (dash and i == 0):
            out.append(_p("sentence", s, e, "speech", "direct", "quotation marks" if quoted else "opens with a dash"))
        elif words & _SAY and _f("যে") in words:
            out.append(_p("sentence", s, e, "speech", "indirect", next(iter(sorted(words & _SAY))) + " … যে"))
        elif words & _THINK:
            out.append(_p("sentence", s, e, "speech", "inner", next(iter(sorted(words & _THINK)))))
    return out


# ---------------------------------------------------------------- argument
_ROLE = [("premise", "কারণ কেননা যেহেতু because since"), ("conclusion", "সুতরাং অতএব কাজেই ফলে তাই therefore thus hence"),
         ("objection", "কিন্তু অথচ তবু তথাপি তবে however but yet"), ("example", "যেমন উদাহরণ উদাহরণস্বরূপ"), ("condition", "যদি if")]
_ROLE = [(k, _set(v)) for k, v in _ROLE]


def connectives(text, raw=None):
    out = []
    for s, e in segment.sentences(text):
        toks = _tok(text, s, e)
        for i, (w, a, b) in enumerate(toks):
            role = next((k for k, words in _ROLE if w in words), None)
            if role and (i < 2 or role in ("premise", "condition")):
                out.append(_p("sentence", s, e, "role", role, text[a:b]))
                break
    return out


_MARK = [("proposal", ("প্রস্তাব", "করা উচিত", "করা দরকার", "প্রয়োজন", "হওয়া উচিত", "I propose", "we propose", "should be")),
         ("hypothesis", ("অনুমান করা", "ধরে নেওয়া", "সম্ভবত", "হতে পারে যে", "hypothes", "it may be that")),
         ("concession", ("এ কথা ঠিক", "একথা ঠিক", "অস্বীকার করা যায় না", "সত্য বটে", "admittedly", "granted")),
         ("claim", ("আমার মতে", "মনে করি", "মনে হয়", "বলা যায়", "দাবি", "দেখা যায় যে", "প্রমাণ করে", "স্পষ্ট যে", "I argue", "we argue", "this shows")),
         ("question", ("প্রশ্ন হল", "প্রশ্ন হলো", "প্রশ্নটি", "প্রশ্ন এই"))]
_MARK = [(k, [(_f(x).lower(), x) for x in v]) for k, v in _MARK]


def claim_markers(text, raw=None):
    out = []
    for s, e in segment.sentences(text):
        body = _f(text[s:e]).lower()
        for kind, words in _MARK:
            hit = next((shown for w, shown in words if w in body), None)
            if hit:
                out.append(_p("sentence", s, e, "kind", kind, hit))
                break
    return out


_CALL = _set("হে ওগো ওরে ওহে হায় রে ওলো অয়ি আহা")


def rhetoric(text, raw=None):
    out = []
    in_speech = bool(re.match(r"\s*[—–-]", text))
    for s, e in segment.sentences(text):
        toks = _tok(text, s, e)
        if toks and toks[0][0] in _CALL:
            out.append(_p("sentence", s, e, "device", "address", text[toks[0][1]:toks[0][2]]))
        elif text[s:e].rstrip().endswith("?") and not in_speech and not re.search(r"[“\"‘]", text[s:e]):
            out.append(_p("sentence", s, e, "device", "rhetorical_question", "a question outside speech; keep it only if no answer is expected"))
    return out


# ---------------------------------------------------------------- time, quotation
_TIME = [("part_of_day", "সকাল সকালে ভোর ভোরে দুপুর দুপুরে বিকেল বিকেলে সন্ধ্যা সন্ধ্যায় সন্ধে রাত রাতে রাত্রি রাত্রে মাঝরাতে"),
         ("season", "গ্রীষ্ম গ্রীষ্মে বর্ষা বর্ষায় শরৎ শরতে হেমন্ত হেমন্তে শীত শীতে বসন্ত বসন্তে বৈশাখ বৈশাখে জ্যৈষ্ঠ আষাঢ় আষাঢ়ে শ্রাবণ শ্রাবণে ভাদ্র আশ্বিন কার্তিক অগ্রহায়ণ অঘ্রান পৌষ মাঘ ফাল্গুন ফাল্গুনে চৈত্র চৈত্রে জানুয়ারি ফেব্রুয়ারি মার্চ এপ্রিল জুন জুলাই আগস্ট সেপ্টেম্বর অক্টোবর নভেম্বর ডিসেম্বর"),
         ("relative", "আজ গতকাল আগামীকাল পরশু এখন তখন পরদিন সেদিন একদা একদিন পরে আগে"), ("habitual", "রোজ প্রতিদিন সর্বদা সবসময় প্রায়ই মাঝেমাঝে")]
_TIME = [(k, _set(v)) for k, v in _TIME]


def time_words(text, raw=None):
    out = []
    toks = _tok(text)
    for i, (w, s, e) in enumerate(toks):
        nxt = toks[i + 1][0] if i + 1 < len(toks) else ""
        if re.fullmatch(r"(1[0-9]{3}|20[0-9]{2}|১[০-৯]{3}|২০[০-৯]{2})", w):
            out.append(_p("word", s, toks[i + 1][2] if nxt in _set("সাল সালে সালের বঙ্গাব্দ বঙ্গাব্দে খ্রিস্টাব্দ খ্রিস্টাব্দে") else e, "time", "date", "a year"))
            continue
        kind = next((k for k, words in _TIME if w in words), None)
        if kind:
            out.append(_p("word", s, e, "time", kind, text[s:e]))
    return out


def quotations(text, raw=None):
    return [_p("phrase", m.start(), m.end(), "kind", "quotation", "quotation marks") for m in re.finditer(r"“[^”]{8,}”|‘[^’]{8,}’|\"[^\"]{8,}\"", text)
            if not re.match(r"\s*[,—-]?\s*(বলল|বললেন|বলে)", text[m.end():])]


# ---------------------------------------------------------------- verse
def letters(line: str) -> int:
    """Written letters (অক্ষর): each consonant with everything joined to it, and each full vowel, is one."""
    n, joined = 0, False
    for ch in _f(line):
        if "\u0985" <= ch <= "\u0994" or "\u0995" <= ch <= "\u09b9" or ch == "\u09ce":
            n += 0 if joined else 1
            joined = False
        elif ch == "\u09cd":
            joined = True
        elif ch not in "\u09bc":
            joined = False
    return n


def _is_verse(text, raw) -> list:
    ls = segment.lines(text, raw)
    return ls if len(ls) > 1 and sum(e - s for s, e in ls) / len(ls) < 70 else []


def line_letters(text, raw=None):
    return [_p("line", s, e, "letters", str(letters(text[s:e])), "counted") for s, e in _is_verse(text, raw)]


def _ending(line: str) -> str:
    toks = _tok(line)
    if not toks:
        return ""
    w = toks[-1][0]
    m = re.search(r"([\u0995-\u09b9]\u09bc?[\u09be-\u09cc]?[\u0982\u0983]?|[\u0985-\u0994\u09ce])$", w)
    if not m:
        return ""
    tail = m.group(1)
    if len(tail.replace("\u09bc", "")) == 1 and m.start() > 0:   # ends in a consonant sound: the vowel before it must agree too
        before = re.search(r"([\u09be-\u09cc]|[\u0995-\u09b9])$", w[:m.start()].rstrip("\u09bc\u0981"))
        vowel = before.group(1) if before and "\u09be" <= before.group(1) <= "\u09cc" else "অ"
        return vowel + tail
    return tail


def rhyme(text, raw=None):
    ls = _is_verse(text, raw)
    ends = [_ending(text[s:e]) for s, e in ls]
    out = []
    for i, (s, e) in enumerate(ls):
        mate = next((j for j in (i - 1, i + 1, i - 2, i + 2, i - 3, i + 3) if 0 <= j < len(ls) and ends[i] and ends[j] == ends[i]
                     and _tok(text[slice(*ls[j])])[-1][0] != _tok(text[s:e])[-1][0]), None)
        if mate is not None:
            out.append(_p("line", s, e, "rhyme", "rhymes", f"-{ends[i]}, line {mate + 1}"))
    return out


SUGGESTERS = {f.__name__: f for f in (register, sentence_type, sentence_mood, clauses, verb_forms, compound_verbs, passive, sentence_length, repetition,
                                      simile, speech, connectives, claim_markers, rhetoric, time_words, quotations, line_letters, rhyme)}
