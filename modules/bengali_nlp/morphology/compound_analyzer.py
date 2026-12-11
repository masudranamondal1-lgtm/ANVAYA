"""Bengali compound (modifier + head noun) validation."""

from .exceptions import STOPWORDS, CLASSIFIERS
from .lexicon import (ADVERBS_PARTICLES, ADJECTIVES, BENGALI_DIGITS, GENERIC_NOUNS, INTERJECTIONS,
                      NUMERAL_PREFIXES, POSTPOSITIONS, PRONOUNS)
from .suffixes import is_oblique
from .verb_analyzer import is_verb


def is_numeral_like(word: str) -> bool:
    return bool(word) and (word[0] in BENGALI_DIGITS or any(word.startswith(n) and len(word) <= len(n) + 6 and n not in ("শ", "নয়") for n in NUMERAL_PREFIXES))


def is_function_word(word: str) -> bool:
    return (word in STOPWORDS or word in CLASSIFIERS or word in INTERJECTIONS or word in PRONOUNS
            or word in POSTPOSITIONS or word in ADJECTIVES or word in ADVERBS_PARTICLES or is_numeral_like(word))


def is_valid_compound_modifier(prev_word: str, prev_root: str, known_entities: dict, person_cat_id: int) -> bool:
    """The word before a head noun may be part of a name only if it is a bare noun.

    Rejected: function words, verbs, adjectives, words already inflected for case (a genitive
    chain such as "দূরের মাঠের" is a description, not a name), and known people.
    """
    if is_function_word(prev_word) or is_verb(prev_word) or is_oblique(prev_word):
        return False
    if prev_word in GENERIC_NOUNS:
        return False
    if prev_word.endswith("ে"):  # conjunctive participle / locative: ছেড়ে, উল্টে, বসে - not part of a name
        return False
    is_prev_person = prev_root in known_entities and known_entities[prev_root] == person_cat_id
    return not is_prev_person
