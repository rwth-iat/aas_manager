# -*- coding: utf-8 -*-

#  Copyright (C) 2021  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/

# Main window layout; edited by hand (its .ui source is gone, do not run pyuic)
import typing

from PyQt6 import QtCore, QtWidgets
from PyQt6.QtWidgets import QFrame, QWidget, QHBoxLayout

from aas_editor.models import PacksTable, StandardTable, PackTreeViewItem
from aas_editor.settings import EXTENDED_COLUMNS_IN_PACK_TABLE, APP_LOGO
from aas_editor.settings.app_settings import TOOLBARS_HEIGHT, AppSettings, \
    DEFAULT_COLUMNS_IN_PACKS_TABLE, WINDOW_TITLE, PACKAGE_ROLE
from aas_editor.widgets import ToolBar, ItemPane
from aas_editor.treeviews.treeview_pack import PackTreeView
from aas_editor.widgets.deep_search_panel import DeepSearchPanel
from aas_editor.widgets.problems_panel import ProblemsPanel


class Ui_MainWindow(object):
    def setupUi(self, MainWindow):
        MainWindow.setWindowIcon(APP_LOGO)
        MainWindow.setAutoFillBackground(True)
        self.centralwidget = QtWidgets.QWidget(MainWindow)
        self.gridLayout = QtWidgets.QGridLayout(self.centralwidget)
        self.gridLayout.setContentsMargins(2, 0, 2, 0)

        self.splitter = QtWidgets.QSplitter(self.centralwidget)
        self.mainLayoutWidget = QtWidgets.QWidget(self.splitter)
        self.mainVerticalLayout = self.setupMainLayout(parent=self.mainLayoutWidget)

        self.packTreeModel = self.setupMainTreeModel()
        self.mainTreeView = self.setupMainTreeView(parent=self.mainLayoutWidget, model=self.packTreeModel)

        self.toolBar = ToolBar(self.mainLayoutWidget)
        self.toolBarWidget = self.setupToolbar(widgetsInside=(self.toolBar,))

        # Left pane: file tree and search in all fields, like the VS Code sidebar
        self.filesPage = QWidget()
        filesLayout = QtWidgets.QVBoxLayout(self.filesPage)
        filesLayout.setContentsMargins(0, 0, 0, 0)
        filesLayout.setSpacing(5)
        filesLayout.addWidget(self.toolBarWidget)
        filesLayout.addWidget(self.mainTreeView)
        model = self.packTreeModel

        def openPacks() -> list:
            return [model.index(row, 0).data(PACKAGE_ROLE)
                    for row in range(model.rowCount())]

        self.deepSearchPanel = DeepSearchPanel(packs=openPacks)
        self.problemsPanel = ProblemsPanel(packs=openPacks)
        self.leftTabWidget = QtWidgets.QTabWidget(self.mainLayoutWidget,
                                                  documentMode=True)
        self.leftTabWidget.addTab(self.filesPage, "Files")
        self.leftTabWidget.addTab(self.deepSearchPanel, "Search")
        self.leftTabWidget.addTab(self.problemsPanel, "Problems")
        self.mainVerticalLayout.addWidget(self.leftTabWidget)

        # Sub part
        self.subLayoutWidget = QtWidgets.QWidget(self.splitter)
        self.subVerticalLayout = self.setupSubLayout(parent=self.subLayoutWidget)

        self.splitterTabWidgets = QtWidgets.QSplitter(self.subLayoutWidget)
        self.splitterTabWidgets.setOrientation(QtCore.Qt.Orientation.Horizontal)
        self.splitterTabWidgets.setFrameShape(QFrame.Shape.StyledPanel)
        self.subVerticalLayout.addWidget(self.splitterTabWidgets)

        self.itemPane = ItemPane(parent=self.splitterTabWidgets)
        self.gridLayout.addWidget(self.splitter, 1, 0, 1, 1)
        MainWindow.setCentralWidget(self.centralwidget)

        self.statusbar = QtWidgets.QStatusBar(MainWindow)
        MainWindow.setStatusBar(self.statusbar)

        self.retranslateUi(MainWindow)
        QtCore.QMetaObject.connectSlotsByName(MainWindow)

    def retranslateUi(self, MainWindow):
        _translate = QtCore.QCoreApplication.translate
        MainWindow.setWindowTitle(f"{WINDOW_TITLE}[*]")

    def setOrientation(self, o: QtCore.Qt.Orientation):
        if o == QtCore.Qt.Orientation.Horizontal:
            self.splitter.setOrientation(QtCore.Qt.Orientation.Horizontal)
            AppSettings.ORIENTATION.setValue(QtCore.Qt.Orientation.Horizontal)
        elif o == QtCore.Qt.Orientation.Vertical:
            self.splitter.setOrientation(QtCore.Qt.Orientation.Vertical)
            AppSettings.ORIENTATION.setValue(QtCore.Qt.Orientation.Vertical)

    def setupToolbar(self, widgetsInside: typing.Iterable):
        toolBarHLayout = QHBoxLayout()
        toolBarHLayout.setContentsMargins(0, 0, 0, 0)
        for widget in widgetsInside:
            toolBarHLayout.addWidget(widget)
        toolBarWidget = QWidget()
        toolBarWidget.setFixedHeight(TOOLBARS_HEIGHT)
        toolBarWidget.setLayout(toolBarHLayout)
        return toolBarWidget

    def setupMainTreeView(self, parent, model: StandardTable) -> PackTreeView:
        mainTreeView = PackTreeView(parent)
        mainTreeView.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        mainTreeView.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        mainTreeView.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        mainTreeView.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        mainTreeView.setModelWithProxy(model)
        for column in range(model.columnCount(), 2, -1):
            mainTreeView.hideColumn(column)
        return mainTreeView

    def setupMainLayout(self, parent) -> QtWidgets.QVBoxLayout:
        mainVerticalLayout = QtWidgets.QVBoxLayout(parent)
        mainVerticalLayout.setSizeConstraint(QtWidgets.QLayout.SizeConstraint.SetDefaultConstraint)
        mainVerticalLayout.setContentsMargins(0, 0, 0, 0)
        mainVerticalLayout.setSpacing(5)
        return mainVerticalLayout

    def setupSubLayout(self, parent) -> QtWidgets.QVBoxLayout:
        subVerticalLayout = QtWidgets.QVBoxLayout(parent)
        subVerticalLayout.setSizeConstraint(QtWidgets.QLayout.SizeConstraint.SetDefaultConstraint)
        subVerticalLayout.setContentsMargins(0, 0, 0, 0)
        return subVerticalLayout

    def setupMainTreeModel(self) -> StandardTable:
        columns_in_packs_table = list(DEFAULT_COLUMNS_IN_PACKS_TABLE)
        columns_in_packs_table.extend(EXTENDED_COLUMNS_IN_PACK_TABLE)
        return PacksTable(columns_in_packs_table, PackTreeViewItem(None, None))
