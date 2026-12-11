"""Place data from Wikidata: find the right item for a place entity and bring its data home.

For every place (or river) the researcher confirms a Wikidata item; the app then stores, locally:
  identifier and URI, Bengali/English names and aliases, coordinates (P625), type (P31),
  administrative chain (P131 upwards: block, district, state ...), country (P17), population (P1082),
  GeoNames id (P1566), OpenStreetMap relation (P402), and Bengali/English Wikipedia titles.

Only names of entities are sent to Wikidata (as search terms), never passages of text. The full answer
is stored as a dated snapshot so the data stays citable even if Wikidata later changes.
"""
from __future__ import annotations

import requests

from modules.authorities.wikidata import USER_AGENT

API_URL = "https://www.wikidata.org/w/api.php"
SOUTH_ASIA = {"Q668": "India", "Q902": "Bangladesh", "Q837": "Nepal", "Q843": "Pakistan", "Q917": "Bhutan", "Q836": "Myanmar"}
MAX_ADMIN_LEVELS = 5


class PlaceDataError(RuntimeError):
    pass


def _api(params, timeout=25):
    try:
        r = requests.get(API_URL, params={**params, "format": "json"}, timeout=timeout, headers={"User-Agent": USER_AGENT})
    except requests.exceptions.RequestException as exc:
        raise PlaceDataError(f"Wikidata could not be reached: {exc}") from exc
    if r.status_code != 200:
        raise PlaceDataError(f"Wikidata answered {r.status_code}")
    return r.json()


def _entities(ids, props="labels|descriptions|aliases|claims|sitelinks"):
    out = {}
    ids = [i for i in dict.fromkeys(ids) if i]
    for k in range(0, len(ids), 50):
        data = _api({"action": "wbgetentities", "ids": "|".join(ids[k:k + 50]), "props": props, "languages": "bn|en",
                     "sitefilter": "bnwiki|enwiki"})
        out.update(data.get("entities", {}))
    return out


def _label(ent, lang_order=("bn", "en")):
    for lang in lang_order:
        v = (ent.get("labels") or {}).get(lang, {}).get("value")
        if v:
            return v
    return ""


def _claims(ent, prop):
    """Values of a property, preferred rank first, deprecated ones dropped."""
    stmts = [s for s in (ent.get("claims") or {}).get(prop, []) if s.get("rank") != "deprecated"]
    stmts.sort(key=lambda s: 0 if s.get("rank") == "preferred" else 1)
    vals = []
    for s in stmts:
        dv = (s.get("mainsnak") or {}).get("datavalue")
        if dv:
            vals.append(dv.get("value"))
    return vals


def _ids(ent, prop):
    return [v["id"] for v in _claims(ent, prop) if isinstance(v, dict) and "id" in v]


def summarise(ent, names) -> dict:
    """Compact, storable summary of one Wikidata item. `names` maps referenced QIDs to labels."""
    coords = next((v for v in _claims(ent, "P625") if isinstance(v, dict) and "latitude" in v), None)
    pop = next((v for v in _claims(ent, "P1082") if isinstance(v, dict) and "amount" in v), None)
    sitelinks = ent.get("sitelinks") or {}
    aliases = {lang: [a["value"] for a in (ent.get("aliases") or {}).get(lang, [])] for lang in ("bn", "en")}
    return {
        "qid": ent.get("id"),
        "uri": f"http://www.wikidata.org/entity/{ent.get('id')}",
        "label_bn": (ent.get("labels") or {}).get("bn", {}).get("value", ""),
        "label_en": (ent.get("labels") or {}).get("en", {}).get("value", ""),
        "description_bn": (ent.get("descriptions") or {}).get("bn", {}).get("value", ""),
        "description_en": (ent.get("descriptions") or {}).get("en", {}).get("value", ""),
        "aliases_bn": aliases["bn"], "aliases_en": aliases["en"],
        "latitude": coords["latitude"] if coords else None,
        "longitude": coords["longitude"] if coords else None,
        "types": [{"qid": q, "label": names.get(q, q)} for q in _ids(ent, "P31")],
        "located_in": [{"qid": q, "label": names.get(q, q)} for q in _ids(ent, "P131")[:1]],
        "country": [{"qid": q, "label": names.get(q, q)} for q in _ids(ent, "P17")],
        "population": int(float(pop["amount"])) if pop else None,
        "geonames_id": next((v for v in _claims(ent, "P1566") if isinstance(v, str)), None),
        "osm_relation": next((v for v in _claims(ent, "P402") if isinstance(v, str)), None),
        "wof_id": next((v for v in _claims(ent, "P6766") if isinstance(v, str)), None),
        "tgn_id": next((v for v in _claims(ent, "P1667") if isinstance(v, str)), None),
        "wikipedia_bn": sitelinks.get("bnwiki", {}).get("title"),
        "wikipedia_en": sitelinks.get("enwiki", {}).get("title"),
    }


def _admin_chain(start_ids, cache) -> list[dict]:
    """Follow 'located in the administrative territorial entity' (P131) upwards: block -> district -> state."""
    chain, current = [], list(start_ids[:1])
    for _ in range(MAX_ADMIN_LEVELS):
        if not current:
            break
        missing = [q for q in current if q not in cache]
        if missing:
            cache.update(_entities(missing, props="labels|claims"))
        q = current[0]
        ent = cache.get(q, {})
        chain.append({"qid": q, "label": _label(ent) or q, "label_en": _label(ent, ("en",)) or ""})
        nxt = [x for x in _ids(ent, "P131") if x not in {c["qid"] for c in chain}]
        current = nxt[:1]
    return chain


def search(name: str, limit: int = 7) -> list[dict]:
    """Candidates for a place name: Bengali search first, then English; ranked (coordinates, South Asia)."""
    ids = []
    for lang in ("bn", "en"):
        data = _api({"action": "wbsearchentities", "search": name, "language": lang, "uselang": lang, "type": "item", "limit": limit})
        ids += [h["id"] for h in data.get("search", [])]
    ids = list(dict.fromkeys(ids))[: limit * 2]
    if not ids:
        return []
    ents = _entities(ids)
    refs = {q for e in ents.values() for p in ("P31", "P131", "P17") for q in _ids(e, p)[:3]}
    names = {q: _label(e) for q, e in _entities(list(refs), props="labels").items()} if refs else {}
    out = []
    for q in ids:
        e = ents.get(q)
        if not e or "missing" in e:
            continue
        s = summarise(e, names)
        score = (2 if s["latitude"] is not None else 0) + (2 if any(c["qid"] in SOUTH_ASIA for c in s["country"]) else 0) \
            + (1 if name in (s["label_bn"], *s["aliases_bn"]) else 0)
        s["score"] = score
        out.append(s)
    return sorted(out, key=lambda s: -s["score"])


def fetch(qid: str) -> dict:
    """Full place data for one item, including the administrative chain."""
    ents = _entities([qid])
    ent = ents.get(qid)
    if not ent or "missing" in ent:
        raise PlaceDataError(f"Wikidata item {qid} not found.")
    refs = set(_ids(ent, "P31") + _ids(ent, "P17") + _ids(ent, "P131"))
    cache = _entities(list(refs), props="labels|claims") if refs else {}
    names = {q: _label(e) for q, e in cache.items()}
    data = summarise(ent, names)
    data["admin_chain"] = _admin_chain(_ids(ent, "P131"), cache)
    return data


def describe(d: dict) -> str:
    """One line for a candidate or stored record: type · admin chain · country · coordinates."""
    parts = []
    if d.get("types"):
        parts.append(", ".join(t["label"] for t in d["types"][:2]))
    chain = d.get("admin_chain") or d.get("located_in") or []
    if chain:
        parts.append(" › ".join(c["label"] for c in chain))
    if d.get("country"):
        parts.append(", ".join(c["label"] for c in d["country"]))
    if d.get("latitude") is not None:
        parts.append(f"{d['latitude']:.4f}, {d['longitude']:.4f}")
    desc = d.get("description_bn") or d.get("description_en")
    if desc:
        parts.append(desc)
    return " · ".join(parts)
