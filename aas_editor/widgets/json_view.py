#  Copyright (C) 2026  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
"""JSON tab of the item pane: the object as AAS JSON, editable.
With another checker and root type it edits a whole file (repair)."""
import json
import re
import sys
from typing import Callable, List, Optional

from basyx.aas.adapter.json import AASFromJsonDecoder, AASToJsonEncoder
from PyQt6.Qsci import QsciLexer, QsciScintilla
from PyQt6.QtCore import QPoint, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QKeyEvent, QKeySequence, QShortcut
from PyQt6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QListWidget, \
    QListWidgetItem, QMenu, QPushButton, QToolButton, QToolTip, QVBoxLayout, QWidget

from aas_editor.settings.icons import CASE_ICON, CLOSE_ICON, NEXT_ICON, PREV_ICON, \
    REGEX_ICON
from aas_editor.utils.json_check import Completion, Fix, Located, Problem, check, \
    completions, fieldInfo, locate, pathAt, pathLabel
from aas_editor.utils.util import plainTip
from aas_editor.utils.util_type import getTypeName
from aas_editor.widgets.editWidgets import LineEdit
from aas_editor.widgets.jsonEditor import JSONEditor

LIVE_CHECK_LIMIT = 1_000_000  # characters; larger objects take seconds to check
# Control+Space; on macOS Qt's "Ctrl" is Cmd, and Cmd+Space opens Spotlight
COMPLETION_KEYS = "Meta+Space" if sys.platform == "darwin" else "Ctrl+Space"


class JsonView(QWidget):
    applyRequested = pyqtSignal(object)  # the parsed object, same type as shown

    def __init__(self, parent: QWidget = None,
                 checker: Callable[[str], List[Problem]] = check,
                 rootType: Optional[str] = None, lexer: QsciLexer = None) -> None:
        """checker: problems of the text; rootType: schema type of the text for
        completion, else the shown object's type or the text's modelType."""
        super().__init__(parent)
        self.obj = None
        self.checker = checker
        self.rootType = rootType
        self._shownText = ""
        self.baseText = ""  # of the object the edits started from
        self.editor = JSONEditor(self, lexer)
        self.errorLabel = QLabel(self, wordWrap=True,
                                 textFormat=Qt.TextFormat.PlainText)
        self.errorLabel.setProperty("textRole", "error")  # colour: see the themes
        self.revertBtn = QPushButton("Revert", self, clicked=self.revert,
                                     toolTip="Show the object as it is")
        self.applyBtn = QPushButton("Apply", self, clicked=self.apply,
                                    toolTip="Replace the object with this JSON")
        self.editor.textChanged.connect(self._updateButtons)
        self._initFindBar()
        self._initCheck()
        self._initCompletion()

        buttons = QHBoxLayout()
        buttons.addWidget(self.errorLabel, 1)
        buttons.addWidget(self.revertBtn)
        buttons.addWidget(self.applyBtn)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 0)
        layout.addWidget(self.findBar)
        layout.addWidget(self.breadcrumb)
        layout.addWidget(self.editor)
        layout.addWidget(self.problemList)
        layout.addLayout(buttons)
        self._updateButtons()

    # Schema check (AAS 3.1), breadcrumb and hover help

    PROBLEM_MARKER = 1
    PROBLEM_INDICATOR = 8  # QScintilla's indicators 8..31 are free for apps

    def _initCheck(self) -> None:
        self._located: Optional[Located] = None
        self._problems: List[Problem] = []
        self.breadcrumb = QLabel(self, toolTip="Where the cursor is")
        self.breadcrumb.setProperty("textRole", "hint")
        self.problemList = QListWidget(self)
        self.problemList.setMaximumHeight(90)
        self.problemList.itemClicked.connect(self._goToProblem)
        self.problemList.itemDoubleClicked.connect(self._fixProblem)
        self.problemList.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.problemList.customContextMenuRequested.connect(self._problemMenu)
        self.problemList.hide()
        # Check after a pause in typing, not on every key
        self.checkTimer = QTimer(self, singleShot=True, interval=400,
                                 timeout=self.runCheck)
        self.editor.textChanged.connect(self.checkTimer.start)
        self.editor.cursorPositionChanged.connect(lambda *_: self._updateBreadcrumb())

        editor = self.editor
        editor.markerDefine(QsciScintilla.MarkerSymbol.Circle, self.PROBLEM_MARKER)
        editor.setMarkerBackgroundColor(QColor("#c0392b"), self.PROBLEM_MARKER)
        editor.setMarginType(1, QsciScintilla.MarginType.SymbolMargin)
        editor.setMarginWidth(1, 14)
        editor.setMarginMarkerMask(1, 1 << self.PROBLEM_MARKER)
        editor.SendScintilla(editor.SCI_INDICSETSTYLE, self.PROBLEM_INDICATOR,
                             editor.INDIC_SQUIGGLE)
        editor.SendScintilla(editor.SCI_INDICSETFORE, self.PROBLEM_INDICATOR,
                             QColor("#e74c3c"))
        editor.SendScintilla(editor.SCI_SETMOUSEDWELLTIME, 500)
        editor.SCN_DWELLSTART.connect(self._showHover)
        editor.SCN_DWELLEND.connect(lambda *_: QToolTip.hideText())

    def runCheck(self, force: bool = False) -> None:
        """Check the text against the AAS schema and mark the problems."""
        self.checkTimer.stop()
        text = self.editor.text()
        if len(text) > LIVE_CHECK_LIMIT and not force:
            self._showCheckOffer()
            return
        try:
            self._located = locate(text)
        except (ValueError, RecursionError):  # invalid JSON: check() reports it
            self._located = None
        try:
            self._problems = self.checker(text) if text.strip() else []
        except (ValueError, RecursionError) as e:  # number too long, nested too deep
            self._problems = [Problem((), f"Could not be checked: {e}", 0, 1, 1)]
        editor = self.editor
        self._clearMarks()
        done = start = 0  # characters and their bytes: problems come in text order
        for problem in sorted(self._problems, key=lambda p: p.start):
            start += len(text[done:problem.start].encode())
            done = problem.start
            end = start + len(text[problem.start:problem.end].encode())
            editor.SendScintilla(editor.SCI_INDICATORFILLRANGE, start,
                                 max(1, end - start))
            editor.markerAdd(problem.line - 1, self.PROBLEM_MARKER)
            item = QListWidgetItem(f"Line {problem.line}: {problem.message}")
            item.setData(Qt.ItemDataRole.UserRole, start)
            if problem.fix is not None:
                item.setData(Qt.ItemDataRole.UserRole + 1, problem.fix)
                item.setText(f"{item.text()}  ✎")
                item.setToolTip(f"Double-click: {problem.fix.title}")
            self.problemList.addItem(item)
        self.problemList.setVisible(bool(self._problems))
        self._updateBreadcrumb()

    def _clearMarks(self) -> None:
        editor = self.editor
        editor.markerDeleteAll(self.PROBLEM_MARKER)
        editor.SendScintilla(editor.SCI_SETINDICATORCURRENT, self.PROBLEM_INDICATOR)
        editor.SendScintilla(editor.SCI_INDICATORCLEARRANGE, 0,
                             editor.SendScintilla(editor.SCI_GETLENGTH))
        self.problemList.clear()

    def _showCheckOffer(self) -> None:
        self._problems = []
        self._located = None  # of another text: wrong for this one
        self._updateBreadcrumb()
        self._clearMarks()
        self.problemList.addItem("Large object: not checked while typing. "
                                 "Click here to check it (takes a few seconds)")
        self.problemList.show()

    def _goToProblem(self, item: QListWidgetItem) -> None:
        position = item.data(Qt.ItemDataRole.UserRole)
        if position is None:  # the offer to check a large object
            self.runCheck(force=True)
            return
        self.editor.SendScintilla(self.editor.SCI_GOTOPOS, position)
        self.editor.setFocus()

    def goToPath(self, path: tuple) -> None:
        """Put the cursor on a field: its key, else its value, else the start."""
        text = self.editor.text()
        try:
            located = locate(text)
        except ValueError:
            return
        start = located.keys.get(path, located.values.get(path, (0, 0)))[0]
        self.editor.SendScintilla(self.editor.SCI_GOTOPOS, len(text[:start].encode()))
        self.editor.setFocus()

    def _fixProblem(self, item: QListWidgetItem) -> None:
        fix: Optional[Fix] = item.data(Qt.ItemDataRole.UserRole + 1)
        if fix is not None:
            self._replace(fix.start, fix.end, fix.replacement)
            self.runCheck()

    def _problemMenu(self, point: QPoint) -> None:
        item = self.problemList.itemAt(point)
        if item is None:
            return
        menu = QMenu(self)
        menu.addAction("Go to", lambda: self._goToProblem(item))
        fix = item.data(Qt.ItemDataRole.UserRole + 1)
        if fix is not None:
            menu.addAction(f"Fix: {fix.title}", lambda: self._fixProblem(item))
        menu.exec(self.problemList.mapToGlobal(point))

    def _replace(self, start: int, end: int, replacement: str) -> None:
        """Replace text[start:end] (characters) as one undoable edit."""
        text = self.editor.text()
        startByte = len(text[:start].encode())
        endByte = startByte + len(text[start:end].encode())
        self.editor.SendScintilla(self.editor.SCI_SETSEL, startByte, endByte)
        self.editor.replaceSelectedText(replacement)

    # Completion

    def _initCompletion(self) -> None:
        self._completion: Optional[Completion] = None
        editor = self.editor
        # The list is not alphabetical: without this, typing on finds no item
        editor.SendScintilla(editor.SCI_AUTOCSETORDER, editor.SC_ORDER_CUSTOM)
        editor.SendScintilla(editor.SCI_AUTOCSETIGNORECASE, True)
        QShortcut(QKeySequence(COMPLETION_KEYS), self.editor,
                  activated=self.showCompletions,
                  context=Qt.ShortcutContext.WidgetShortcut)
        self.editor.SCN_CHARADDED.connect(self._onCharAdded)
        self.editor.userListActivated.connect(self._insertCompletion)

    def _onCharAdded(self, char: int) -> None:
        # Not in a large text: it is parsed up to the cursor, on every quote
        if char == ord('"') and self.editor.length() <= LIVE_CHECK_LIMIT:
            self.showCompletions()

    def _rootType(self) -> Optional[str]:
        if self.rootType is not None:
            return self.rootType
        if self.obj is not None:
            return type(self.obj).__name__
        match = re.search(r'"modelType"\s*:\s*"(\w+)"', self.editor.text())
        return match.group(1) if match else None

    def showCompletions(self) -> None:
        """Field names or listed values that fit at the cursor."""
        rootType = self._rootType()
        if rootType is None:
            return
        offset = self._cursorOffset()
        self._completion = completions(self.editor.text(), offset, rootType)
        if self._completion.items:
            self.editor.showUserList(1, self._completion.items)

    def _insertCompletion(self, listId: int, choice: str) -> None:
        completion = self._completion
        if completion is None or listId != 1:
            return
        text = self.editor.text()
        end = self._cursorOffset()
        if text[completion.start:completion.start + 1] == '"':
            # The rest of the string being typed, with its closing quote
            rest = re.compile(r'[\w:]*"').match(text, end)
            end = rest.end() if rest else end
        replacement = json.dumps(choice)
        if completion.kind == "key" and not re.compile(r"\s*:").match(text, end):
            replacement = f"{replacement}: "
        self._replace(completion.start, end, replacement)
        self._completion = None

    def _cursorOffset(self) -> int:
        return self._charOffset(
            self.editor.SendScintilla(self.editor.SCI_GETCURRENTPOS)
        )

    def _charOffset(self, bytePosition: int) -> int:
        """QScintilla positions count UTF-8 bytes; the checks count characters."""
        return len(self.editor.text().encode()[:bytePosition].decode(errors="ignore"))

    def _updateBreadcrumb(self) -> None:
        if self._located is None:
            self.breadcrumb.setText("")
            return
        position = self.editor.SendScintilla(self.editor.SCI_GETCURRENTPOS)
        self.breadcrumb.setText(pathLabel(pathAt(self._located,
                                                 self._charOffset(position))))

    def hoverText(self, bytePosition: int) -> str:
        """Problems at the position, else help for the field name there."""
        offset = self._charOffset(bytePosition)
        messages = [p.message for p in self._problems if p.start <= offset < p.end]
        if messages:
            return "\n".join(messages)
        if self._located is None:
            return ""
        path = pathAt(self._located, offset)
        start, end = self._located.keys.get(path, (0, 0))
        return fieldInfo(self._located, path) if start <= offset < end else ""

    def _showHover(self, position: int, x: int, y: int) -> None:
        text = self.hoverText(position) if position >= 0 else ""
        if text:
            QToolTip.showText(self.editor.mapToGlobal(QPoint(x, y)), plainTip(text),
                              self.editor)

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

    def _toolButton(self, icon: QIcon, tip: str,
                    checkable: bool = False) -> QToolButton:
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
        try:
            replacement = self._replacement(match)
        except (re.error, IndexError):  # e.g. \p or a group the regex lacks
            self.findCount.setText("Invalid replacement")
            return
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
        try:
            # Empty matches are not counted or shown: they are not replaced either
            newText = regex.sub(lambda m: self._replacement(m) if m.group() else "",
                                text)
        except (re.error, IndexError):
            self.findCount.setText("Invalid replacement")
            return
        self.editor.beginUndoAction()
        self.editor.selectAll()
        self.editor.replaceSelectedText(newText)
        self.editor.endUndoAction()

    def showObject(self, obj: object) -> None:
        self.obj = obj
        self.showText(objectText(obj))

    def showText(self, text: str) -> None:
        """Show text as unchanged: edits after it make the view dirty."""
        self._shownText = self.baseText = text
        if text != self.editor.text():  # else keep the cursor and scroll position
            self.editor.setText(text)
            digits = max(4, len(str(self.editor.lines())))
            self.editor.setMarginWidth(0, "0" * digits)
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

    def parse(self) -> object:
        """:raise ValueError with a message for the user"""
        text = self.editor.text()
        try:
            obj = json.loads(text, cls=AASFromJsonDecoder)
        except json.JSONDecodeError as e:
            self.editor.setCursorPosition(e.lineno - 1, e.colno - 1)
            raise ValueError(f"Invalid JSON, line {e.lineno}: {e.msg}") from e
        except (KeyError, TypeError, ValueError, RecursionError,
                NotImplementedError) as e:  # basyx: missing or wrong fields, year 10000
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


def objectText(obj: object) -> str:
    return json.dumps(obj, cls=AASToJsonEncoder, indent=2,
                      ensure_ascii=False)  # „ü“, not \u201e\u00fc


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
