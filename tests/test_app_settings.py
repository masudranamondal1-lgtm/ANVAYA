"""Interface settings are saved next to the database and survive restarts."""
import json

from utils import app_settings, version


def test_round_trip(tmp_path):
    db_path = tmp_path / "textencode.db"
    assert app_settings.load(db_path) == app_settings.DEFAULTS
    assert app_settings.save({"theme_mode": "Ink-blue Black", "reading_width": 900}, db_path)
    data = app_settings.load(db_path)
    assert data["theme_mode"] == "Ink-blue Black" and data["reading_width"] == 900
    assert (tmp_path / "anvaya_settings.json").is_file()
    assert not list(tmp_path.glob(".anvaya_settings_*"))          # no temp files left behind


def test_bad_file_and_bad_values_fall_back(tmp_path):
    db_path = tmp_path / "x.db"
    (tmp_path / "anvaya_settings.json").write_text("{not json", encoding="utf-8")
    assert app_settings.load(db_path) == app_settings.DEFAULTS
    (tmp_path / "anvaya_settings.json").write_text(json.dumps(
        {"theme_mode": "Dark Research", "reading_font_size": 9, "reading_width": "wide", "language": "fr"}), encoding="utf-8")
    data = app_settings.load(db_path)
    assert data["theme_mode"] == "Ink-blue Black"          # legacy name mapped
    assert data["reading_font_size"] == 1.5                 # clamped
    assert data["reading_width"] == 800 and data["language"] == "en"


def test_session_gets_saved_values_once(tmp_path, monkeypatch):
    from database import db
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    app_settings.save({"theme_mode": "Ink-blue Black", "reading_line_height": 2.0})
    session = {}
    app_settings.apply_to_session(session)
    assert session["theme_mode"] == "Ink-blue Black" and session["reading_line_height"] == 2.0
    session["theme_mode"] = "Warm Ivory"
    app_settings.apply_to_session(session)                  # already loaded: not overwritten
    assert session["theme_mode"] == "Warm Ivory"
    legacy = {"theme_mode": "Classic Light"}
    app_settings.apply_to_session(legacy)
    assert legacy["theme_mode"] == "Warm Ivory"


def test_version_file():
    import re
    assert re.fullmatch(r"\d+\.\d+\.\d+(-beta\.\d+)?", version.app_version())
