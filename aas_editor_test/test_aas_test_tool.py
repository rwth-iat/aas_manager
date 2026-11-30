# QtWebEngineWidgets must be imported before the QApplication exists (qapp)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
import shutil
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize("name", ["file.aasx", "FILE.AASX", "file.json"])
def test_checks_file_of_each_type(qapp, aasx_file, json_file, tmp_path,
                                  monkeypatch, name) -> None:
    from aas_editor.tools.aas_test import aas_test_engines_tool as tool

    file = tmp_path / name
    shutil.copy(json_file if name.endswith("json") else aasx_file, file)
    errors, results = [], []
    monkeypatch.setattr(tool.ErrorMessageBox, "withTraceback",
                        lambda parent, text: errors.append(text))
    probe = SimpleNamespace(html_renderer=SimpleNamespace(setHtml=results.append))
    tool.AasTestEnginesToolDialog.checkFile(probe, str(file))
    assert errors == []
    [html] = results
    assert "not a zip file" not in html
