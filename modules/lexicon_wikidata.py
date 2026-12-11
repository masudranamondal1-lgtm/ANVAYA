"""One-time seeding of the lexicon from Wikidata (Bengali names of birds, fish, plants, places ...).

Only the query itself is sent to Wikidata; nothing from the researcher's texts leaves the computer.
Each preset names its Wikidata items by their *English label* as well as their id: before a download the
ids are checked against the labels (and looked up by name if they do not match), so a wrong id can never
silently fill a word list with the wrong things. Results are shown for review before they are saved.

If the online query is slow or blocked, `query_for` gives the exact SPARQL to run at
https://query.wikidata.org and the downloaded CSV can be imported on the Lexicon page.
"""
from __future__ import annotations

import requests

from modules.authorities.wikidata import USER_AGENT

SPARQL_URL = "https://query.wikidata.org/sparql"
API_URL = "https://www.wikidata.org/w/api.php"
TIMEOUT = 120

# kind "taxon": items below the root(s) via parent taxon (P171)
# kind "class": instances of the class(es) (P31/P279*) located in the given countries (P17)
PRESETS = {
    "Birds": {"kind": "taxon", "roots": [("Q5113", "Aves")], "category": "Bird", "parent": "Animal"},
    "Fish": {"kind": "taxon", "roots": [("Q127282", "Actinopterygii"), ("Q25371", "Chondrichthyes")], "category": "Fish", "parent": "Animal"},
    "Insects": {"kind": "taxon", "strategy": "articles", "roots": [("Q1390", "Insecta")], "category": "Insect", "parent": "Animal"},
    "Mammals": {"kind": "taxon", "roots": [("Q7377", "Mammalia")], "category": "Mammal", "parent": "Animal"},
    "Reptiles": {"kind": "taxon", "roots": [("Q10811", "Reptilia")], "category": "Reptile", "parent": "Animal"},
    "Amphibians": {"kind": "taxon", "roots": [("Q10908", "Amphibia")], "category": "Amphibian", "parent": "Animal"},
    "Spiders & scorpions": {"kind": "taxon", "roots": [("Q1358", "Arachnida")], "category": "Arachnid", "parent": "Animal"},
    "Molluscs (snails, shells)": {"kind": "taxon", "strategy": "articles", "roots": [("Q25326", "Mollusca")], "category": "Mollusc", "parent": "Animal"},
    "Crustaceans (prawns, crabs)": {"kind": "taxon", "roots": [("Q25364", "Crustacea")], "category": "Crustacean", "parent": "Animal"},
    "Plants": {"kind": "taxon", "strategy": "articles", "roots": [("Q756", "Plantae")], "category": "Plant", "parent": None},
    "Fungi": {"kind": "taxon", "strategy": "articles", "roots": [("Q764", "Fungi")], "category": "Fungus", "parent": "Plant"},
    "Settlements in India & Bangladesh": {"kind": "class", "roots": [("Q486972", "human settlement")],
                                          "countries": [("Q668", "India"), ("Q902", "Bangladesh")], "category": "Place", "parent": None},
    "Rivers & lakes in India & Bangladesh": {"kind": "class", "roots": [("Q4022", "river"), ("Q23397", "lake")],
                                             "countries": [("Q668", "India"), ("Q902", "Bangladesh")],
                                             "category": "River or hydrological feature", "parent": None},
}


class WikidataError(RuntimeError):
    pass


def _get(url, params, timeout=30):
    try:
        r = requests.get(url, params=params, timeout=timeout, headers={"User-Agent": USER_AGENT, "Accept": "application/sparql-results+json"})
    except requests.exceptions.RequestException as exc:
        raise WikidataError(f"Wikidata could not be reached: {exc}") from exc
    if r.status_code != 200:
        raise WikidataError(f"Wikidata answered {r.status_code}: {r.text[:200]}")
    return r.json()


def _english_label(qid):
    data = _get(API_URL, {"action": "wbgetentities", "ids": qid, "props": "labels", "languages": "en", "format": "json"})
    ent = data.get("entities", {}).get(qid, {})
    return ent.get("labels", {}).get("en", {}).get("value")


def _search(name):
    data = _get(API_URL, {"action": "wbsearchentities", "search": name, "language": "en", "type": "item", "limit": 5, "format": "json"})
    for hit in data.get("search", []):
        if (hit.get("label") or "").lower() == name.lower():
            return hit["id"]
    return None


def verify_ids(pairs):
    """[(qid, expected English label)] -> [(verified qid, label, note)]. Raises if a name cannot be resolved."""
    out = []
    for qid, name in pairs:
        label = _english_label(qid)
        if label and label.lower() == name.lower():
            out.append((qid, label, "checked"))
            continue
        found = _search(name)
        if not found:
            raise WikidataError(f"Could not find the Wikidata item for '{name}' (the stored id {qid} is labelled '{label}').")
        out.append((found, name, f"corrected from {qid}"))
    return out


def query_for(preset: dict, roots, countries=None) -> str:
    """SPARQL for a preset.

    strategy "down": walk from the group down to all its taxa, keep those with a Bengali label (small groups).
    strategy "articles": start from the ~170k Bengali Wikipedia articles and walk *up* to the group (large groups,
    places) - an unrestricted scan of Bengali labels would time out on the public endpoint.
    """
    values = " ".join(f"wd:{q}" for q, *_ in roots)
    select = """SELECT ?item (SAMPLE(?bn) AS ?bnLabel) (SAMPLE(?title) AS ?bnTitle) (SAMPLE(?sci) AS ?sciName)
       (GROUP_CONCAT(DISTINCT ?alt; separator=", ") AS ?alts) WHERE {"""
    tail = """
  OPTIONAL { ?item rdfs:label ?bn . FILTER(LANG(?bn) = "bn") }
  OPTIONAL { ?item skos:altLabel ?alt . FILTER(LANG(?alt) = "bn") }
  OPTIONAL { ?article schema:about ?item ; schema:isPartOf <https://bn.wikipedia.org/> ; schema:name ?title . }
} GROUP BY ?item"""
    if preset["kind"] == "taxon" and preset.get("strategy", "down") == "down":
        return select + f"""
  VALUES ?root {{ {values} }}
  ?item wdt:P171* ?root .
  FILTER(?item != ?root)
  ?item rdfs:label ?l . FILTER(LANG(?l) = "bn")
  OPTIONAL {{ ?item wdt:P225 ?sci }}""" + tail
    if preset["kind"] == "taxon":
        return select + f"""
  hint:Query hint:optimizer "None" .
  ?a schema:isPartOf <https://bn.wikipedia.org/> ; schema:about ?item .
  ?item wdt:P171 ?parent .
  VALUES ?root {{ {values} }}
  ?parent wdt:P171* ?root .
  OPTIONAL {{ ?item wdt:P225 ?sci }}""" + tail
    cvals = " ".join(f"wd:{q}" for q, *_ in countries)
    return select + f"""
  hint:Query hint:optimizer "None" .
  ?a schema:isPartOf <https://bn.wikipedia.org/> ; schema:about ?item .
  VALUES ?country {{ {cvals} }}
  ?item wdt:P17 ?country .
  VALUES ?class {{ {values} }}
  ?item wdt:P31/wdt:P279* ?class .
  BIND("" AS ?sci)""" + tail


def parse_results(data) -> list[dict]:
    rows = []
    for b in data.get("results", {}).get("bindings", []):
        def val(k):
            return (b.get(k) or {}).get("value", "").strip()
        title = val("bnTitle")
        if " (" in title:          # bn.wikipedia disambiguation: "কই (মাছ)"
            title = title.split(" (")[0].strip()
        label = val("bnLabel")
        term = label or title
        if not term:
            continue
        variants = [v.strip() for v in val("alts").split(",") if v.strip()]
        if title and title != term:
            variants.append(title)
        rows.append({"term": term, "variants": ", ".join(dict.fromkeys(v for v in variants if v != term)),
                     "scientific_name": val("sciName"), "wikidata_id": val("item").rsplit("/", 1)[-1]})
    return rows


def download(preset_name: str) -> tuple[list[dict], str, list[tuple]]:
    """Run a preset online. Returns (rows, query, verified roots)."""
    preset = PRESETS[preset_name]
    roots = verify_ids(preset["roots"])
    countries = verify_ids(preset["countries"]) if preset.get("countries") else None
    query = query_for(preset, roots, countries)
    data = _get(SPARQL_URL, {"query": query, "format": "json"}, timeout=TIMEOUT)
    return parse_results(data), query, roots
