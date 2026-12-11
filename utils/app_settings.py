"""Interface settings saved between sessions.

Theme, language and reading settings are kept in a small JSON file next to the
database (anvaya_settings.json), so they survive a page refresh or a restart.
Nothing here touches the database or research data.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

DEFAULTS: dict[str, Any] = {
    "theme_mode": "Warm Ivory",
    "language": "en",
    "bilingual_terms": True,
    "wikidata_autolookup": False,
    "whg_token": "",
    "reading_font_size": 1.15,
    "reading_line_height": 1.8,
    "reading_width": 800,
}

_LIMITS = {
    "reading_font_size": (0.8, 1.5),
    "reading_line_height": (1.2, 2.5),
    "reading_width": (500, 1200),
}

FILE_NAME = "anvaya_settings.json"


def settings_path(db_path: str | os.PathLike | None = None) -> Path:
    if db_path is None:
        from database import db
        db_path = db.DB_PATH
    return Path(db_path).resolve().parent / FILE_NAME


def _clean(data: dict[str, Any]) -> dict[str, Any]:
    from ui import tokens
    out = dict(DEFAULTS)
    for key in DEFAULTS:
        if key not in data:
            continue
        value = data[key]
        if key == "theme_mode":
            out[key] = tokens.resolve_theme_name(str(value))
        elif key == "language":
            out[key] = value if value in ("en", "bn") else "en"
        elif key == "bilingual_terms":
            out[key] = value if isinstance(value, bool) else True
        elif key == "wikidata_autolookup":
            out[key] = value if isinstance(value, bool) else False
        elif key == "whg_token":
            token = str(value or "").strip()
            out[key] = token if len(token) <= 200 and all(c.isalnum() or c in "-_.:" for c in token) else ""
        else:
            try:
                low, high = _LIMITS[key]
                number = type(DEFAULTS[key])(value)
                out[key] = min(max(number, low), high)
            except (TypeError, ValueError):
                pass
    return out


def load(db_path=None) -> dict[str, Any]:
    path = settings_path(db_path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    return _clean(data)


def save(values: dict[str, Any], db_path=None) -> bool:
    """Write the settings atomically. Returns False if the file can't be written."""
    path = settings_path(db_path)
    data = _clean({**load(db_path), **values})
    try:
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".anvaya_settings_", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def apply_to_session(session_state) -> None:
    """Fill missing session values from the saved file (once per session)."""
    if session_state.get("_settings_loaded"):
        return
    from ui import tokens
    saved = load()
    for key, value in saved.items():
        if key not in session_state:
            session_state[key] = value
    session_state["theme_mode"] = tokens.resolve_theme_name(session_state.get("theme_mode"))
    session_state["_settings_loaded"] = True


def save_from_session(session_state, db_path=None) -> bool:
    return save({key: session_state.get(key, DEFAULTS[key]) for key in DEFAULTS}, db_path)
