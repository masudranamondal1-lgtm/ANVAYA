"""Bengali nominal suffixes (bibhakti = case endings, pratyay = other suffixes).

`suffix_splits(word)` lists every way a word can be cut into stem + known suffix, longest
suffix first.  The engine uses it automatically only where the stem is then confirmed
(by a known entity or a head-noun list); the review page offers the same list to the
researcher as a manual choice.
"""
from utils.search_form import mapped, search_form

# (suffix, label, kind) -- kind: "bibhakti" or "pratyay"
SUFFIXES = [
    ("গুলোতে", "plural + locative", "pratyay"), ("গুলিতে", "plural + locative", "pratyay"),
    ("গুলোকে", "plural + objective", "pratyay"), ("গুলিকে", "plural + objective", "pratyay"),
    ("গুলোর", "plural + genitive", "pratyay"), ("গুলির", "plural + genitive", "pratyay"),
    ("দিগকে", "plural objective", "bibhakti"), ("দিগের", "plural genitive", "bibhakti"),
    ("টাকে", "classifier + objective", "pratyay"), ("টিকে", "classifier + objective", "pratyay"),
    ("টাতে", "classifier + locative", "pratyay"), ("টিতে", "classifier + locative", "pratyay"),
    ("খানা", "classifier", "pratyay"), ("খানি", "classifier", "pratyay"),
    ("গুলো", "plural", "pratyay"), ("গুলি", "plural", "pratyay"),
    ("টার", "classifier + genitive", "pratyay"), ("টির", "classifier + genitive", "pratyay"),
    ("েরা", "plural (nominative)", "bibhakti"),
    ("দের", "plural genitive/objective", "bibhakti"),
    ("েতে", "locative", "bibhakti"),
    ("টা", "definite classifier", "pratyay"), ("টি", "definite classifier", "pratyay"),
    ("ের", "genitive", "bibhakti"), ("য়ের", "genitive", "bibhakti"),
    ("কে", "objective", "bibhakti"), ("রে", "objective (colloquial)", "bibhakti"),
    ("তে", "locative", "bibhakti"), ("য়ে", "locative", "bibhakti"),
    ("রা", "plural (nominative)", "bibhakti"),
    ("র", "genitive", "bibhakti"), ("য়", "locative", "bibhakti"), ("ে", "locative", "bibhakti"),
    ("ই", "emphatic", "pratyay"), ("ও", "emphatic 'also'", "pratyay"),
    ("জন", "person classifier", "pratyay"), ("গণ", "plural (tatsama)", "pratyay"),
]
_BY_LENGTH = sorted(((search_form(s), label, kind) for s, label, kind in SUFFIXES), key=lambda s: -len(s[0]))

_AFTER_VOWEL = {search_form(x) for x in ("য়ে", "য়", "য়ের")}

# Labels meaning the word is in an oblique (non-base) case.
OBLIQUE_LABELS = ("genitive", "locative", "objective")

# Endings that are also the last letter(s) of ordinary names (অঘোর, কুমার, সরকার, বাবুরা ...).
# They are offered to the researcher as manual choices but are NOT used to decide that a
# word is "inflected", otherwise names ending in -র would be thrown away.
AMBIGUOUS_SUFFIXES = {search_form(x) for x in {"র", "য়", "ে", "রা", "রে", "ই", "ও", "জন", "গণ", "টি", "টা"}}


def suffix_splits(word: str, min_stem: int = 2) -> list[tuple[str, str, str, str]]:
    """Return [(stem, suffix, label, kind)], longest suffix first, stem >= min_stem code points."""
    original = word
    word, starts = mapped(word)            # য় may be stored as one code point or as য + nukta: both give the same splits
    out, seen = [], set()
    for suffix, label, kind in _BY_LENGTH:
        if word.endswith(suffix) and len(word) - len(suffix) >= min_stem and (suffix not in seen):
            stem_last = word[len(word) - len(suffix) - 1]
            # "য়ে"/"য়" after ি/ী is the verb/adverb ending -iye (বাড়িয়ে, নামিয়ে), not a case ending
            if suffix in _AFTER_VOWEL and stem_last in "িী":
                continue
            seen.add(suffix)
            cut = len(word) - len(suffix)
            out.append((original[: starts[cut] if starts else cut], suffix, label, kind))
    return out


def is_oblique(word: str) -> bool:
    """True when the word carries a genitive/locative/objective ending (so is not a bare base form)."""
    return any(suffix not in AMBIGUOUS_SUFFIXES and any(tag in label for tag in OBLIQUE_LABELS)
               for _, suffix, label, _ in suffix_splits(word))


def base_form(word: str, accept=None) -> tuple[str, str, str]:
    """Return (stem, suffix, label) for the first split whose stem satisfies `accept`.

    With `accept=None` nothing is stripped (the caller must supply the check); the word
    itself is tried first so an uninflected match always wins.
    """
    if accept is None:
        return word, "", ""
    if accept(word):
        return word, "", ""
    for stem, suffix, label, _kind in suffix_splits(word):
        if accept(stem):
            return stem, suffix, label
    return "", "", ""
