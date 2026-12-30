"""Methods of analysis. A method is a JSON file: levels, categories, guidance and values, and the rules it uses
for suggestions. Built-in ones are in methods/; yours are in `anvaya_methods` beside the database."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from database import db
from modules import segment, suggest

BUILT_IN = Path(__file__).resolve().parent.parent / "methods"
ORDER = ("language", "grammar", "verb", "stylistics", "plot", "voice", "structure", "logic", "claims", "rhetoric", "theme", "time_place", "quotation", "versions", "prosody")
_KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


def user_folder(db_path=None) -> Path:
    return Path(db_path or db.DB_PATH).resolve().parent / "anvaya_methods"


def label(names, lang: str = "en") -> str:
    if isinstance(names, str):
        return names
    return (names or {}).get(lang) or (names or {}).get("en") or next(iter((names or {}).values()), "")


def problems(m) -> list[str]:
    """What stops this from being a usable method; an empty list means it is fine."""
    if not isinstance(m, dict) or m.get("format") != "anvaya-method":
        return ['It is not a method file ("format" must be "anvaya-method").']
    out = []
    if not _KEY.match(str(m.get("id", ""))):
        out.append("id: small Latin letters, digits and _ only, starting with a letter")
    if not re.fullmatch(r"\d+(\.\d+){0,2}", str(m.get("version", ""))):
        out.append("version: a number such as 1.0")
    if not label(m.get("name")):
        out.append("name is missing")
    cats = m.get("categories")
    if not isinstance(cats, list) or not cats:
        return out + ["categories: at least one is needed"]
    seen = set()
    for c in cats:
        k = str(c.get("key", "")) if isinstance(c, dict) else ""
        if not _KEY.match(k) or k in seen:
            out.append(f"category key '{k}' is missing, repeated or not in small Latin letters")
            continue
        seen.add(k)
        if not label(c.get("name")):
            out.append(f"{k}: name is missing")
        bad = [x for x in c.get("levels", []) if x not in segment.LEVELS]
        if bad or not c.get("levels"):
            out.append(f"{k}: levels must be from {', '.join(segment.LEVELS)}" + (f" (not {', '.join(map(str, bad))})" if bad else ""))
        if not c.get("free") and not c.get("values"):
            out.append(f"{k}: give a list of values, or \"free\": true")
        if any(not _KEY.match(str(v.get("key", ""))) or not label(v.get("name")) for v in c.get("values") or []):
            out.append(f"{k}: each value needs a key and a name")
        if c.get("suggest") and c["suggest"] not in suggest.SUGGESTERS:
            out.append(f"{k}: there is no rule called '{c['suggest']}'")
    return out


def _read(path: Path) -> dict:
    m = json.loads(path.read_text(encoding="utf-8-sig"))
    bad = problems(m)
    if bad:
        raise ValueError("; ".join(bad))
    return m


def load_all(db_path=None) -> tuple[dict[str, dict], list[str]]:
    """({id: method}, notes on files that could not be used). Your method replaces a built-in one with the same id."""
    out, notes = {}, []
    for folder, mine in ((BUILT_IN, False), (user_folder(db_path), True)):
        for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
            try:
                m = _read(path)
                out[m["id"]] = m | {"mine": mine}
            except (ValueError, OSError, AttributeError) as exc:
                notes.append(f"{path.name}: {exc}")
    rank = {k: i for i, k in enumerate(ORDER)}
    return dict(sorted(out.items(), key=lambda kv: (rank.get(kv[0], 99), kv[0]))), notes


def save_user_method(data: bytes | str | dict, db_path=None) -> dict:
    m = data if isinstance(data, dict) else json.loads(data.decode("utf-8-sig") if isinstance(data, bytes) else data)
    m = {k: v for k, v in m.items() if k != "mine"} if isinstance(m, dict) else m
    bad = problems(m)
    if bad:
        raise ValueError("; ".join(bad))
    folder = user_folder(db_path)
    folder.mkdir(exist_ok=True)
    (folder / f"{m['id']}.json").write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
    return m


def category(method: dict, key: str) -> dict | None:
    return next((c for c in method["categories"] if c["key"] == key), None)


def value_label(method: dict | None, cat_key: str, value: str, lang: str = "en") -> str:
    c = category(method, cat_key) if method else None
    return next((label(v["name"], lang) for v in (c or {}).get("values") or [] if v["key"] == value), value)


def remember(conn, method: dict) -> str:
    """Keep the exact method a mark was made with. A method changed without a new version number is stored
    under version+hash, so two different sets of instructions never pass for one."""
    text = json.dumps({k: v for k, v in method.items() if k != "mine"}, ensure_ascii=False, sort_keys=True)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    version = str(method["version"])
    row = conn.execute("SELECT content_hash FROM analysis_methods WHERE method_id=? AND version=?", (method["id"], version)).fetchone()
    if row and row[0] != digest:
        version = f"{version}+{digest[:6]}"
    conn.execute("INSERT OR IGNORE INTO analysis_methods VALUES (?, ?, ?, ?, ?)", (method["id"], version, digest, text, db.utc_now()))
    return version
