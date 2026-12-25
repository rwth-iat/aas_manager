import sys
import tempfile
from pathlib import Path

import pytest
from PyQt6 import sip
from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication

# Absolute path to test data — works regardless of where pytest is invoked from
TEST_FILES_DIR = Path(__file__).parent / "aas_files"

# Runs before any test module imports aas_editor: keeps tests out of the developer's real settings
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, tempfile.mkdtemp(prefix="aas_editor_test_"))


@pytest.fixture(scope="session")
def qapp():
    """Session-scoped QApplication.

    Must be requested by every test that imports aas_editor, because
    aas_editor.settings.app_settings creates QFont/QSize/QIcon objects at
    module load time, which require an active QApplication context.
    """
    app = QApplication.instance() or QApplication(sys.argv)
    import aas_editor.settings  # noqa: F401  load settings before util (import cycle)
    yield app
    # A web view of a closed window that outlives the application crashes Chromium
    for widget in app.allWidgets():
        if not sip.isdeleted(widget) and widget.inherits("QWebEngineView"):
            sip.delete(widget)


@pytest.fixture(scope="session")
def aasx_file() -> Path:
    return TEST_FILES_DIR / "IDTA 02002-1-0_Template_ContactInformation.aasx"


@pytest.fixture(scope="session")
def json_file() -> Path:
    return TEST_FILES_DIR / "IDTA 02002-1-0_Template_ContactInformation.json"


@pytest.fixture(autouse=True)
def freshUndoHistory():
    """The undo history is shared by all models: no test sees another's steps."""
    yield
    module = sys.modules.get("aas_editor.models.table_standard")
    if module is not None:
        module.history.clear()
