"""Look up suggested words on Wikidata, as evidence for Candidate Review.

Only the suggested words (and their forms without a case ending) are sent,
never a passage. Results are cached in a JSON file beside the database
(anvaya_wikidata_cache.json), so a word is looked up once. A match is
evidence for the researcher: nothing is accepted automatically.
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from modules.bengali_nlp.morphology.suffixes import suffix_splits

SPARQL_URL = "https://query.wikidata.org/sparql"
BATCH = 40                 # words per query (each with up to 3 forms)
MAX_ITEMS = 3              # candidate items kept per word
CACHE_FILE = "anvaya_wikidata_cache.json"

# Wikidata "instance of" labels (exact, lower case) -> ANVAYA category keys (see ui/tokens.py)
_TYPES = {
    "Person": {"human", "fictional human", "fictional character", "literary character", "hindu deity", "deity", "mythological character"},
    "River": {"river", "stream", "tributary", "distributary", "canal", "lake", "oxbow lake", "estuary", "creek", "wetland", "bay"},
    "Place": {"village", "town", "city", "big city", "census town", "district", "district of west bengal", "district of bangladesh",
              "subdistrict", "upazila", "union parishad", "neighbourhood", "neighborhood", "human settlement", "municipality",
              "community development block in india", "village in india", "village in bangladesh", "region", "country", "state of india",
              "division of bangladesh", "island", "forest", "mountain", "hill", "railway station", "port", "ghat", "historical region",
              "administrative territorial entity", "census-designated place"},
    "Institution": {"organization", "school", "college", "university", "company", "business", "hospital", "hindu temple", "temple",
                    "mosque", "church building", "political party", "government agency", "public university", "zamindari estate"},
    "Event": {"festival", "hindu festival", "event", "battle", "war", "public holiday", "religious festival"},
    "Cultural": {"religion", "ritual", "music genre", "dance", "tradition", "folk dance"},
    "Object": {"food", "dish", "tool", "vehicle", "boat", "garment", "musical instrument", "type of food or dish"},
}
# words in the English description, for items whose type says little (for example taxa: "species of bird")
_DESC = [
    ("Animal", ("species of bird", "species of fish", "species of mammal", "species of insect", "species of reptile", "species of snake",
                "species of amphibian", "species of crustacean", "species of spider", "species of mollusc", "species of animal",
                "genus of birds", "genus of fish", "genus of mammals", "genus of insects", "family of birds", "family of fish", "bird", "fish")),
    ("Plant", ("species of plant", "species of flowering plant", "species of tree", "genus of plants", "genus of flowering plants",
               "family of plants", "species of grass", "species of shrub", "fruit", "tree", "flowering plant")),
    ("River", ("river in", "tributary of", "distributary of")),
    ("Place", ("village in", "town in", "city in", "district of", "neighbourhood in", "neighborhood in", "census town in")),
    ("Person", ("indian writer", "bengali writer", "poet", "novelist", "politician", "actor", "deity")),
]
# creative works and publications that merely share a name with the word: never treated as a match
_WORK_TYPES = {"literary work", "book", "novel", "film", "feature film", "television series", "song", "single", "album",
               "painting", "poem", "short story", "musical work", "musical composition", "play", "magazine", "newspaper",
               "periodical", "web page", "version, edition or translation", "written work", "short film", "episode"}
_SKIP_TYPES = {"wikimedia disambiguation page", "wikimedia category", "wikimedia template", "wikimedia list article",
               "family name", "given name", "male given name", "female given name", "unisex given name", "scholarly article",
               "wikimedia internal item"}


class LookupError_(RuntimeError):
    pass


# ---------- forms and query ----------

def forms_for(word: str) -> list[str]:
    """The word, then up to two forms without a case ending (নীলকুঠির -> নীলকুঠি)."""
    out = [word.strip()]
    for stem, _sfx, _label, _kind in suffix_splits(word.strip())[:2]:
        if len(stem) >= 2 and stem not in out:
            out.append(stem)
    return [f for f in out if f]


def _literal(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def build_query(forms: list[str]) -> str:
    values = " ".join(f"{_literal(f)}@bn" for f in forms)
    return f"""SELECT ?form ?item ?labelBn ?labelEn ?descBn ?descEn ?typeLabel ?coord ?links WHERE {{
  VALUES ?form {{ {values} }}
  {{ ?item rdfs:label ?form }} UNION {{ ?item skos:altLabel ?form }}
  ?item wikibase:sitelinks ?links .
  OPTIONAL {{ ?item rdfs:label ?labelBn FILTER(LANG(?labelBn) = "bn") }}
  OPTIONAL {{ ?item rdfs:label ?labelEn FILTER(LANG(?labelEn) = "en") }}
  OPTIONAL {{ ?item schema:description ?descBn FILTER(LANG(?descBn) = "bn") }}
  OPTIONAL {{ ?item schema:description ?descEn FILTER(LANG(?descEn) = "en") }}
  OPTIONAL {{ ?item wdt:P31 ?type . ?type rdfs:label ?typeLabel FILTER(LANG(?typeLabel) = "en") }}
  OPTIONAL {{ ?item wdt:P625 ?coord }}
}} LIMIT 2000"""


def _fetch(query: str) -> dict:
    import requests
    from modules.authorities.wikidata import USER_AGENT
    try:
        r = requests.post(SPARQL_URL, data={"query": query}, timeout=90,
                          headers={"User-Agent": USER_AGENT, "Accept": "application/sparql-results+json"})
    except requests.exceptions.RequestException as exc:
        raise LookupError_(f"Wikidata could not be reached: {exc}") from exc
    if r.status_code != 200:
        raise LookupError_(f"Wikidata answered {r.status_code}: {r.text[:200]}")
    return r.json()


# ---------- results ----------

def classify(types: list[str], description: str) -> str | None:
    """A category key (Person, Place, River, …): exact Wikidata types first, then words in the English description."""
    lowered = {t.lower() for t in types}
    for key, names in _TYPES.items():
        if lowered & names:
            return key
    desc = (description or "").lower()
    for key, words in _DESC:
        if any(w in desc for w in words):
            return key
    return None


def parse(data: dict) -> dict[str, list[dict]]:
    """SPARQL JSON -> {form: [item, …]} with types merged, ranked, disambiguation pages dropped."""
    items: dict[tuple[str, str], dict] = {}
    for b in data.get("results", {}).get("bindings", []):
        form = b["form"]["value"]
        qid = b["item"]["value"].rsplit("/", 1)[-1]
        it = items.setdefault((form, qid), {
            "qid": qid, "label_bn": b.get("labelBn", {}).get("value", ""), "label_en": b.get("labelEn", {}).get("value", ""),
            "description": b.get("descEn", {}).get("value", "") or b.get("descBn", {}).get("value", ""),
            "description_bn": b.get("descBn", {}).get("value", ""), "types": [], "coord": b.get("coord", {}).get("value", ""),
            "links": int(b.get("links", {}).get("value", 0) or 0)})
        tl = b.get("typeLabel", {}).get("value")
        if tl and tl not in it["types"]:
            it["types"].append(tl)
    by_form: dict[str, list[dict]] = {}
    for (form, _qid), it in items.items():
        if it["types"] and all(t.lower() in _SKIP_TYPES for t in it["types"]):
            continue
        it["category_key"] = classify(it["types"], it["description"])
        it["exact_bn"] = it["label_bn"] == form
        by_form.setdefault(form, []).append(it)
    for form, lst in by_form.items():
        lst.sort(key=lambda i: (not i["exact_bn"], i["category_key"] is None, -i["links"]))
        by_form[form] = lst[:MAX_ITEMS]
    return by_form


# ---------- cache ----------

def cache_path(db_path=None) -> Path:
    if db_path is None:
        from database import db
        db_path = db.DB_PATH
    return Path(db_path).resolve().parent / CACHE_FILE


def load_cache(db_path=None) -> dict:
    try:
        data = json.loads(cache_path(db_path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_cache(cache: dict, db_path=None) -> None:
    path = cache_path(db_path)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".anvaya_wd_", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(cache, handle, ensure_ascii=False)
    os.replace(tmp, path)


def lookup(words, *, db_path=None, fetch=None, progress=None) -> dict[str, dict]:
    """Look up words not yet in the cache. Returns {word: {"fetched": iso, "form": f, "items": [...]}} for all words.

    `fetch(query) -> sparql json` can be replaced (tests); `progress(done, total)` is called per batch.
    """
    fetch = fetch or _fetch
    cache = load_cache(db_path)
    todo = [w for w in dict.fromkeys(w.strip() for w in words if w and w.strip()) if w not in cache]
    for i in range(0, len(todo), BATCH):
        chunk = todo[i:i + BATCH]
        forms = {w: forms_for(w) for w in chunk}
        found = parse(fetch(build_query(sorted({f for fs in forms.values() for f in fs}))))
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for w, fs in forms.items():
            hit_form = next((f for f in fs if found.get(f)), None)
            cache[w] = {"fetched": now, "form": hit_form, "items": found.get(hit_form, []) if hit_form else []}
        save_cache(cache, db_path)
        if progress:
            progress(min(i + BATCH, len(todo)), len(todo))
    return {w: cache[w] for w in dict.fromkeys(w.strip() for w in words if w and w.strip()) if w in cache}


def cached(words, db_path=None) -> dict[str, dict]:
    cache = load_cache(db_path)
    return {w: cache[w] for w in words if w in cache}


def useful_items(entry: dict | None) -> list[dict]:
    """Items worth showing: their kind is known (recomputed, so older cached results improve too)
    and they are not creative works that only share the name."""
    out = []
    for it in (entry or {}).get("items", []):
        types = {t.lower() for t in it.get("types", [])}
        if types & _WORK_TYPES:
            continue
        key = classify(it.get("types", []), it.get("description", ""))
        if key:
            out.append({**it, "category_key": key})
    return out


def agrees(item: dict, suggested_category_name: str | None) -> bool:
    """True when the item's kind matches the suggested category (both mapped to the same colour key)."""
    from ui import tokens
    return bool(item.get("category_key")) and item["category_key"] == tokens.category_key(suggested_category_name)


def enrich_candidates(conn, doc_id: str, categories) -> dict:
    """Let the rule-based suggestions and Wikidata strengthen each other.
    - A word whose top Wikidata item has the same kind as the rule-based category: its confidence rises by 0.15
      (never above 1) and its method is marked '+ Wikidata'.
    - A word the rules could not categorise gets the category of its top Wikidata item, if the profile has one.
    Nothing is accepted; only the order and the suggestion change. Returns counts."""
    from database import entity_ops
    from ui import tokens
    names = {c["category_id"]: c["name"] for c in categories}
    by_key: dict[str, int] = {}
    for cid, n in names.items():
        by_key.setdefault(tokens.category_key(n), cid)
    groups = entity_ops.pending_groups(conn, doc_id, 0.0)
    cache = cached([g["surface_form"] for g in groups])
    confirmed = categorised = 0
    for g in groups:
        items = useful_items(cache.get(g["surface_form"]) or {}) if g["surface_form"] in cache else []
        if not items:
            continue
        top = items[0]
        if g["category_id"] is not None and agrees(top, names.get(g["category_id"])):
            conn.execute("""UPDATE entity_candidates SET confidence_score = MIN(1.0, COALESCE(confidence_score, 0) + 0.15),
                            recognition_method = CASE WHEN COALESCE(recognition_method, '') LIKE '%Wikidata%' THEN recognition_method
                                                      ELSE COALESCE(recognition_method, 'rules') || ' + Wikidata' END
                            WHERE doc_id = ? AND surface_form = ? AND review_status = 'pending'""", (doc_id, g["surface_form"]))
            confirmed += 1
        elif g["category_id"] is None and top.get("category_key") in by_key:
            conn.execute("""UPDATE entity_candidates SET suggested_category_id = ?, recognition_method = COALESCE(recognition_method, 'rules') || ' + Wikidata'
                            WHERE doc_id = ? AND surface_form = ? AND review_status = 'pending' AND suggested_category_id IS NULL""",
                         (by_key[top["category_key"]], doc_id, g["surface_form"]))
            categorised += 1
    return {"confirmed": confirmed, "categorised": categorised}
