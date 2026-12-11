"""Bengali verb detection (rule-based, conservative)."""
from .lexicon import VERB_ROOTS, VERB_INFLECTIONS, SPEECH_MENTAL_VERBS, GENERIC_ANIMATE_VERBS

# Multi-character endings only.  Single letters (ল, ত, ব, রা) used to be listed here, which
# wrongly rejected ordinary names such as রতিলাল or রামলাল.
VERB_ENDINGS = {"চ্ছে", "য়েছে", "তেছে", "লাম", "লেন", "বেন", "তাম", "তেন", "ছে", "লো", "ছিল", "ছিলেন", "ছেন", "চ্ছিল", "চ্ছেন", "চেন", "চ্চেন", "চ্চে", "চ্ছিস", "েচিস"}


def is_verb(word: str) -> bool:
    """True for a likely finite/imperative verb form (ending list, or known root + inflection)."""
    if len(word) <= 2:
        return False
    if word in SPEECH_MENTAL_VERBS or word in GENERIC_ANIMATE_VERBS:
        return True
    if any(word.endswith(v) for v in VERB_ENDINGS):
        return True
    return looks_like_verb_form(word)


def looks_like_verb_form(word: str) -> bool:
    for root in VERB_ROOTS:
        if word.startswith(root) and word[len(root):] in VERB_INFLECTIONS:
            return True
    return False
