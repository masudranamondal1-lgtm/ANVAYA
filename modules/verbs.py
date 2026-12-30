"""Bengali verb forms, read from their endings.

`analyse(word)` proposes tense, non-finite form, honorific and register for one written word, or None.
It is a table of endings checked against a list of common stems, not a parser: একই রূপের একাধিক অর্থ
থাকতে পারে (করে = 'does' or 'having done'), so both readings are given and the researcher decides.
"""
from __future__ import annotations

from functools import lru_cache

from utils.search_form import search_form as _f

# Stems as they stand before an ending, with their vowel changes.
STEMS = frozenset(_f(x) for x in """
কর বল দেখ শুন শোন চল চাল ধর মার পার জান থাক রাখ আন ডাক লাগ পড় ছাড় বাড় ভাঙ কাট কাঁদ হাস ভাস বাঁচ নাচ খুঁজ খোঁজ বুঝ বোঝ মুছ মোছ উঠ ওঠ ফুট ফোট
ছুট ছোট ডুব ডোব ঘুর ঘোর ফির ফের ফেল মেল খেল লিখ লেখ শিখ শেখ মিল জিত হার গড় চড় নড় সর মর ঝর ভর বস বোস আস এস এসে ঢুক ঢোক থাম নাম জাগ ভাগ মাখ চাখ
জ্বল জ্বাল টান তুল তোল খুল খোল ভুল ভোল দুল দোল ঝুল ঝোল কিন কেন চিন চেন ছিঁড় ছেঁড় পুড় পোড় উড় ওড় জুড় জোড় বাঁধ সাধ কাঁপ চাপ মাপ ঢাক ভাব ডর পাঠা দাঁড়া
বেড়া তাকা হারা ঘুমা পালা খাওয়া শোয়া নাওয়া এগো পেরো বেরো ফুরো বের ধুক শো সাজ বাজ রচ পৌঁছ পৌঁছা জড়া ছড়া কামড়া দৌড়া কম
খা যা পা চা গা না দি দে নি নে হ হো র শু ধু ধো ছুঁ ছোঁ খে পে চে গে গি বহ রহ কহ সহ বই কই রই সই লহ
বেঁধ কেঁদ হেস ভেস বেঁচ নেচ কেট ফেট ডেক রেখ মের ছেড় বেড় জেগ ভেঙ টেন এন জেন কেঁপ বেজ সেজ চেপ মেপ ঢেক নেম থেম হেঁট মেখ চেখ লেগ হাঁট ফাট পাক পেক গল জম শুয় মেন মান ডিঙ সামল
""".split())

# (ending, tense, honorific, register). Longest first at lookup. None = not decided by the ending.
_FINITE = [
    # sadhu
    ("িতেছিলেন", "past_continuous", "honoured", "sadhu"), ("িতেছিলাম", "past_continuous", None, "sadhu"), ("িতেছিল", "past_continuous", None, "sadhu"),
    ("িতেছেন", "present_continuous", "honoured", "sadhu"), ("িতেছি", "present_continuous", None, "sadhu"), ("িতেছে", "present_continuous", None, "sadhu"), ("িতেছ", "present_continuous", "familiar", "sadhu"),
    ("িয়াছিলেন", "past_perfect", "honoured", "sadhu"), ("িয়াছিলাম", "past_perfect", None, "sadhu"), ("িয়াছিল", "past_perfect", None, "sadhu"),
    ("িয়াছেন", "present_perfect", "honoured", "sadhu"), ("িয়াছি", "present_perfect", None, "sadhu"), ("িয়াছে", "present_perfect", None, "sadhu"), ("িয়াছ", "present_perfect", "familiar", "sadhu"),
    ("িলেন", "past_simple", "honoured", "sadhu"), ("িলাম", "past_simple", None, "sadhu"), ("িল", "past_simple", None, "sadhu"),
    ("িবেন", "future", "honoured", "sadhu"), ("িবে", "future", None, "sadhu"), ("িব", "future", None, "sadhu"),
    ("িতেন", "past_habitual", "honoured", "sadhu"), ("িতাম", "past_habitual", None, "sadhu"), ("িত", "past_habitual", None, "sadhu"),
    # chalit
    ("েছিলেন", "past_perfect", "honoured", "chalit"), ("েছিলাম", "past_perfect", None, "chalit"), ("েছিলে", "past_perfect", "familiar", "chalit"), ("েছিলি", "past_perfect", "intimate", "chalit"), ("েছিল", "past_perfect", None, "chalit"), ("েছিলো", "past_perfect", None, "chalit"),
    ("য়েছিলেন", "past_perfect", "honoured", "chalit"), ("য়েছিলাম", "past_perfect", None, "chalit"), ("য়েছিলে", "past_perfect", "familiar", "chalit"), ("য়েছিল", "past_perfect", None, "chalit"),
    ("য়েছেন", "present_perfect", "honoured", "chalit"), ("য়েছি", "present_perfect", None, "chalit"), ("য়েছে", "present_perfect", None, "chalit"), ("য়েছ", "present_perfect", "familiar", "chalit"), ("য়েছো", "present_perfect", "familiar", "chalit"), ("য়েছিস", "present_perfect", "intimate", "chalit"),
    ("েছেন", "present_perfect", "honoured", "chalit"), ("েছি", "present_perfect", None, "chalit"), ("েছে", "present_perfect", None, "chalit"), ("েছ", "present_perfect", "familiar", "chalit"), ("েছো", "present_perfect", "familiar", "chalit"), ("েছিস", "present_perfect", "intimate", "chalit"),
    ("চ্ছিলেন", "past_continuous", "honoured", "chalit"), ("চ্ছিলাম", "past_continuous", None, "chalit"), ("চ্ছিলে", "past_continuous", "familiar", "chalit"), ("চ্ছিল", "past_continuous", None, "chalit"),
    ("ছিলেন", "past_continuous", "honoured", "chalit"), ("ছিলাম", "past_continuous", None, "chalit"), ("ছিলে", "past_continuous", "familiar", "chalit"), ("ছিল", "past_continuous", None, "chalit"),
    ("চ্ছেন", "present_continuous", "honoured", "chalit"), ("চ্ছি", "present_continuous", None, "chalit"), ("চ্ছে", "present_continuous", None, "chalit"), ("চ্ছ", "present_continuous", "familiar", "chalit"), ("চ্ছো", "present_continuous", "familiar", "chalit"), ("চ্ছিস", "present_continuous", "intimate", "chalit"),
    ("ছেন", "present_continuous", "honoured", "chalit"), ("ছি", "present_continuous", None, "chalit"), ("ছে", "present_continuous", None, "chalit"), ("ছ", "present_continuous", "familiar", "chalit"), ("ছো", "present_continuous", "familiar", "chalit"), ("ছিস", "present_continuous", "intimate", "chalit"),
    ("লেন", "past_simple", "honoured", "chalit"), ("লাম", "past_simple", None, "chalit"), ("লো", "past_simple", None, "chalit"), ("ল", "past_simple", None, "chalit"), ("লি", "past_simple", "intimate", "chalit"),
    ("বেন", "future", "honoured", "chalit"), ("বে", "future", None, "chalit"), ("বো", "future", None, "chalit"), ("ব", "future", None, "chalit"), ("বি", "future", "intimate", "chalit"),
    ("তেন", "past_habitual", "honoured", "chalit"), ("তাম", "past_habitual", None, "chalit"), ("ত", "past_habitual", None, "chalit"), ("তো", "past_habitual", None, "chalit"), ("তিস", "past_habitual", "intimate", "chalit"),
    ("েন", "present_simple", "honoured", None), ("ন", "present_simple", "honoured", None), ("িস", "present_simple", "intimate", None), ("য়", "present_simple", None, None), ("ে", "present_simple", None, None), ("ি", "present_simple", None, None),
    ("ুন", "imperative", "honoured", None), ("ুক", "imperative", None, None), ("ো", "imperative", "familiar", None), ("িও", "imperative", "familiar", None), ("বেন না", "imperative", None, None),
]
_NON_FINITE = [
    ("িয়া", "perfective", "sadhu"), ("িলে", "conditional", "sadhu"), ("িতে", "infinitive", "sadhu"), ("িবার", "verbal_noun", "sadhu"),
    ("িয়ে", "perfective", "chalit"), ("য়ে", "perfective", "chalit"), ("ে", "perfective", "chalit"), ("লে", "conditional", "chalit"), ("তে", "infinitive", "chalit"),
    ("বার", "verbal_noun", None), ("া", "verbal_noun", None), ("ওয়া", "verbal_noun", None), ("ানো", "verbal_noun", None), ("নো", "verbal_noun", None), ("ার", "verbal_noun", None), ("ওয়ার", "verbal_noun", None),
]
# verbs in -ানো (দাঁড়ানো, দেখানো) put ি before these endings: দাঁড়িয়েছে, দেখিয়ে
_FINITE += [("ি" + a, b, c, d) for a, b, c, d in _FINITE if _f(a).startswith(_f("য়েছ"))]
_FINITE = sorted(((_f(a), b, c, d) for a, b, c, d in _FINITE), key=lambda x: -len(x[0]))
_CAUSATIVE_SIGN = _f("িয়ে")
_CAUSATIVES = frozenset(_f(x) for x in ("খাওয়া", "শোয়া", "নাওয়া"))
_NON_FINITE = sorted(((_f(a), b, c) for a, b, c in _NON_FINITE), key=lambda x: -len(x[0]))

# Whole forms the table would miss or misread.
_WHOLE = {_f(k): v for k, v in {
    "ছিল": ("past_simple", None, None), "ছিলেন": ("past_simple", "honoured", None), "ছিলাম": ("past_simple", None, None), "ছিলে": ("past_simple", "familiar", None),
    "আছে": ("present_simple", None, None), "আছেন": ("present_simple", "honoured", None), "আছি": ("present_simple", None, None), "আছ": ("present_simple", "familiar", None), "আছো": ("present_simple", "familiar", None),
    "নেই": ("present_simple", None, "chalit"), "নাই": ("present_simple", None, "sadhu"), "গেল": ("past_simple", None, "chalit"), "গেলেন": ("past_simple", "honoured", "chalit"), "এল": ("past_simple", None, "chalit"), "এলো": ("past_simple", None, "chalit"), "এলেন": ("past_simple", "honoured", "chalit"),
    "হলো": ("past_simple", None, "chalit"), "হল": ("past_simple", None, "chalit"), "হইল": ("past_simple", None, "sadhu"), "হইবে": ("future", None, "sadhu"), "হইয়াছে": ("present_perfect", None, "sadhu"), "হইয়াছিল": ("past_perfect", None, "sadhu"), "হইতেছে": ("present_continuous", None, "sadhu"),
    "হয়": ("present_simple", None, None), "হন": ("present_simple", "honoured", None), "যাও": ("imperative", "familiar", None), "দাও": ("imperative", "familiar", None), "নাও": ("imperative", "familiar", None), "এসো": ("imperative", "familiar", None), "দিন": None, "নিন": None,
}.items()}
_WHOLE_NF = {_f(k): v for k, v in {"হইয়া": ("perfective", "sadhu"), "হইতে": ("infinitive", "sadhu"), "হইলে": ("conditional", "sadhu"), "গিয়া": ("perfective", "sadhu"), "গিয়ে": ("perfective", "chalit"), "এসে": ("perfective", "chalit"), "বয়ে": ("perfective", "chalit"), "কয়ে": ("perfective", "chalit"), "রয়ে": ("perfective", "chalit"), "সয়ে": ("perfective", "chalit"), "শুয়ে": ("perfective", "chalit"), "আসিয়া": ("perfective", "sadhu")}.items()}
# Common words that only look like verb forms.
_NOT_VERBS = frozenset(_f(x) for x in """জল কাল ফল দল বল মত মতো রাত হাত ভাত দিন তিন মন বন সব রব নব কেন যেন এখন তখন যখন কখন মেয়ে ছেলে গাছ মাছ পাছে কাছে নিচে পিছে নাচ আমি তুমি যদি
কিছু মাঝে পরে আগে মধ্যে সঙ্গে সাথে পাশে উপরে নিয়ে দিয়ে থেকে চেয়ে হয়তো চাল ডাল খাল পাল ছাল গাল বাল নাম কাম দাম রাম জাম মাল হাল চার আর তার যার কার বার মার পার হার সার ভার ধার না হা পা মা যা তা খেলা মেলা বেলা জানালা মালা
পাতা মাথা কথা ব্যথা রাজা মজা সাজা তাজা ভাষা আশা বাসা পাশা দেশে শেষে বেশে হাসি রাশি বাড়ি গাড়ি শাড়ি নারী বলি দেখা লেখা শেখা মাটি খাঁটি হাতে রাতে তাতে যাতে এতে ওতে সাত আট শত মত নত গত কত এত তত যত আম নয় সময় ভয় জয় ক্ষয় পাখি রাখি শেষ দেন এবং তবে কবে সবে এবে ওরে মোরে আসল
নকল বাকি একে ওকে তাকে যাকে কাকে সেই এই ওই সবাই নদী মাঝি খুশি বেশি হে সে যে কে কি কী তো ও এ ভোর জোর চোর শোর হয়ে বলে চলে""".split()) - frozenset(_f(x) for x in "হয়ে বলে চলে নিয়ে দিয়ে বলি রাখি দেখা লেখা".split())

JOINERS = {_f(k): v for k, v in {
    "যে": "nominal", "যিনি": "relative", "যারা": "relative", "যাঁরা": "relative", "যাহা": "relative", "যাকে": "relative", "যার": "relative", "যেখানে": "relative", "যেটা": "relative",
    "যদি": "conditional", "যখন": "temporal", "যেদিন": "temporal", "যতক্ষণ": "temporal", "কারণ": "causal", "কেননা": "causal", "যেহেতু": "causal",
    "কিন্তু": "main", "এবং": "main", "অথবা": "main", "কিংবা": "main", "তবু": "main", "তাই": "main", "অথচ": "main", "সুতরাং": "main", "অতএব": "main", "তবে": "main", "তাহলে": "main", "তখন": "main",
}.items()}


def _stem_ok(stem: str) -> bool:
    return stem in STEMS or (len(stem) > 2 and stem.endswith("া") and stem[:-1] in STEMS) or (len(stem) > 1 and stem + "া" in STEMS)


@lru_cache(maxsize=100_000)
def analyse(word: str) -> dict | None:
    w = _f(word).strip().lower()
    emph = None
    if len(w) > 3 and w[-1] in "ইও" and w not in _WHOLE:       # করেই, করেছিলও
        emph = w[:-1]
    for form in (w, emph):
        if not form:
            continue
        r = _analyse(form)
        if r:
            return r
    return None


def _analyse(w: str) -> dict | None:
    if w in _NOT_VERBS:
        return None
    out = {"stem": None, "tense": None, "honorific": None, "register": None, "non_finite": None, "causative": False}
    if w in _WHOLE:
        if _WHOLE[w] is None:
            return None
        out["tense"], out["honorific"], out["register"] = _WHOLE[w]
        return out | {"stem": w}
    if w in _WHOLE_NF:
        out["non_finite"], out["register"] = _WHOLE_NF[w]
        return out | {"stem": w}
    for end, tense, hon, reg in _FINITE:
        if w.endswith(end) and _stem_ok(w[:-len(end)]):
            out.update(stem=w[:-len(end)], tense=tense, honorific=hon, register=reg)
            break
    for end, kind, reg in _NON_FINITE:
        if w.endswith(end) and _stem_ok(w[:-len(end)]) and (out["tense"] is None or (tense == "present_simple" and w[:-len(end)] == out["stem"])):
            out["non_finite"] = kind
            out["stem"] = out["stem"] or w[:-len(end)]
            out["register"] = out["register"] or reg
            break
    if not (out["tense"] or out["non_finite"]):
        return None
    # দেখিয়ে, করাল: the stem is an ordinary verb and the form adds -ানো, so someone is made to act
    stem = out["stem"]
    rest = w[len(stem):]
    out["causative"] = (stem in STEMS and stem + "া" not in STEMS and rest.startswith(_CAUSATIVE_SIGN)) or \
                       (stem not in STEMS and stem.endswith("া") and stem[:-1] in STEMS) or stem in _CAUSATIVES
    return out

