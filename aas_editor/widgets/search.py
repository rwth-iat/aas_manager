#  Copyright (C) 2021  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/

from bisect import bisect_left, bisect_right
from typing import List, Optional, Tuple

from PyQt6.QtCore import QAbstractItemModel, QModelIndex, QPersistentModelIndex, QTimer
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QToolButton, QTreeView, QWidget

from aas_editor.models.search_proxy_model import SearchProxyModel, treePath
from aas_editor.settings.icons import NEXT_ICON, PREV_ICON, FILTER_ICON, REGEX_ICON, CASE_ICON, CLOSE_ICON
from aas_editor.widgets.toolbar import ToolBar
from aas_editor.widgets.editWidgets import LineEdit


def searchBarAround(widget: Optional[QWidget], area: QWidget,
                    areaTarget: QWidget) -> Optional[QWidget]:
    """Search widget of the pane holding the widget: areaTarget in area, else the
    search bar of its tab; None outside both."""
    while widget is not None:
        if widget is area:
            return areaTarget
        bar = getattr(widget, "searchBar", None)
        if isinstance(bar, SearchBar):
            return bar
        widget = widget.parentWidget()
    return None


class SearchBar(ToolBar):
    def __init__(self, view: QTreeView, filterColumns: List[int], parent: QWidget, closable=False):
        super(SearchBar, self).__init__(parent)
        self.view = view
        self.filterColumns = filterColumns

        self.searchLine = LineEdit(self)
        self.searchLine.setClearButtonEnabled(True)
        self.searchLine.setPlaceholderText("Search")
        self.countLabel = QLabel(self, toolTip="Found objects")
        self.countLabel.setContentsMargins(4, 0, 4, 0)
        self.filterBtn = QToolButton(self, icon=FILTER_ICON, toolTip="Filter",
                                    statusTip="Leave only matching items", checkable=True)
        self.filterBtn.setAutoRaise(True)
        self.regexBtn = QToolButton(self, icon=REGEX_ICON, toolTip="Regex",
                                    statusTip="Use regular expression", checkable=True)
        self.regexBtn.setAutoRaise(True)
        self.caseBtn = QToolButton(self, icon=CASE_ICON, toolTip="Match case",
                                   statusTip="Match upper/under case", checkable=True)
        self.caseBtn.setAutoRaise(True)
        self.nextBtn = QToolButton(self, icon=NEXT_ICON, toolTip="Next",
                                   statusTip="Navigate to the next occurrence")
        self.nextBtn.setAutoRaise(True)
        self.prevBtn = QToolButton(self, icon=PREV_ICON, toolTip="Previous",
                                   statusTip="Navigate to the previous occurrence")
        self.prevBtn.setAutoRaise(True)
        self.closeBtn = QToolButton(self, icon=CLOSE_ICON, toolTip="Close",
                                    statusTip="Close search bar")
        if not closable:
            self.closeBtn.hide()
        self.closeBtn.setAutoRaise(True)

        self.foundItems: List[QPersistentModelIndex] = []
        # Found rows sorted in view order; None after the view changed
        self._rows: Optional[List[Tuple[Tuple[int, ...], QPersistentModelIndex]]] = None
        self.setModel(view.model())
        # Typing restarts the timer: one search after a pause, not one per key
        self.searchTimer = QTimer(self, singleShot=True, interval=200, timeout=self.search)

        self.buildHandlers()
        self.initLayout()

    def buildHandlers(self):
        self.view.modelChanged.connect(self.onModelChanged)
        self.closeBtn.clicked.connect(lambda: self.toggleView(False))
        self.nextBtn.clicked.connect(self.next)
        self.prevBtn.clicked.connect(self.previous)

        self.caseBtn.toggled.connect(self.search)
        self.filterBtn.toggled.connect(self.search)
        self.regexBtn.toggled.connect(self.search)
        self.searchLine.textChanged.connect(self.searchTimer.start)

    def closeBar(self):
        self.searchLine.setText("")
        self.hide()

    def setModel(self, model):
        if isinstance(model, SearchProxyModel):
            self.model = model
        else:
            self.model = SearchProxyModel()
        for signal in (self.model.layoutChanged, self.model.modelReset,
                       self.model.rowsInserted, self.model.rowsRemoved):
            signal.connect(self._resetRows)
        if self.view.selectionModel():
            self.view.selectionModel().currentChanged.connect(self.updateCount)

    def onModelChanged(self, model: QAbstractItemModel) -> None:
        """Search the new model too, but leave the selection to the user."""
        self.setModel(model)
        self.search(select=False)

    def search(self, select: bool = True) -> None:
        self.searchTimer.stop()
        # Drop old hits first: Qt updates every live persistent index on refilter
        self.foundItems = []
        self._rows = None
        self.foundItems = self.model.search(self.searchLine.text(),
                                            filterColumns=self.filterColumns,
                                            regExp=self.regexBtn.isChecked(),
                                            filter=self.filterBtn.isChecked(),
                                            matchCase=self.caseBtn.isChecked())
        if self.foundItems and select:
            self.view.setCurrentIndex(QModelIndex(self.foundItems[0]))
        self.updateCount()
        self.view.viewport().update()

    def updateCount(self) -> None:
        """'2 of 17' on a found object, '17 found' elsewhere."""
        if not self.searchLine.text():
            self.countLabel.setText("")
            return
        paths = self._paths()
        current = treePath(self.view.currentIndex())
        position = bisect_left(paths, current)
        if not paths:
            self.countLabel.setText("No results")
        elif position < len(paths) and paths[position] == current:
            self.countLabel.setText(f"{position + 1} of {len(paths)}")
        else:
            self.countLabel.setText(f"{len(paths)} found")

    def _resetRows(self) -> None:
        self._rows = None

    def _paths(self) -> List[Tuple[int, ...]]:
        """Tree paths of found rows in view order, cached until the view changes."""
        if self._rows is None:
            # Objects, not cells: a row matching in two columns counts once
            byPath = {}
            for hit in self.foundItems:
                if not hit.isValid():  # its row was removed
                    continue
                byPath.setdefault(treePath(QModelIndex(hit)), hit)
            self._rows = sorted(byPath.items())
        return [path for path, _ in self._rows]

    def next(self) -> None:
        paths = self._paths()
        i = bisect_right(paths, treePath(self.view.currentIndex()))
        if i < len(paths):
            self.view.setCurrentIndex(QModelIndex(self._rows[i][1]))

    def previous(self):
        paths = self._paths()
        i = bisect_left(paths, treePath(self.view.currentIndex()))
        if i > 0:
            self.view.setCurrentIndex(QModelIndex(self._rows[i - 1][1]))

    def toggleViewAction(self):
        return QAction("SearchBar", self,
                       statusTip="Show/hide search bar",
                       toggled=self.toggleView,
                       checkable=True,
                       # isHidden: isVisible is False until the window is shown
                       checked=not self.isHidden())

    def toggleView(self, toggled: bool):
        if toggled:
            self.show()
        else:
            self.hide()

    def showFocused(self):
        self.show()
        self.searchLine.setFocus()

    def initLayout(self):
        pathLayout = QHBoxLayout()
        pathLayout.setContentsMargins(0, 0, 0, 0)
        pathLayout.setSpacing(0)
        pathLayout.addWidget(self.searchLine)
        pathLayout.addWidget(self.countLabel)
        pathLayout.addWidget(self.prevBtn)
        pathLayout.addWidget(self.nextBtn)
        pathLayout.addWidget(self.filterBtn)
        pathLayout.addWidget(self.caseBtn)
        pathLayout.addWidget(self.regexBtn)
        pathLayout.addWidget(self.closeBtn)
        searchBtns = QWidget(self)
        searchBtns.setLayout(pathLayout)
        self.addWidget(searchBtns)
