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
import re
from typing import List, Optional

from basyx.aas.adapter.json import AASFromJsonDecoder, AASToJsonEncoder
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QPushButton, \
    QToolButton, QVBoxLayout, QWidget

from aas_editor.settings.icons import CASE_ICON, CLOSE_ICON, NEXT_ICON, PREV_ICON, \
    REGEX_ICON
from aas_editor.utils.util_type import getTypeName
from aas_editor.widgets.editWidgets import LineEdit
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
        self._initFindBar()

        buttons = QHBoxLayout()
        buttons.addWidget(self.errorLabel, 1)
        buttons.addWidget(self.revertBtn)
        buttons.addWidget(self.applyBtn)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 0)
        layout.addWidget(self.findBar)
        layout.addWidget(self.editor)
        layout.addLayout(buttons)
        self._updateButtons()

    # Find and replace

    def _initFindBar(self) -> None:
        self._matches: List[re.Match] = []
        self._current = 0
        self.findLine = _FindLine(self, placeholderText="Find")
        self.findLine.setClearButtonEnabled(True)
        self.replaceLine = _FindLine(self, placeholderText="Replace")
        self.replaceLine.setClearButtonEnabled(True)
        self.findCount = QLabel(self)
        self.caseBtn = self._toolButton(CASE_ICON, "Match case", checkable=True)
        self.regexBtn = self._toolButton(REGEX_ICON, "Regular expression; replace "
                                         "with \\1 for groups", checkable=True)
        previousBtn = self._toolButton(PREV_ICON, "Previous (Shift+Enter)")
        nextBtn = self._toolButton(NEXT_ICON, "Next (Enter)")
        closeBtn = self._toolButton(CLOSE_ICON, "Close (Esc)")
        replaceBtn = QPushButton("Replace", self, clicked=self.replaceCurrent)
        replaceAllBtn = QPushButton("Replace all", self, clicked=self.replaceAll)

        self.findLine.textChanged.connect(lambda: self._search())
        for btn in (self.caseBtn, self.regexBtn):
            btn.toggled.connect(lambda: self._search())
        previousBtn.clicked.connect(self.findPrevious)
        nextBtn.clicked.connect(self.findNext)
        closeBtn.clicked.connect(self.hideFind)
        # Edits in the editor change the matches, but must not move the cursor
        self.editor.textChanged.connect(lambda: self._search(select=False))
        self.findLine.next.connect(self.findNext)
        self.findLine.previous.connect(self.findPrevious)
        self.replaceLine.next.connect(self.replaceCurrent)
        for line in (self.findLine, self.replaceLine):
            line.closed.connect(self.hideFind)

        self.findBar = QWidget(self)
        grid = QGridLayout(self.findBar)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(2)
        grid.addWidget(self.findLine, 0, 0)
        grid.addWidget(self.findCount, 0, 1)
        for column, btn in enumerate((previousBtn, nextBtn, self.caseBtn,
                                      self.regexBtn, closeBtn), start=2):
            grid.addWidget(btn, 0, column)
        grid.addWidget(self.replaceLine, 1, 0)
        grid.addWidget(replaceBtn, 1, 1, 1, 2)
        grid.addWidget(replaceAllBtn, 1, 3, 1, 3)
        self.findBar.hide()

    def _toolButton(self, icon, tip: str, checkable: bool = False) -> QToolButton:
        return QToolButton(self, icon=icon, toolTip=tip, checkable=checkable,
                           autoRaise=True)

    def showFind(self) -> None:
        """Ctrl+F: open the find bar with the selected text, if one line."""
        selected = self.editor.selectedText()
        if selected and "\n" not in selected:
            self.findLine.setText(selected)
        self.findBar.show()
        self.findLine.setFocus()
        self.findLine.selectAll()
        self._search()

    def hideFind(self) -> None:
        self.findBar.hide()
        self.editor.setFocus()

    def _regex(self) -> Optional[re.Pattern]:
        """:raise re.error for an invalid regular expression"""
        pattern = self.findLine.text()
        if not pattern:
            return None
        if not self.regexBtn.isChecked():
            pattern = re.escape(pattern)
        return re.compile(pattern, 0 if self.caseBtn.isChecked() else re.IGNORECASE)

    def _search(self, select: bool = True) -> None:
        self._matches = []
        if self.findBar.isHidden() and not select:
            return
        try:
            regex = self._regex()
        except re.error:
            self.findCount.setText("Invalid regex")
            return
        if regex is None:
            self.findCount.setText("")
            return
        self._matches = [m for m in regex.finditer(self.editor.text())
                         if m.end() > m.start()]
        if not self._matches:
            self.findCount.setText("No results")
            return
        self._current = 0 if select else min(self._current, len(self._matches) - 1)
        if select:
            self._select()
        else:
            self._showCount()

    def _showCount(self) -> None:
        self.findCount.setText(f"{self._current + 1} of {len(self._matches)}")

    def _select(self) -> None:
        match = self._matches[self._current]
        text = self.editor.text()
        # QScintilla positions count UTF-8 bytes, not characters
        start = len(text[:match.start()].encode())
        end = start + len(match.group().encode())
        self.editor.SendScintilla(self.editor.SCI_SETSEL, start, end)
        self.editor.ensureCursorVisible()
        self._showCount()

    def findNext(self) -> None:
        if self._matches:
            self._current = (self._current + 1) % len(self._matches)
            self._select()

    def findPrevious(self) -> None:
        if self._matches:
            self._current = (self._current - 1) % len(self._matches)
            self._select()

    def _replacement(self, match: re.Match) -> str:
        replace = self.replaceLine.text()
        return match.expand(replace) if self.regexBtn.isChecked() else replace

    def replaceCurrent(self) -> None:
        """Replace the current match, then go to the next one after it."""
        if not self._matches:
            return
        match = self._matches[self._current]
        replacement = self._replacement(match)
        self._select()
        self.editor.replaceSelectedText(replacement)
        after = match.start() + len(replacement)
        if self._matches:  # recomputed by textChanged
            self._current = next((i for i, m in enumerate(self._matches)
                                  if m.start() >= after), 0)
            self._select()

    def replaceAll(self) -> None:
        """One undo step for all replacements."""
        if not self._matches:
            return
        text = self.editor.text()
        regex = self._regex()
        self.editor.beginUndoAction()
        self.editor.selectAll()
        self.editor.replaceSelectedText(regex.sub(self._replacement, text))
        self.editor.endUndoAction()

    def showObject(self, obj) -> None:
        self.obj = obj
        self._shownText = json.dumps(obj, cls=AASToJsonEncoder, indent=2,
                                     ensure_ascii=False)  # „ü“, not \u201e\u00fc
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


class _FindLine(LineEdit):
    """Enter: next, Shift+Enter: previous, Esc: close."""
    next = pyqtSignal()
    previous = pyqtSignal()
    closed = pyqtSignal()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            shift = event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            (self.previous if shift else self.next).emit()
        elif event.key() == Qt.Key.Key_Escape:
            self.closed.emit()
        else:
            super().keyPressEvent(event)
