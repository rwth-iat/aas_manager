#  Copyright (C) 2026  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
"""Problems panel: all open files checked against the AAS 3.1 schema."""
import logging
import threading
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from PyQt6.QtCore import QModelIndex, QObject, QPoint, Qt, QUrl, pyqtBoundSignal, \
    pyqtSignal
from PyQt6.QtGui import QDesktopServices, QKeySequence, QShortcut, QStandardItem, \
    QStandardItemModel
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QLabel, QMenu, QPushButton, \
    QTreeView, QVBoxLayout, QWidget

from aas_editor.models.validation import ObjectProblems, validate
from aas_editor.package import Package
from aas_editor.utils.file_check import FileCheck
from aas_editor.utils.util import plainTip
from aas_editor.widgets.deep_search_panel import HIT_ROLE, objectName, plural


FILE_ROLE = Qt.ItemDataRole.UserRole + 1003  # file of an unreadable-file entry


class _Worker(QObject):
    finished = pyqtSignal(int, object)  # generation, List[ObjectProblems]


class ProblemsPanel(QWidget):
    checkFinished = pyqtSignal()
    countChanged = pyqtSignal(int)  # problems listed, for the tab title
    resultSelected = pyqtSignal(tuple, tuple)  # objects, field path in the object
    resultActivated = pyqtSignal(tuple, tuple)  # double click or Enter
    repairRequested = pyqtSignal(str)  # file that could not be opened

    def __init__(self, packs: Callable[[], List[Package]],
                 parent: QWidget = None) -> None:
        super().__init__(parent)
        self.packs = packs
        self._generation = 0
        self._worker = _Worker(self)
        self._worker.finished.connect(self._showResult)
        self._checked = False  # whether a check of the open files was started
        # Files that could not be opened or lost objects:
        # (file, kind) -> title, rows, number of problems
        self._fileEntries: Dict[Tuple[Path, str], Tuple[str, List[str], int]] = {}
        self._checkCount = 0  # problems of the last check of the open files

        self.checkBtn = QPushButton("Check files", self, clicked=self.check,
                                    toolTip="Check all open files against the AAS 3.1 "
                                            "schema")
        self.summaryLabel = QLabel(self, wordWrap=True,
                                   textFormat=Qt.TextFormat.PlainText)
        self.outdatedBtn = QPushButton("Files changed: check again", self,
                                       clicked=self.check, flat=True)
        self.outdatedBtn.hide()
        self.resultsView = QTreeView(self, headerHidden=True, uniformRowHeights=True)
        self.resultsView.setModel(QStandardItemModel(self.resultsView))
        self.resultsView.setEditTriggers(QTreeView.EditTrigger.NoEditTriggers)
        self.resultsView.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.resultsView.customContextMenuRequested.connect(self._contextMenu)
        self.resultsView.clicked.connect(
            lambda index: self._emitHit(index, self.resultSelected))
        # Not 'activated': on macOS that is Cmd+O, not double click or Enter
        self.resultsView.doubleClicked.connect(
            lambda index: self._emitHit(index, self.resultActivated))
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            QShortcut(QKeySequence(key), self.resultsView,
                      context=Qt.ShortcutContext.WidgetShortcut,
                      activated=lambda: self._emitHit(self.resultsView.currentIndex(),
                                                      self.resultActivated))

        top = QHBoxLayout()
        top.addWidget(self.checkBtn)
        top.addWidget(self.summaryLabel, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 0)
        layout.addLayout(top)
        layout.addWidget(self.outdatedBtn)
        layout.addWidget(self.resultsView)

    def markOutdated(self) -> None:
        """Files were edited after the check: offer to check again."""
        if self._checked:
            self.outdatedBtn.show()

    def check(self) -> None:
        """Check in a thread; a newer check makes an older one stale."""
        self._generation += 1
        generation = self._generation
        self._checked = True
        self.outdatedBtn.hide()
        self.summaryLabel.setText("Checking…")
        packs = list(self.packs())

        def run() -> None:
            try:
                result = validate(
                    packs, cancelled=lambda: generation != self._generation)
            except RuntimeError as e:  # files edited meanwhile
                result = e
            except Exception as e:  # else the panel would wait forever
                logging.exception("Check failed")
                result = e
            self._worker.finished.emit(generation, result)

        threading.Thread(target=run, daemon=True).start()

    def _showResult(self, generation: int,
                    result: Optional[List[ObjectProblems]]) -> None:
        packs = list(self.packs())
        if generation != self._generation:
            return
        model: QStandardItemModel = self.resultsView.model()
        model.clear()
        self._addFileChecks()
        if isinstance(result, Exception):
            reason = "files changed" if isinstance(result, RuntimeError) else "error"
            self.summaryLabel.setText(f"Check failed, {reason}: {result}")
            self._checkCount = 0
        else:
            self._fillModel(model, result)
            count = sum(len(found.problems) for found in result)
            self._checkCount = count
            self.summaryLabel.setText(
                f"{plural(count, 'problem')} in {plural(len(result), 'object')}"
                if result else "No problems" if packs else "No files open")
            self.resultsView.expandAll()
        self.countChanged.emit(self.count())
        self.checkFinished.emit()

    def _fillModel(self, model: QStandardItemModel,
                   result: List[ObjectProblems]) -> None:
        fileItems: Dict[int, QStandardItem] = {}
        for found in result:
            pack = found.objects[0]
            if id(pack) not in fileItems:
                fileItems[id(pack)] = QStandardItem(pack.name)
                fileItems[id(pack)].setToolTip(plainTip(str(pack.file)))
                model.appendRow(fileItems[id(pack)])
            path = " › ".join(objectName(o) for o in found.objects[1:])
            objectItem = QStandardItem(path)
            objectItem.setData((found.objects, ()), HIT_ROLE)
            fileItems[id(pack)].appendRow(objectItem)
            for field, message in found.problems:
                problemItem = QStandardItem(message)
                problemItem.setToolTip(plainTip(message))
                problemItem.setData((found.objects, field), HIT_ROLE)
                objectItem.appendRow(problemItem)

    # Files that could not be opened

    def showFileCheck(self, check: FileCheck, readerError: str) -> None:
        """List a file the reader refused, with its problems, on top."""
        self._fileEntries[(check.file, "check")] = (
            f"{check.file.name}: {plural(len(check.problems), 'problem')} against "
            f"the AAS 3.1 schema (normal opening failed)",
            self._fileCheckRows(check, readerError), len(check.problems))
        self._refreshFileEntries()
        self.summaryLabel.setText(
            f"{check.file.name} could not be opened: "
            f"{plural(len(check.problems), 'problem')} against the "
            f"schema"
        )

    def showDropped(self, pack: Package) -> None:
        """List what tolerant reading left out of a file: lost when saving over it."""
        count = len(pack.dropped)
        self._fileEntries[(Path(pack.file), "dropped")] = (
            f"{Path(pack.file).name}: opened in tolerant mode, "
            f"{plural(count, 'object')} dropped",
            [dropped.text() for dropped in pack.dropped], count)
        self._refreshFileEntries()
        name = Path(pack.file).name
        self.summaryLabel.setText(f"{plural(count, 'object')} of {name} could not be "
                                  f"read and are missing")

    def count(self) -> int:
        return self._checkCount + sum(entry[2] for entry in self._fileEntries.values())

    def removeUnopened(self, openFiles: Iterable[str | Path]) -> None:
        """A new open: entries of files that are not open belong to old attempts."""
        openFiles = {Path(f).absolute() for f in openFiles}
        for key in [k for k in self._fileEntries if k[0].absolute() not in openFiles]:
            del self._fileEntries[key]
        self._refreshFileEntries()

    def removeFileCheck(self, file: Path) -> None:
        """Remove all entries of a file, however its path was written."""
        file = Path(file).absolute()
        for key in [k for k in self._fileEntries if k[0].absolute() == file]:
            del self._fileEntries[key]
        self._refreshFileEntries()

    def copyFileCheck(self, file: Path) -> None:
        lines = [str(file)]
        for (entryFile, _), (title, rows, _) in self._fileEntries.items():
            if entryFile == Path(file):
                lines += [title, *rows]
        QApplication.clipboard().setText("\n".join(lines))

    def _refreshFileEntries(self) -> None:
        model: QStandardItemModel = self.resultsView.model()
        for row in reversed(range(model.rowCount())):
            if model.index(row, 0).data(FILE_ROLE) is not None:
                model.removeRow(row)
        self._addFileChecks()
        self.resultsView.expandAll()
        self.countChanged.emit(self.count())

    def _addFileChecks(self) -> None:
        model: QStandardItemModel = self.resultsView.model()
        # What was lost first: it matters more than why
        entries = sorted(self._fileEntries.items(), key=lambda e: e[0][1] != "dropped")
        for row, ((file, _), (title, rows, _)) in enumerate(entries):
            fileItem = QStandardItem(title)
            fileItem.setToolTip(
                plainTip(f"{file}\nRight-click: copy, open the file, remove"))
            fileItem.setData(str(file), FILE_ROLE)
            for text in rows:
                child = QStandardItem(text)
                child.setToolTip(plainTip(text))
                child.setData(str(file), FILE_ROLE)
                fileItem.appendRow(child)
            model.insertRow(row, fileItem)

    @staticmethod
    def _fileCheckRows(check: FileCheck, readerError: str) -> List[str]:
        rows = [f"Reader: {readerError}"]
        if check.part:
            rows.append(f"Checked part: {check.part}")
        if check.error:
            rows.append(check.error)
        elif not check.problems:
            rows.append("No problems against the AAS 3.1 schema")
        return rows + [problem.text() for problem in check.problems]

    def _contextMenu(self, point: QPoint) -> None:
        file = self.resultsView.indexAt(point).data(FILE_ROLE)
        if file is not None:
            self.fileMenu(file).exec(self.resultsView.viewport().mapToGlobal(point))

    def fileMenu(self, file: str) -> QMenu:
        menu = QMenu(self)
        opened = {Path(pack.file).absolute() for pack in self.packs()}
        # Not opened, not even tolerantly: a repair of an open file would not reload it
        if (Path(file), "check") in self._fileEntries \
                and Path(file).absolute() not in opened:
            menu.addAction("Repair in AAS Manager",
                           lambda: self.repairRequested.emit(file))
        menu.addAction("Copy the list", lambda: self.copyFileCheck(Path(file)))
        menu.addAction("Open the file in its app", lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(file)))
        menu.addAction("Remove from the list", lambda: self.removeFileCheck(Path(file)))
        return menu

    @staticmethod
    def _emitHit(index: QModelIndex, signal: pyqtBoundSignal) -> None:
        hit = index.data(HIT_ROLE)
        if hit:
            signal.emit(*hit)
