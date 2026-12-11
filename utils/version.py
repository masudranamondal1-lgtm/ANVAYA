"""The application version, read from the VERSION file at the repository root."""
from __future__ import annotations

from pathlib import Path

_VERSION_FILE = Path(__file__).resolve().parent.parent / "VERSION"


def app_version() -> str:
    try:
        value = _VERSION_FILE.read_text(encoding="utf-8").strip()
        return value or "unknown"
    except OSError:
        return "unknown"
