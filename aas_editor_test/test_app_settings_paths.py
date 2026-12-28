# QtWebEngineWidgets must be imported before the QApplication exists (qapp)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
from pathlib import Path

import pytest


@pytest.fixture(scope="module")
def app_settings(qapp):
    from aas_editor.settings import app_settings as s
    return s


class TestAppSettingsPaths:
    def test_settings_and_recovery_outside_package(self, app_settings):
        package_dir = app_settings.THEMES_FOLDER.parent
        assert not app_settings.SETTINGS_FILE.is_relative_to(package_dir)
        assert not app_settings.RECOVERY_DIR.is_relative_to(package_dir)

    def test_themes_folder_exists(self, app_settings):
        assert app_settings.THEMES_FOLDER.is_dir()

    def test_icons_folder_exists(self, app_settings):
        assert app_settings.ICONS_FOLDER.is_dir()

    def test_submodel_templates_folder_exists(self, app_settings):
        assert app_settings.SUBMODEL_TEMPLATES_FOLDER.is_dir()

    def test_pyproject_toml_loaded(self, app_settings):
        assert isinstance(app_settings.PYPROJECT_TOML, dict)
        assert "project" in app_settings.PYPROJECT_TOML

    def test_installed_package_reads_project_metadata(self, app_settings, tmp_path):
        # An installed wheel has no pyproject.toml next to the package
        project = app_settings.readProject(tmp_path / "pyproject.toml")["project"]
        assert project["version"] == app_settings.VERSION
        assert project["urls"]["Issues"] == app_settings.REPORT_ERROR_LINK
        assert project["authors"][0]["email"] == app_settings.CONTACT
        assert project["license"]["text"] == app_settings.LICENSE
        assert project["description"]

    def test_settings_file_is_the_one_qt_uses(self, app_settings):
        assert app_settings.SETTINGS_FILE == Path(app_settings.SETTINGS.fileName())

    def test_log_file_next_to_settings(self, app_settings):
        settingsDir = app_settings.SETTINGS_FILE.with_suffix("")
        assert app_settings.LOG_FILE.parent == settingsDir


def test_pickled_settings_are_dropped_before_qt_reads_them(qapp, tmp_path) -> None:
    """A Path set pickled by Python 3.13 (pathlib._local): Python 3.12 aborts
    on the first read of any setting."""
    from PyQt6.QtCore import QSettings

    from aas_editor.settings.app_settings import dropPickles

    ini = tmp_path / "AAS Manager.ini"
    ini.write_bytes(
        b"[General]\n"
        b"openedAasFiles=@Variant(\\0\\0\\0\\x7f\\0\\0\\0\\xePyQt_PyObject\\0\\0\\0"
        b"\\x1\\x64\\x80\\x4\\x95Y\\x1\\0\\0\\0\\0\\0\\0\\x8f\\x94(\\x8c\\xepathlib._local"
        b"\\x94\\x8c\\tPosixPath\\x94\\x93\\x94)\n"
        b"theme=dark\n")
    dropPickles(ini)
    settings = QSettings(str(ini), QSettings.Format.IniFormat)
    assert settings.allKeys() == ["theme"]
    assert settings.value("theme") == "dark"


def test_read_only_settings_file_with_pickle_does_not_stop_start(qapp, tmp_path) -> None:
    """E.g. owned by root after one sudo start: Qt still reads it."""
    from aas_editor.settings.app_settings import dropPickles

    ini = tmp_path / "AAS Manager.ini"
    text = b"[General]\nopenedAasFiles=@Variant(\\0\\0\\0\\x7f\\0\\0\\0\\xePyQt_PyObject)\n"
    ini.write_bytes(text)
    ini.chmod(0o444)
    try:
        dropPickles(ini)  # no error
        assert ini.read_bytes() == text
    finally:
        ini.chmod(0o644)


def test_settings_dialog_accepts_unknown_stored_value(qapp) -> None:
    from aas_editor.settings.app_settings import AppSettings
    from aas_editor.widgets.settingWidgets import SettingsDialog

    before = AppSettings.DEFAULT_NEW_FILETYPE.value()
    AppSettings.DEFAULT_NEW_FILETYPE.setValue("no such type")
    try:
        SettingsDialog().accept()  # no crash
        assert (
            AppSettings.DEFAULT_NEW_FILETYPE.value()
            in AppSettings.DEFAULT_NEW_FILETYPE.options.values()
        )
    finally:
        AppSettings.DEFAULT_NEW_FILETYPE.setValue(before)


@pytest.mark.parametrize(
    "name", ["SIZE", "LEFT_ZONE_SIZE", "ORIENTATION", "FONTSIZE_FILES_VIEW",
             "LAST_UPDATE_CHECK"]
)
def test_unreadable_setting_gives_the_default(qapp, name) -> None:
    """Each of them stopped the app from starting."""
    from aas_editor.settings.app_settings import SETTINGS, AppSettings

    setting = getattr(AppSettings, name)
    before = SETTINGS.value(setting.name)
    setting.setValue("damaged")
    try:
        assert setting.value() == setting.default
        setting.setValue(setting.default)
        assert setting.value() is not None
    finally:
        if before is None:
            SETTINGS.remove(setting.name)
        else:
            SETTINGS.setValue(setting.name, before)
