#  Copyright (C) 2021  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
import logging
from pathlib import Path
from typing import List, Optional, Tuple

from PyQt6.QtWebEngineCore import QWebEngineSettings, QWebEngineProfile
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtCore import pyqtSignal, QModelIndex, QPersistentModelIndex, QUrl, \
    QStandardPaths, Qt, QAbstractItemModel, QAbstractProxyModel, QObject
from PyQt6.QtGui import QAction, QCloseEvent, QShortcut, QIcon, QResizeEvent
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QTabWidget, QHBoxLayout, QFrame, \
    QSplitter, QPushButton, QMessageBox, QToolButton, QFileDialog, QLabel, QLayout, \
    QSizePolicy, QComboBox, QStackedWidget

from aas_editor.models.search_proxy_model import treePath
from aas_editor.models.table_standard import history
from aas_editor.settings.app_settings import *
from aas_editor.settings.icons import FORWARD_ICON, BACK_ICON
from aas_editor.settings.shortcuts import SC_BACK, SC_FORWARD, SC_SEARCH
from aas_editor.utils.util import plainTip
from aas_editor.utils.util_classes import ClassesInfo
from aas_editor.utils.util_type import getTypeName
from aas_editor.widgets import SearchBar, ToolBar
from aas_editor.widgets import LineEdit
from aas_editor.views import ItemView, specificViews
from aas_editor.widgets.json_view import JsonView, objectText
from aas_editor.widgets.load_web_btn import LoadWebBtn
from aas_editor.widgets.repair_view import RepairView
from basyx.aas.model import Referable

class PathBar(QWidget):
    """Path of the open item as clickable segments, like the Finder path bar"""
    itemClicked = pyqtSignal(QModelIndex)

    def __init__(self, parent: QWidget = None) -> None:
        super().__init__(parent)
        self.segments: List[QToolButton] = []
        # Any width: segments collapse to icons, then get clipped
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        layout = QHBoxLayout(self)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addStretch()

    def setIndex(self, index: QModelIndex) -> None:
        layout = self.layout()
        while layout.count() > 1:
            layout.takeAt(0).widget().setParent(None)
        self.segments = []
        while index.isValid():
            parentObj = index.parent().data(OBJECT_ROLE)
            if self.segments and ClassesInfo.hasPackViewAttrs(type(parentObj)):
                index = index.parent()  # group like "submodels": skip, unless open
                continue
            name = index.data(Qt.ItemDataRole.DisplayRole)
            button = QToolButton(self, toolTip=plainTip(name), accessibleName=name,
                                 autoRaise=True,
                                 icon=index.data(Qt.ItemDataRole.DecorationRole) or QIcon())
            item = QPersistentModelIndex(index)
            button.clicked.connect(lambda _, item=item: self.itemClicked.emit(QModelIndex(item)))
            self.segments.insert(0, button)
            index = index.parent()
        for i, button in enumerate(self.segments):
            if i:
                layout.insertWidget(layout.count() - 1, QLabel("›", self))
            layout.insertWidget(layout.count() - 1, button)
        self._fit()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        """Show names; if too narrow, show leading segments as icons only"""
        for button in self.segments:
            button.setText(_label(button.accessibleName()))
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        for button in self.segments[:-1]:
            if self.layout().sizeHint().width() <= self.width():
                break
            if button.icon().isNull():
                button.setText("…")
            else:
                button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        overflow = self.layout().sizeHint().width() - self.width()
        if self.segments and overflow > 0:
            last = self.segments[-1]
            metrics = last.fontMetrics()
            name = last.accessibleName()
            last.setText(_label(metrics.elidedText(
                name, Qt.TextElideMode.ElideRight,
                metrics.horizontalAdvance(name) - overflow)))


def _label(name: str) -> str:
    """Button text showing the name: a single & would underline the next letter."""
    return name.replace("&", "&&")


class ItemPane(QWidget):
    """Right pane: one object of the file tree, in views chosen by the tab bar:
    Detail (attribute tree), JSON and Specific (best matching custom view)."""
    currItemChanged = pyqtSignal(['QModelIndex'])
    openedWindows: List["ItemPane"] = []  # keep "Open in new window" panes alive

    def __init__(self, packItem: QModelIndex = QModelIndex(), parent: QWidget = None,
                 treeViewCls: Optional[type] = None,
                 treeViewClsKwargs: Optional[dict] = None) -> None:
        super().__init__(parent)
        self.icon = QIcon()
        self.initActions()

        self.pathBar = PathBar(self)
        self.pathBar.itemClicked.connect(self.openItem)
        self.objTypeLine = LineEdit(self, placeholderText="Object Type")
        self.objTypeLine.setFixedWidth(168)
        self.objTypeLine.setReadOnly(True)

        globalSettings = QWebEngineProfile.defaultProfile().settings()
        globalSettings.setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled, True)
        self.mediaWidget = QWebEngineView()
        self.loadWebBtn = LoadWebBtn(self.mediaWidget, self)
        self.saveMediaAsBtn = QPushButton(f"Save media as...", self,
                                          toolTip="Save media file as...",
                                          clicked=lambda: self.saveMediaAsWithDialog(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)))
        self.saveMediaBtn = QPushButton(f"Save media on desktop", self,
                                        toolTip="Save media file on desktop",
                                        clicked=lambda: self.saveMediaAsWithDialog(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation)))
        self.mediaViewWidget = QWidget()
        mediaViewWidgetLayout = QVBoxLayout(self.mediaViewWidget)
        mediaViewWidgetLayout.setContentsMargins(0, 0, 0, 0)
        mediaViewWidgetLayout.addWidget(self.loadWebBtn)
        mediaViewWidgetLayout.addWidget(self.mediaWidget)
        mediaViewWidgetLayout.addWidget(self.saveMediaBtn)
        mediaViewWidgetLayout.addWidget(self.saveMediaAsBtn)
        self.mediaViewWidget.hide()

        if treeViewCls is None:
            from aas_editor.treeviews.treeview_detailed import AttrsTreeView
            treeViewCls = AttrsTreeView
        self.attrsTreeView = treeViewCls(self) if not treeViewClsKwargs else treeViewCls(self, **treeViewClsKwargs)
        self.attrsTreeView.setFrameShape(QFrame.Shape.NoFrame)
        self.attrsTreeView.openInCurrTabClicked.connect(self.openItem)
        self.attrsTreeView.openInNewWindowClicked.connect(ItemPane.openItemInNewWindow)

        self.initToolbar()
        self.searchBar = SearchBar(self.attrsTreeView, parent=self,
                                   filterColumns=[ATTRIBUTE_COLUMN, VALUE_COLUMN], closable=True)
        self.searchBar.hide()

        self.jsonView = JsonView(self)
        self.jsonView.applyRequested.connect(self._applyJson)
        self.repairView = RepairView(self)
        self.repairView.closed.connect(
            lambda: self.paneStack.setCurrentWidget(self.normalPage))

        # Specific tab: the best matching view; a choice if several match
        self.specificChoice = QComboBox(self, toolTip="Views for this object")
        self.specificChoice.hide()
        self.specificChoice.currentIndexChanged.connect(lambda _: self._showSpecific())
        self.specificStack = QStackedWidget(self)
        self.specificError = QLabel(self, wordWrap=True,
                                    textFormat=Qt.TextFormat.PlainText)
        self.specificError.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.specificStack.addWidget(self.specificError)
        self._matches: List[type] = []
        self._views: dict = {}  # view class -> ItemView instance, reused
        self._preferredPage: Optional[QWidget] = None  # user's last chosen tab
        self._switchingTab = False
        self._watchedModels = set()
        # Model and places of the shown item and the history's items while the rows
        # of an ancestor are rebuilt
        self._rebuilt: Optional[tuple] = None
        history.replayed.connect(self._onReplayed)

        self.packItem = QPersistentModelIndex(QModelIndex())
        self.prevItems = []
        self.nextItems = []
        self._initLayout()
        if packItem.isValid():
            self.openItem(packItem)
        else:
            self.openEmptyItem()

    def initToolbar(self):
        self.toolBar = ToolBar(self)
        self.toolBar.addAction(self.attrsTreeView.collapseAllAct)
        self.toolBar.addAction(self.attrsTreeView.expandAllAct)
        self.toolBar.addSeparator()
        self.toolBar.addAction(self.attrsTreeView.undoAct)
        self.toolBar.addAction(self.attrsTreeView.redoAct)
        self.toolBar.addAction(self.attrsTreeView.editCreateInDialogAct)
        self.toolBar.addAction(self.attrsTreeView.addAct)

        self.navBar = ToolBar(self)
        self.navBar.addAction(self.backAct)
        self.navBar.addAction(self.forwardAct)

    # noinspection PyArgumentList
    def initActions(self):
        self.backAct = QAction(BACK_ICON, "Back", self,
                               statusTip=f"Go back one item",
                               toolTip=f"Go back one item",
                               shortcut=SC_BACK,
                               triggered=lambda: self.openPrevItem(),
                               enabled=False)

        self.forwardAct = QAction(FORWARD_ICON, "Forward", self,
                                  statusTip=f"Go forward one item",
                                  toolTip=f"Go forward one item",
                                  shortcut=SC_FORWARD,
                                  triggered=lambda: self.openNextItem(),
                                  enabled=False)

    @classmethod
    def openItemInNewWindow(cls, packItem: QModelIndex) -> "ItemPane":
        pane = cls(packItem)
        pane.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        pane.resize(800, 500)
        # The main window's Find does not reach this window
        pane.findShortcut = QShortcut(SC_SEARCH, pane, activated=pane.find)
        cls.openedWindows.append(pane)
        pane.destroyed.connect(lambda: cls.openedWindows.remove(pane))
        pane.show()
        return pane

    def openItem(self, packItem: QModelIndex):
        if not packItem == QModelIndex(self.packItem):
            self.nextItems.clear()
            if self.packItem.isValid():
                self.prevItems.append(self.packItem)
            self._openItem(packItem)

    def openPrevItem(self):
        if self.prevItems:
            prevItem = self.prevItems.pop()
            if self.packItem.isValid():
                self.nextItems.append(self.packItem)
            self._openItem(QModelIndex(prevItem))

    def openNextItem(self):
        if self.nextItems:
            nextItem = self.nextItems.pop()
            if self.packItem.isValid():
                self.prevItems.append(self.packItem)
            self._openItem(QModelIndex(nextItem))

    def openEmptyItem(self):
        self._openItem(QModelIndex())

    def _openItem(self, packItem: QModelIndex):
        # Same item: only its object was replaced. Typed JSON stays; Apply tells
        # about the other edit. Asking here would apply it inside that edit.
        sameItem = packItem.isValid() \
            and packItem.siblingAtColumn(0) == QModelIndex(self.packItem)
        if not sameItem:
            self._resolveUnappliedJson()
        self.packItem = QPersistentModelIndex(packItem.siblingAtColumn(0))
        model = packItem.model()
        if model is not None and id(model) not in self._watchedModels:
            self._watchedModels.add(id(model))
            model.rowsAboutToBeRemoved.connect(self._onRowsAboutToBeRemoved)
            model.rowsRemoved.connect(self._onRowsRemoved)
            model.rowsInserted.connect(self._onRowsInserted)
            model.dataChanged.connect(self._onDataChanged)

        self.packItemObj = self.packItem.data(OBJECT_ROLE)
        if sameItem and self.jsonView.isDirty():
            self.jsonView.obj = self.packItemObj  # what Revert shows
        self.updateMediaWidget()
        self._showNames()
        self.objTypeLine.setText(getTypeName(type(self.packItemObj))
                                 if self.packItem.isValid() else "")

        icon = self.packItem.data(Qt.ItemDataRole.DecorationRole)
        if icon:
            self.setWindowIcon(icon)
        self.attrsTreeView.newPackItem(self.packItem)
        self._updateViews(sameItem)
        self.currItemChanged.emit(QModelIndex(self.packItem))
        self._updateNavActs()

    def _showNames(self) -> None:
        self.pathBar.setIndex(QModelIndex(self.packItem))
        self.setWindowTitle(self.packItem.data(Qt.ItemDataRole.DisplayRole))

    def _updateNavActs(self) -> None:
        self.forwardAct.setEnabled(bool(self.nextItems))
        self.backAct.setEnabled(bool(self.prevItems))

    def _onRowsAboutToBeRemoved(self) -> None:
        """Rows of an edited object are rebuilt: remember where the shown one and
        those of the history are."""
        model = self.packItem.model()
        if model is not None and self._rebuilt is None and _refreshing(model):
            places = [[(item, treePath(QModelIndex(item)), item.data(NAME_ROLE))
                       for item in items]
                      for items in ([self.packItem], self.prevItems, self.nextItems)]
            self._rebuilt = (model, places)

    def _onRowsRemoved(self) -> None:
        """A removed object leaves no stale view or history entry behind."""
        if self._rebuilt is not None:
            return  # found again in _onDataChanged
        self.prevItems = self._remaining(self.prevItems)
        self.nextItems = self._remaining(self.nextItems)
        self._updateNavActs()
        if not self.packItem.isValid() and self.pathBar.segments:
            self.openEmptyItem()

    def _remaining(
        self, items: List[QPersistentModelIndex]
    ) -> List[QPersistentModelIndex]:
        """History without removed items and steps that change nothing."""
        kept = []
        for item in items:
            if item.isValid() and item not in kept[-1:]:
                kept.append(item)
        if kept[-1:] == [self.packItem]:
            kept.pop()
        return kept

    def _openRebuilt(self) -> None:
        """The rows are rebuilt (their last signal): show the object's new row, or
        what replaced the object there."""
        (model, places), self._rebuilt = self._rebuilt, None
        [shown], prevItems, nextItems = (
            [_foundAgain(model, *place) for place in items] for items in places)
        self.prevItems = self._remaining(prevItems)
        self.nextItems = self._remaining(nextItems)
        if self.packItem.isValid():
            self._updateNavActs()
            return  # not below the rebuilt rows
        if shown.isValid() and type(shown.data(OBJECT_ROLE)) is type(self.packItemObj):
            self.packItem = shown  # unapplied JSON applies here
            self._openItem(QModelIndex(shown))
        else:
            self.openEmptyItem()

    def canFind(self) -> bool:
        return self.isRepairing() \
            or self.viewTabs.currentWidget() in (self.detailPage, self.jsonPage)

    def find(self) -> None:
        """Ctrl+F: the search bar of the Detail tab or the JSON tab's find bar."""
        if self.isRepairing():
            self.repairView.view.showFind()
        elif self.viewTabs.currentWidget() is self.jsonPage:
            self.jsonView.showFind()
        elif self.viewTabs.currentWidget() is self.detailPage:
            self.searchBar.showFocused()

    # Repairing a file that cannot be opened: its text instead of the views

    def isRepairing(self) -> bool:
        return self.paneStack.currentWidget() is self.repairView

    def repairFile(self, file: Path, readerError: Optional[str] = None) -> bool:
        """Show the file's text for repair; False if it cannot be shown.
        readerError: why it could still not be opened after a repair."""
        if self.isRepairing() and not self.repairView.closeRepair():
            return False
        try:
            self.repairView.openFile(file, readerError)
        except ValueError as e:
            QMessageBox.warning(self, "Cannot repair", plainTip(str(e)))
            return False
        self.paneStack.setCurrentWidget(self.repairView)
        self.repairView.view.editor.setFocus()
        return True

    # JSON tab

    def showJsonAt(self, path: tuple) -> None:
        """The JSON tab with the cursor on a field of the object."""
        if not self.viewTabs.isTabEnabled(self.viewTabs.indexOf(self.jsonPage)):
            return
        self.viewTabs.setCurrentWidget(self.jsonPage)
        self.jsonView.goToPath(path)

    def _resolveUnappliedJson(self, quitting: bool = False) -> bool:
        """Leaving an object with unapplied JSON: apply it or drop it.

        quitting: Cancel is offered, a discard is left for the window to drop.
        False if cancelled.
        """
        if not self.jsonView.isDirty() or self.jsonView.obj is None:
            return True
        if not self.packItem.isValid() or _beingRemoved(QModelIndex(self.packItem)):
            # The object is gone: nothing to apply the JSON to
            self.jsonView.revert()
            return True
        buttons = QMessageBox.StandardButton.Apply | QMessageBox.StandardButton.Discard
        if quitting:
            buttons |= QMessageBox.StandardButton.Cancel
        answer = QMessageBox.question(
            self, "Unapplied JSON changes",
            plainTip(f"Apply the JSON changes to {self.packItem.data(NAME_ROLE)}?"),
            buttons, QMessageBox.StandardButton.Apply)
        if answer == QMessageBox.StandardButton.Cancel:
            return False
        if answer == QMessageBox.StandardButton.Apply and not self.jsonView.apply():
            if quitting:  # the window stays: the text can still be fixed
                QMessageBox.warning(self, "JSON changes not applied",
                                    plainTip(self.jsonView.errorLabel.text()))
                return False
            QMessageBox.warning(self, "JSON changes dropped",
                                plainTip(self.jsonView.errorLabel.text()))
        if not quitting:
            self.jsonView.revert()
        return True

    def closeEvent(self, event: QCloseEvent) -> None:
        """A detached window: its unapplied JSON would go with it."""
        if not self._resolveUnappliedJson(quitting=True):
            event.ignore()
            return
        self.jsonView.revert()  # applied or dropped: nothing left to ask about
        super().closeEvent(event)

    def _applyJson(self, obj: object) -> None:
        index = QModelIndex(self.packItem)
        if objectText(index.data(OBJECT_ROLE)) != self.jsonView.baseText \
                and QMessageBox.question(
                    self, "Object changed meanwhile",
                    plainTip(f"{index.data(NAME_ROLE)} was changed elsewhere after you "
                             f"began to edit its JSON.\nApply the JSON anyway? The "
                             f"other changes would be lost."),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            self.jsonView.showError("Not applied: the object was changed elsewhere")
            return
        model, pack = index.model(), index.data(PACKAGE_ROLE)
        if not model.setData(index, obj, Qt.ItemDataRole.EditRole):
            source = model.sourceModel() if hasattr(model, "sourceModel") else model
            error = getattr(source, "lastErrorMsg", "") \
                or "The object could not be replaced"
            self.jsonView.showError(error.splitlines()[0])
            return
        if pack is not None:
            pack.changed = True
        self.window().setWindowModified(True)
        # Not index: a new name moves the row if sorted, or the filter hides it
        index = QModelIndex(self.packItem)
        if not index.isValid():
            return
        self.jsonView.showObject(index.data(OBJECT_ROLE))
        self._openItem(index)  # rebuild Detail and Specific for the new object

    def _onDataChanged(self, changed: QModelIndex, _: QModelIndex,
                       roles: List[int]) -> None:
        """Edits elsewhere show in the open tab, unless its JSON has own changes."""
        if DATA_CHANGE_FAILED_ROLE in roles:
            return  # nothing changed: reloading would drop the JSON being applied
        if self._rebuilt is not None:
            self._openRebuilt()
        if (
            self.packItem.isValid()
            and self.packItem.data(OBJECT_ROLE) is not self.packItemObj
        ):
            # Replaced (dialog, JSON, paste): show and edit the new object
            self._openItem(QModelIndex(self.packItem))
            return
        self._showNames()  # it or an object above it may be renamed
        self._refreshPage(changed)

    def _onRowsInserted(self, parent: QModelIndex) -> None:
        """An object added below the shown one belongs in its JSON: Apply would
        drop it otherwise."""
        model = self.packItem.model()
        if model is not None and not _refreshing(model):
            self._refreshPage(parent)  # else rebuilt: _onDataChanged follows

    def _refreshPage(self, changed: QModelIndex) -> None:
        """Show an edit made elsewhere, if it is in the shown object."""
        index = changed.siblingAtColumn(0)
        while index.isValid():
            if index == self.packItem:
                self._showCurrentPage()
                return
            index = index.parent()

    def _onReplayed(self, model: QObject) -> None:
        """Undo or redo through another model: show the item as it is now."""
        if model is not self.attrsTreeView.sourceModel() and self.packItem.isValid():
            self._openItem(QModelIndex(self.packItem))

    def _showJson(self) -> None:
        if self.packItem.isValid() and not self.jsonView.isDirty():
            self.jsonView.showObject(self.packItem.data(OBJECT_ROLE))

    # Specific tab

    def specificView(self) -> Optional[ItemView]:
        """The view shown in the Specific tab, if any."""
        widget = self.specificStack.currentWidget()
        return next((v for v in self._views.values() if v.widget is widget), None)

    def _onTabChanged(self) -> None:
        if self._switchingTab:
            return
        self._preferredPage = self.viewTabs.currentWidget()
        self._showCurrentPage()

    def _showCurrentPage(self) -> None:
        page = self.viewTabs.currentWidget()
        if page is self.jsonPage:
            self._showJson()
        elif page is self.specificPage:
            self._showSpecific()

    def _updateViews(self, sameItem: bool) -> None:
        """sameItem: the chosen view stays."""
        obj = self.packItemObj if self.packItem.isValid() else None
        chosen = self.specificChoice.currentText() if sameItem else ""
        self._matches = specificViews(obj) if obj is not None else []
        self.specificChoice.blockSignals(True)
        self.specificChoice.clear()
        self.specificChoice.addItems([view.name for view in self._matches])
        self.specificChoice.setCurrentIndex(
            max(0, self.specificChoice.findText(chosen)))
        self.specificChoice.blockSignals(False)
        self.specificChoice.setVisible(len(self._matches) > 1)

        enabled = {self.detailPage: True,
                   self.jsonPage: isinstance(obj, Referable),
                   self.specificPage: bool(self._matches)}
        # Switch first: Qt moves away from a disabled current tab on its own
        self._switchingTab = True
        preferred = self._preferredPage or self.detailPage
        self.viewTabs.setCurrentWidget(
            preferred if enabled[preferred] else self.detailPage)
        for page, tip in ((self.jsonPage, "Only AAS objects can be shown as JSON"),
                          (self.specificPage, "No specific view for this object")):
            index = self.viewTabs.indexOf(page)
            self.viewTabs.setTabEnabled(index, enabled[page])
            self.viewTabs.setTabToolTip(index, "" if enabled[page] else tip)
        self._switchingTab = False
        self._showCurrentPage()

    def _showSpecific(self) -> None:
        if not self._matches:
            return
        viewCls = self._matches[max(0, self.specificChoice.currentIndex())]
        try:  # a broken (plugin) view must not break opening objects
            if viewCls not in self._views:
                self._views[viewCls] = viewCls(self.specificStack)
                self.specificStack.addWidget(self._views[viewCls].widget)
            view = self._views[viewCls]
            view.showItem(QModelIndex(self.packItem))
            self.specificStack.setCurrentWidget(view.widget)
        except Exception as e:
            logging.exception(f"View {viewCls.name} failed")
            self.specificError.setText(f"The view {viewCls.name} failed: {e}")
            self.specificStack.setCurrentWidget(self.specificError)

    def updateMediaWidget(self):
        if self.packItem.data(IS_MEDIA_ROLE):
            self.mediaWidget.setContent(b"loading...")
            self.mediaViewWidget.show()
            if not self.mediaWidget.width():
                # set equal sizes
                oldSizes = self.splitter.sizes()
                newSizes = [sum(oldSizes)//(len(oldSizes)) for i in oldSizes]
                self.splitter.setSizes(newSizes)

            try:
                mediaContent: "MediaContent" = self.packItem.data(MEDIA_CONTENT_ROLE)
                if self.packItem.data(IS_URL_MEDIA_ROLE):
                    self.loadWebBtn.allowWeb()
                    # fromUserInput: www.… gets its http://
                    self.mediaWidget.load(QUrl.fromUserInput(mediaContent.value))
                else:
                    path = self.packItemObj.value  # of a File: has the extension
                    self.loadWebBtn.showFile(
                        mediaContent.value,
                        mediaContent.content_type,
                        path if isinstance(path, str) else self.packItem.data(NAME_ROLE),
                    )
            except Exception as e:
                logging.exception(e)
                self.loadWebBtn.hide()  # of the file before
                self.mediaWidget.setContent(b"Error occurred while loading media")
            self.mediaWidget.setZoomFactor(1.0)
        elif not self.mediaViewWidget.isHidden():
            self.mediaViewWidget.hide()
            self.mediaWidget.setContent(b"")  # else a sound or video plays on

    def saveMediaAsWithDialog(self, directory="") -> bool:
        mediaContent = self.packItem.data(MEDIA_CONTENT_ROLE)
        file = f"{directory}/{self.packItem.data(NAME_ROLE).strip('/')}"
        saved = False
        while not saved:
            try:
                file, _ = QFileDialog.getSaveFileName(self, "Save media file", file)
            except AttributeError as e:
                QMessageBox.critical(self, "Error", f"{e}")
            else:
                if file:
                    saved = self.saveMedia(mediaContent, file)
                else:
                    # cancel pressed
                    return

    def saveMedia(self, media = None, file: str = None) -> bool:
        try:
            # Takes the bytes before it opens (and empties) the file
            Path(file).write_bytes(media.value)
            return True
        except (OSError, TypeError, ValueError) as e:
            QMessageBox.critical(
                self, "Error", plainTip(f"Media couldn't be saved: {file}: {e}"))
        except AttributeError as e:
            QMessageBox.critical(self, "Error", f"No chosen media to save: {e}")
        return False

    def _initLayout(self):
        # Detail: attribute tree with its toolbar, search bar and media preview
        toolBarWidget = QWidget()
        toolBarLayout = QHBoxLayout(toolBarWidget)
        toolBarLayout.setContentsMargins(0, 0, 0, 0)
        toolBarLayout.addWidget(self.toolBar)
        toolBarLayout.addStretch()
        toolBarWidget.setFixedHeight(TOOLBARS_HEIGHT)

        self.splitter = QSplitter()
        self.splitter.setOrientation(Qt.Orientation.Horizontal)
        self.splitter.setContentsMargins(0, 0, 0, 0)
        self.splitter.addWidget(self.attrsTreeView)
        self.splitter.addWidget(self.mediaViewWidget)

        self.detailPage = QWidget()
        detailLayout = QVBoxLayout(self.detailPage)
        detailLayout.setContentsMargins(0, 2, 0, 0)
        detailLayout.setSpacing(2)
        detailLayout.addWidget(toolBarWidget)
        detailLayout.addWidget(self.searchBar)
        detailLayout.addWidget(self.splitter)

        self.specificPage = QWidget()
        specificLayout = QVBoxLayout(self.specificPage)
        specificLayout.setContentsMargins(0, 2, 0, 0)
        specificLayout.addWidget(self.specificChoice)
        specificLayout.addWidget(self.specificStack)

        self.viewTabs = QTabWidget(self, documentMode=True)
        self.jsonPage = self.jsonView
        self.viewTabs.addTab(self.detailPage, "Detail")
        self.viewTabs.addTab(self.jsonPage, "JSON")
        self.viewTabs.addTab(self.specificPage, "Specific")
        self.viewTabs.currentChanged.connect(lambda _: self._onTabChanged())

        # Bottom row, like the Finder path bar: history, path, type
        pathBarWidget = QWidget()
        pathBarLayout = QHBoxLayout(pathBarWidget)
        pathBarLayout.setContentsMargins(0, 0, 0, 0)
        pathBarLayout.addWidget(self.navBar)
        pathBarLayout.addWidget(self.pathBar)
        pathBarLayout.addWidget(self.objTypeLine)
        pathBarWidget.setFixedHeight(TOOLBARS_HEIGHT)

        self.normalPage = QWidget()
        layout = QVBoxLayout(self.normalPage)
        layout.setObjectName("tabLayout")
        layout.addWidget(self.viewTabs)
        layout.addWidget(pathBarWidget)
        layout.setSpacing(2)
        layout.setContentsMargins(0, 2, 0, 2)

        # The repair editor replaces the views while a file is repaired
        self.paneStack = QStackedWidget(self)
        self.paneStack.addWidget(self.normalPage)
        self.paneStack.addWidget(self.repairView)
        paneLayout = QVBoxLayout(self)
        paneLayout.setContentsMargins(0, 0, 0, 0)
        paneLayout.addWidget(self.paneStack)


def _foundAgain(model: QAbstractItemModel, item: QPersistentModelIndex,
                rows: Tuple[int, ...], name: str) -> QPersistentModelIndex:
    """The item in its rebuilt row; invalid if another object is there now."""
    if item.isValid():
        return item  # not below the rebuilt rows
    index = QModelIndex()
    for row in rows:
        index = model.index(row, 0, index)
        if not index.isValid():
            break  # else the next row would count from the top
    return QPersistentModelIndex(
        index if index.data(NAME_ROLE) == name else QModelIndex())


def _beingRemoved(index: QModelIndex) -> bool:
    """Deleting the object moves the tree's current row while its row still exists."""
    model = index.model()
    if isinstance(model, QAbstractProxyModel):
        index, model = model.mapToSource(index), model.sourceModel()
    return model.beingRemoved(index)


def _refreshing(model: QAbstractItemModel) -> bool:
    """The source model rebuilds rows that keep their objects (see update)."""
    if isinstance(model, QAbstractProxyModel):
        model = model.sourceModel()
    return getattr(model, "refreshing", False)
