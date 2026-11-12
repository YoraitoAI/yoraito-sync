"""settings.json: a broken file is explained, not a traceback, in the CLI and the window."""

import pytest

from yoraito_core.paths import app_dir
from yoraito_sync import APP, cli
from yoraito_sync.settings import Settings, SettingsError


@pytest.fixture
def settings_file(tmp_path, monkeypatch):
    monkeypatch.setenv("YORAITO_HOME", str(tmp_path / "home"))
    return app_dir(APP) / "settings.json"


def test_a_missing_file_is_the_defaults(settings_file):
    assert Settings.load() == Settings()


def test_a_file_saved_with_a_byte_order_mark_still_loads(settings_file):
    settings_file.write_text('{"port": 8766}', encoding="utf-8-sig")  # Notepad's "UTF-8 with BOM"
    assert Settings.load().port == 8766


def test_broken_json_names_the_line(settings_file):
    settings_file.write_text('{\n  "port": 8766\n  "sync_interval_minutes": 30\n}', encoding="utf-8")
    with pytest.raises(SettingsError) as err:
        Settings.load()
    assert str(err.value).startswith("settings.json is not valid JSON at line 3 (Expecting ',' delimiter); "
                                     "fix or delete it.")
    assert str(settings_file) in str(err.value)


def test_other_unreadable_settings(settings_file, monkeypatch):
    settings_file.write_text('["port", 8766]', encoding="utf-8")
    with pytest.raises(SettingsError, match="must hold one JSON object"):
        Settings.load()
    settings_file.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("YORAITO_SYNC_PORT", "eighty")
    with pytest.raises(SettingsError, match="YORAITO_SYNC_PORT must be a whole number"):
        Settings.load()


def test_the_command_line_says_so(settings_file):
    settings_file.write_text("{port: 8766}", encoding="utf-8")
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--no-keychain", "excel", "templates"])
    assert str(stopped.value.code).startswith("settings.json is not valid JSON at line 1")


def test_the_window_shows_it_in_a_dialog(settings_file):
    pytest.importorskip("tkinter")
    from yoraito_sync.gui.app import load_settings

    assert load_settings() == (Settings(), "")
    settings_file.write_text("{,}", encoding="utf-8")
    settings, problem = load_settings()
    assert settings is None and problem.startswith("settings.json is not valid JSON at line 1")
