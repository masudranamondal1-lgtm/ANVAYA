"""Name variants: one person, place or thing written several ways.

দেব / দেবদা / দেববাবু / দেবব্রত,   শিপ্টন্ / শিপ্টন / শিপটন,   সুনীল / সুনীলদা,   ইছামতী / ইছামতীর

`base_name` removes what is *added* to a name (honorific or kin-title, case ending, title word,
dangling hasanta).  `variant_reason` compares two names and says why they may be the same
entity, with a strength:  "same"  (same base name: safe to merge), "spelling" (one letter differs),
"short form" (one is the beginning of the other: a nickname, needs the researcher's judgement).
Nothing here merges anything; it only proposes.
"""
import unicodedata

from .morphology.lexicon import FUSED_TITLES, FUSED_TITLES_SHORT
from .morphology.exceptions import TITLES

LEADING_HONORIFICS = ("শ্রীমতী ", "শ্রীমান ", "শ্রী ", "মিস্টার ", "মিসেস ", "মিস ", "ডঃ ", "ডাঃ ", "ড. ", "জনাব ", "বেগম ", "মৌলবী ", "পণ্ডিত ")
EXTRA_TITLES = ["মশায়", "মশাই", "সাহেব", "স্যার", "দেবী", "বাবাজি", "জি", "জী", "কাকিমা", "জেঠিমা", "জ্যেঠিমা", "মাসিমা", "পিসিমা"]
CASE_ENDINGS = ("দের", "কে", "ের", "য়ের", "র")
_TITLE_ENDINGS = sorted(set(FUSED_TITLES + FUSED_TITLES_SHORT + EXTRA_TITLES), key=len, reverse=True)


def norm(s: str) -> str:
    return unicodedata.normalize("NFC", s or "").replace("‌", "").replace("‍", "").strip().lower()


def base_name(name: str) -> str:
    s = norm(name)
    for h in LEADING_HONORIFICS:
        if s.startswith(h):
            s = s[len(h):]
    parts = s.split()
    if len(parts) > 1 and (parts[-1] in TITLES or parts[-1] in EXTRA_TITLES):
        parts = parts[:-1]
    s = " ".join(parts)
    for _ in range(2):   # title then case ending, or case ending then title (সুনীলদার -> সুনীলদা -> সুনীল)
        for sfx in CASE_ENDINGS:
            if s.endswith(sfx) and len(s) - len(sfx) >= 3:
                s = s[: -len(sfx)]
                break
        for t in _TITLE_ENDINGS:
            if s.endswith(t) and len(s) - len(t) >= 2:
                s = s[: -len(t)]
                break
    return s.rstrip("্").strip()


_SPELLING_RULES = [("চ্ছ", "ছ"), ("ী", "ি"), ("ূ", "ু"), ("ণ", "ন"), ("ষ", "শ"), ("স", "শ"), ("ৎ", "ত"), ("ঋ", "রি"),
                   ("য়", "য়"), ("ড়", "ড়"), ("ঢ়", "ঢ়"), ("\u200c", ""), ("\u200d", "")]


def spelling_key(s: str) -> str:
    """A key that is equal for common Bengali spelling variants (ইচ্ছামতী / ইছামতী / ইছামতি, মণ্ডল / মন্ডল).
    চন্দ্রবিন্দু is kept: it often separates different words (কাঁটা / কাটা, চাঁপা / চাপা)."""
    k = unicodedata.normalize("NFC", s or "").strip().lower()
    for a, b in _SPELLING_RULES:
        k = k.replace(a, b)
    return k.rstrip("\u09cd")


def _skeleton(s: str) -> str:
    return s.replace("্", "").replace(" ", "").replace("-", "")


def _distance(a: str, b: str) -> int:
    if abs(len(a) - len(b)) > 1:
        return 2
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def variant_reason(a: str, b: str):
    """(strength, reason) if names a and b may denote the same entity, else None."""
    na, nb = norm(a), norm(b)
    if not na or not nb or na == nb:
        return None
    ba, bb = base_name(a), base_name(b)
    if ba and ba == bb:
        return "same", f"same base name '{ba}' (honorific, title or case ending removed)"
    if _skeleton(ba) == _skeleton(bb) and len(_skeleton(ba)) >= 3:
        return "spelling", "differs only by hasanta, space or hyphen"
    if len(ba) >= 3 and spelling_key(ba) == spelling_key(bb):
        return "spelling", "spelling variant (চ্ছ/ছ, ী/ি, ণ/ন, শ/ষ/স …)"
    if min(len(ba), len(bb)) >= 4 and _distance(ba, bb) == 1:
        return "spelling", "differs by one letter (possible spelling variant)"
    short, long_ = sorted((ba, bb), key=len)
    if len(short) >= 3 and long_.startswith(short) and len(long_) - len(short) >= 2:
        return "short form", f"'{short}' is the beginning of '{long_}' (possible nickname or short form)"
    return None


def entity_names(entity) -> list[str]:
    names = [entity["canonical_name"]]
    if entity["alt_names"]:
        names += [x.strip() for x in str(entity["alt_names"]).split(",") if x.strip()]
    return names


def match_entity(surface: str, entities):
    """Best existing entity for a span text: (entity_id, how) or (None, None)."""
    s, b = norm(surface), base_name(surface)
    by_base = []
    for e in entities:
        names = entity_names(e)
        if any(norm(n) == s for n in names):
            return e["entity_id"], "exact name or alias"
        if any(spelling_key(n) == spelling_key(surface) for n in names):
            by_base.append(e["entity_id"])
        if b and any(base_name(n) == b for n in names):
            by_base.append(e["entity_id"])
    if len(by_base) == 1:
        return by_base[0], "same base name"
    return None, None


def suggest_groups(entities, shared_docs=None):
    """Pairs of entities of the same category that may be one entity.

    Returns [(entity_a, entity_b, strength, reason)], strongest first.  `shared_docs(a_id, b_id)`
    may return how many documents mention both; short-form pairs are only proposed when it is > 0.
    """
    out = []
    ents = list(entities)
    for i, a in enumerate(ents):
        for b in ents[i + 1:]:
            if a["category_id"] != b["category_id"]:
                continue
            best = None
            for na in entity_names(a):
                for nb in entity_names(b):
                    r = variant_reason(na, nb)
                    if r and (best is None or ("same", "spelling", "short form").index(r[0]) < ("same", "spelling", "short form").index(best[0])):
                        best = r
            if not best:
                continue
            if best[0] == "short form" and shared_docs is not None and not shared_docs(a["entity_id"], b["entity_id"]):
                continue
            out.append((a, b, best[0], best[1]))
    order = {"same": 0, "spelling": 1, "short form": 2}
    return sorted(out, key=lambda x: order[x[2]])
