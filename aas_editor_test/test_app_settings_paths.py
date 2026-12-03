# QtWebEngineWidgets must be imported before the QApplication exists (qapp)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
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

    def test_custom_column_lists_file_exists(self, app_settings):
        assert app_settings.CUSTOM_COLUMN_LISTS_FILE.is_file()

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

    def test_log_file_next_to_settings(self, app_settings):
        settingsDir = app_settings.SETTINGS_FILE.with_suffix("")
        assert app_settings.LOG_FILE.parent == settingsDir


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
