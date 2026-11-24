#  Copyright (C) 2026  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
"""JSON tab of the item pane: the object as AAS JSON, editable."""
import json

from basyx.aas.adapter.json import AASFromJsonDecoder, AASToJsonEncoder
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from aas_editor.utils.util_type import getTypeName
from aas_editor.widgets.jsonEditor import JSONEditor


class JsonView(QWidget):
    applyRequested = pyqtSignal(object)  # the parsed object, same type as shown

    def __init__(self, parent: QWidget = None):
        super().__init__(parent)
        self.obj = None
        self._shownText = ""
        self.editor = JSONEditor(self)
        self.errorLabel = QLabel(self, wordWrap=True)
        self.errorLabel.setStyleSheet("color: #c0392b;")
        self.revertBtn = QPushButton("Revert", self, clicked=self.revert,
                                     toolTip="Show the object as it is")
        self.applyBtn = QPushButton("Apply", self, clicked=self.apply,
                                    toolTip="Replace the object with this JSON")
        self.editor.textChanged.connect(self._updateButtons)

        buttons = QHBoxLayout()
        buttons.addWidget(self.errorLabel, 1)
        buttons.addWidget(self.revertBtn)
        buttons.addWidget(self.applyBtn)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 0)
        layout.addWidget(self.editor)
        layout.addLayout(buttons)
        self._updateButtons()

    def showObject(self, obj) -> None:
        self.obj = obj
        self._shownText = json.dumps(obj, cls=AASToJsonEncoder, indent=2)
        self.editor.setText(self._shownText)
        self.errorLabel.clear()
        self._updateButtons()

    def isDirty(self) -> bool:
        return self.editor.text() != self._shownText

    def revert(self) -> None:
        self.showObject(self.obj)

    def apply(self) -> bool:
        """Emit applyRequested with the parsed object; False if the JSON is wrong."""
        try:
            obj = self.parse()
        except ValueError as e:
            self.showError(str(e))
            return False
        # Applied: replacing the object can switch the pane, which must not ask
        shownBefore, self._shownText = self._shownText, self.editor.text()
        self.errorLabel.clear()
        self.applyRequested.emit(obj)
        if self.errorLabel.text():  # the object could not be replaced
            self._shownText = shownBefore
            self._updateButtons(keepError=True)
            return False
        return True

    def parse(self):
        """:raise ValueError with a message for the user"""
        text = self.editor.text()
        try:
            obj = json.loads(text, cls=AASFromJsonDecoder)
        except json.JSONDecodeError as e:
            self.editor.setCursorPosition(e.lineno - 1, e.colno - 1)
            raise ValueError(f"Invalid JSON, line {e.lineno}: {e.msg}") from e
        except (KeyError, TypeError, ValueError) as e:  # basyx: missing or wrong fields
            raise ValueError(f"Not a valid AAS object: {e}") from e
        if type(obj) is not type(self.obj):
            raise ValueError(f"The object must stay a {getTypeName(type(self.obj))}, "
                             f"not '{getTypeName(type(obj))}'")
        return obj

    def showError(self, message: str) -> None:
        self.errorLabel.setText(message)

    def _updateButtons(self, keepError: bool = False) -> None:
        dirty = self.isDirty()
        self.applyBtn.setEnabled(dirty)
        self.revertBtn.setEnabled(dirty)
        if not dirty and not keepError:
            self.errorLabel.clear()
