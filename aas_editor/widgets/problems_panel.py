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
import threading
from typing import Callable, Dict, List

from PyQt6.QtCore import QModelIndex, QObject, Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut, QStandardItem, QStandardItemModel
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QTreeView, QVBoxLayout, \
    QWidget

from aas_editor.models.validation import ObjectProblems, validate
from aas_editor.package import Package
from aas_editor.widgets.deep_search_panel import HIT_ROLE, objectName, plural


class _Worker(QObject):
    finished = pyqtSignal(int, object)  # generation, List[ObjectProblems]


class ProblemsPanel(QWidget):
    checkFinished = pyqtSignal()
    resultSelected = pyqtSignal(tuple, tuple)  # objects, field path in the object
    resultActivated = pyqtSignal(tuple, tuple)  # double click or Enter

    def __init__(self, packs: Callable[[], List[Package]], parent: QWidget = None):
        super().__init__(parent)
        self.packs = packs
        self._generation = 0
        self._worker = _Worker(self)
        self._worker.finished.connect(self._showResult)

        self.checkBtn = QPushButton("Check files", self, clicked=self.check,
                                    toolTip="Check all open files against the AAS 3.1 "
                                            "schema")
        self.summaryLabel = QLabel(self, wordWrap=True)
        self.outdatedBtn = QPushButton("Files changed: check again", self,
                                       clicked=self.check, flat=True)
        self.outdatedBtn.hide()
        self.resultsView = QTreeView(self, headerHidden=True, uniformRowHeights=True)
        self.resultsView.setModel(QStandardItemModel(self.resultsView))
        self.resultsView.setEditTriggers(QTreeView.EditTrigger.NoEditTriggers)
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
        if self.summaryLabel.text():  # a check ran
            self.outdatedBtn.show()

    def check(self) -> None:
        """Check in a thread; a newer check makes an older one stale."""
        self._generation += 1
        generation = self._generation
        self.outdatedBtn.hide()
        self.summaryLabel.setText("Checking…")
        packs = list(self.packs())

        def run() -> None:
            try:
                result = validate(
                    packs, cancelled=lambda: generation != self._generation)
            except RuntimeError as e:  # files edited meanwhile
                result = e
            self._worker.finished.emit(generation, result)

        threading.Thread(target=run, daemon=True).start()

    def _showResult(self, generation: int, result) -> None:
        if generation != self._generation:
            return
        model: QStandardItemModel = self.resultsView.model()
        model.clear()
        if isinstance(result, Exception):
            self.summaryLabel.setText(f"Check failed, files changed: {result}")
        else:
            self._fillModel(model, result)
            count = sum(len(found.problems) for found in result)
            self.summaryLabel.setText(
                f"{plural(count, 'problem')} in {plural(len(result), 'object')}"
                if result else "No problems")
            self.resultsView.expandAll()
        self.checkFinished.emit()

    def _fillModel(self, model: QStandardItemModel,
                   result: List[ObjectProblems]) -> None:
        fileItems: Dict[int, QStandardItem] = {}
        for found in result:
            pack = found.objects[0]
            if id(pack) not in fileItems:
                fileItems[id(pack)] = QStandardItem(pack.name)
                fileItems[id(pack)].setToolTip(str(pack.file))
                model.appendRow(fileItems[id(pack)])
            path = " › ".join(objectName(o) for o in found.objects[1:])
            objectItem = QStandardItem(path)
            objectItem.setData((found.objects, ()), HIT_ROLE)
            fileItems[id(pack)].appendRow(objectItem)
            for field, message in found.problems:
                problemItem = QStandardItem(message)
                problemItem.setToolTip(message)
                problemItem.setData((found.objects, field), HIT_ROLE)
                objectItem.appendRow(problemItem)

    @staticmethod
    def _emitHit(index: QModelIndex, signal) -> None:
        hit = index.data(HIT_ROLE)
        if hit:
            signal.emit(*hit)
