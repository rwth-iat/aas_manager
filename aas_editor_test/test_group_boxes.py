# QtWebEngineWidgets must be imported before the QApplication exists (qapp)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
import sys


def test_resize_after_dialog_closed_raises_nothing(qapp, monkeypatch) -> None:
    from PyQt6.QtCore import QSize
    from PyQt6.QtWidgets import QDialog, QVBoxLayout

    from aas_editor.widgets.groupBoxes import GroupBox

    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc: errors.append(exc))
    dialog = QDialog()
    box = GroupBox(str, parent=dialog)
    QVBoxLayout(dialog).addWidget(box)
    box.resize(QSize(900, 900))
    box.adjustSize()  # schedules the window's resize
    from PyQt6 import sip

    sip.delete(box)  # e.g. the type of a field was switched
    for _ in range(5):
        qapp.processEvents()
    assert errors == []
