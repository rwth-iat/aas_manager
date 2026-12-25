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
import uuid
import webbrowser
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QLockFile, QModelIndex, QTimer, QUrl
from PyQt6.QtGui import *
from PyQt6.QtWidgets import *
from basyx.aas.model import Submodel

import aas_editor.widgets as widgets
import aas_editor.widgets.messsageBoxes
import aas_editor.widgets.groupBoxes
from aas_editor.settings.app_settings import *
from aas_editor.utils.recovery import find_recovery_files, delete_recovery_file, \
    cleanup_recovery_dir, liveWriters, writerLock
from aas_editor.package import Package
from aas_editor.utils.file_check import FileCheck
from aas_editor.utils.exceptionhook import set_crash_callback
from aas_editor.settings.icons import EXIT_ICON, SETTINGS_ICON, NEW_PACK_ICON
from aas_editor.settings import APPLICATION_NAME, REPORT_ERROR_LINK
from aas_editor.widgets.settingWidgets import SettingsDialog
from aas_editor import design
from aas_editor.models import DetailedInfoTable, PacksTable
from aas_editor.settings.colors import useTheme
from aas_editor.utils.util import plainTip, toggleStylesheet
from aas_editor.update_check import Release, UpdateChecker, isNewer
from aas_editor.settings.shortcuts import SC_CHECK_FILES, SC_SEARCH, \
    SC_SEARCH_ALL_FIELDS
from aas_editor.views.card import Card
from aas_editor.widgets.search import searchBarAround
from aas_editor.widgets.tab import ItemPane
from aas_editor.widgets.notice_bar import NoticeBar
from aas_editor.treeviews.base import HeaderView


class EditorApp(QMainWindow, design.Ui_MainWindow):
    def __init__(self, fileToOpen=None, parent=None):
        super().__init__(parent=parent)
        self.setupUi(self)
        self.loadThemes()

        widgets.groupBoxes.ModelReferenceGroupBox.CHOOSE_FRM_VIEW = self.mainTreeView

        self._notices: dict = {}  # file -> NoticeBar
        self._repairedFiles: set = set()  # saved by the repair editor, being opened
        self._fileChecks: dict = {}  # file -> FileCheck of a file that failed to open
        # Ctrl+F: Search tab, or the item pane's search bar if worked in last
        self._lastSearchTarget = self.deepSearchPanel
        QApplication.instance().focusChanged.connect(self._rememberSearchTarget)

        self.initActions()
        self.initMenu()
        self.initToolbars()
        self.buildHandlers()
        self.restoreSettingsFromLastSession()
        set_crash_callback(self._save_recovery_files)

        # sys.excepthook misses native crashes (segfaults, OOM kills), which run no
        # Python and never reach _save_recovery_files. Persist periodically instead.
        self._recoveryTimer = QTimer(self)
        self._recoveryTimer.setInterval(RECOVERY_INTERVAL_MS)
        self._recoveryTimer.timeout.connect(self._save_recovery_files)
        self._recoveryTimer.start()
        # Shown once on failure and cleared once writing recovers.
        self._recoveryWriteFailed = False
        # Synced to settings only when it changes (open/close), not on every tick.
        self._lastPersistedOpenFiles = None
        # Permanent widget, not showMessage(): transient status tips (menu hover)
        # do not overwrite it, so the warning stays until writing recovers.
        self._recoveryStatusLabel = QLabel()
        self._recoveryStatusLabel.setProperty("textRole", "error")
        self._recoveryStatusLabel.hide()
        self.statusBar().addPermanentWidget(self._recoveryStatusLabel)
        self._updateLabel = QLabel(openExternalLinks=True)
        self._updateLabel.hide()
        self.statusBar().addPermanentWidget(self._updateLabel)
        # One instance owns the recovery dir: a second one must not sweep it
        RECOVERY_DIR.mkdir(parents=True, exist_ok=True)
        # Each instance marks its recovery files: while it runs they are not left over
        self._writer = uuid.uuid4().hex
        self._writerLock = writerLock(RECOVERY_DIR, self._writer)
        self._writerLock.tryLock(0)
        self._recoveryLock = QLockFile((RECOVERY_DIR / "instance.lock").as_posix())
        self._recoveryLock.setStaleLockTime(0)  # stale only if its process is gone
        # Only the owner keeps the session's file list: restores are matched to it
        self._ownsRecovery = self._recoveryLock.tryLock(0)
        if self._ownsRecovery:
            # With a file to open, other session files open only to restore them
            self.openLastSessionFiles(onlyRecovered=bool(fileToOpen))
        if fileToOpen:
            self.openAASFile(fileToOpen)

    def _searchResultIndex(self, objects: tuple) -> QModelIndex:
        index = self.mainTreeView.indexOfObjects(objects)
        if not index.isValid():
            self.statusBar().showMessage(
                "Object not in Files: deleted or hidden by the search filter", 5000)
        return index

    def previewSearchResult(self, objects: tuple, field: tuple) -> None:
        """Click on a result: show the object in the tab, stay in Search."""
        index = self._searchResultIndex(objects)
        if index.isValid():
            self.itemPane.openItem(index)

    def goToSearchResult(self, objects: tuple, field: tuple) -> None:
        """Double click or Enter on a result: select the object in Files."""
        index = self._searchResultIndex(objects)
        if not index.isValid():
            return
        self.leftTabWidget.setCurrentWidget(self.filesPage)
        self.mainTreeView.setCurrentIndex(index)
        self.mainTreeView.scrollTo(index)
        self.mainTreeView.setFocus()
        self.itemPane.openItem(index)

    def showUnreadableFile(self, check: FileCheck, readerError: str) -> None:
        """A file the reader refused: its schema problems in the Problems tab."""
        self._fileChecks[_key(check.file)] = check
        self.problemsPanel.showFileCheck(check, readerError)

    def showDroppedObjects(self, pack: Package) -> None:
        """Tolerant reading left objects out: list them, they are lost on save."""
        self.problemsPanel.showDropped(pack)
        count = len(pack.dropped)
        self._showNotice(str(pack.file), f"{pack.file.name} was opened tolerantly: "
                         f"{count} object{'' if count == 1 else 's'} could not be read "
                         f"and would be lost when saving over the file.",
                         ["Show problems"])

    def _droppedObjectsSaved(self, file: str) -> None:
        """Saved over the file, or as another one: nothing of the file is at risk."""
        self.problemsPanel.removeFileCheck(Path(file))
        self._dismissNotice(file)

    def _onFilesClosing(self, parent: QModelIndex, first: int, last: int) -> None:
        """A closed file's notice is about nothing open any more."""
        if parent.isValid():
            return
        for row in range(first, last + 1):
            pack = self.packTreeModel.index(row, 0).data(PACKAGE_ROLE)
            if pack is not None:
                self._dismissNotice(str(pack.file))

    def showOpenFailed(self, file: str, tolerant: bool, readerError: str) -> None:
        """A notice instead of a blocking question: the problems can be read first."""
        if _key(file) in self._repairedFiles:
            # Saved by the repair editor and still refused: back to the editor
            self._repairedFiles.discard(_key(file))
            self.itemPane.repairFile(Path(file), readerError)
            return
        name = Path(file).name
        if tolerant:
            self._showNotice(file, f"{name} could not be opened, not even tolerantly: "
                             f"{readerError}",
                             ["Repair in AAS Manager", "Show problems"])
            return
        check = self._fileChecks.get(_key(file))
        count = len(check.problems) if check is not None else 0
        reason = f"{count} problem{'' if count == 1 else 's'} against the AAS 3.1 " \
                 f"schema" if count else readerError
        self._showNotice(file, f"{name} could not be opened: {reason}.",
                         ["Repair in AAS Manager", "Open tolerant", "Show problems"])

    def _showNotice(self, file: str, text: str, actions: list) -> None:
        self._dismissNotice(file)
        file = _key(file)  # one notice per file, however its path was written
        notice = NoticeBar(text, actions, self.mainLayoutWidget)
        notice.actionClicked.connect(lambda action: self._onNoticeAction(file, action))
        notice.closed.connect(lambda: self._notices.pop(file, None))
        self._notices[file] = notice
        self.mainVerticalLayout.insertWidget(0, notice)

    def _dismissNotice(self, file: str) -> None:
        notice = self._notices.pop(_key(file), None)
        if notice is not None:
            notice.hide()
            notice.deleteLater()

    def _onNoticeAction(self, file: str, action: str) -> None:
        if action == "Show problems":
            self.leftTabWidget.setCurrentWidget(self.problemsPanel)
        elif action == "Repair in AAS Manager":
            self.repairFile(file)
        elif action == "Open tolerant":
            self._dismissNotice(file)
            self.mainTreeView.openTolerantly(file)

    def repairFile(self, file: str) -> None:
        self.itemPane.repairFile(Path(file))

    def openRepaired(self, file: str) -> None:
        """Saved by the repair editor: the old notice and problems are stale."""
        key = _key(file)
        self._repairedFiles.add(key)
        self._dismissNotice(file)
        self._fileChecks.pop(key, None)
        self.problemsPanel.removeFileCheck(Path(file))
        # Opened: a later failure of the file is a new one, with its notice
        self.mainTreeView.openPack(
            file, onOpened=lambda _: self._repairedFiles.discard(key))

    def _onUserOpen(self) -> None:
        """The user opens files: failures of files that are not open are old."""
        openFiles = self.packTreeModel.openedFiles()
        keep = {_key(f) for f in openFiles}
        for file in [f for f in self._notices if f not in keep]:
            self._dismissNotice(file)
        self._fileChecks = {f: c for f, c in self._fileChecks.items() if f in keep}
        self.problemsPanel.removeUnopened(openFiles)

    def _showProblemCount(self, count: int) -> None:
        index = self.leftTabWidget.indexOf(self.problemsPanel)
        self.leftTabWidget.setTabText(index, f"Problems ({count})" if count
                                      else "Problems")

    def showProblems(self) -> None:
        self.leftTabWidget.setCurrentWidget(self.problemsPanel)
        self.problemsPanel.check()

    def goToProblem(self, objects: tuple, field: tuple) -> None:
        """Double click on a problem: the object in the tree, its JSON at the
        field. The problem list stays, to work through it."""
        index = self._searchResultIndex(objects)
        if not index.isValid():
            return
        self.mainTreeView.setCurrentIndex(index)
        self.mainTreeView.scrollTo(index)
        self.itemPane.openItem(index)
        self.itemPane.showJsonAt(field)

    def showDeepSearch(self) -> None:
        self.leftTabWidget.setCurrentWidget(self.deepSearchPanel)
        self.deepSearchPanel.focusSearch()

    def _rememberSearchTarget(self, old: QWidget, now: QWidget) -> None:
        target = searchBarAround(now, self.mainLayoutWidget, self.deepSearchPanel)
        if target is not None and target.window() is self:
            self._lastSearchTarget = target

    def find(self) -> None:
        """Ctrl+F: search in the item pane being worked in, else in all fields."""
        target = self._lastSearchTarget
        pane = self.itemPane
        if target is pane.searchBar and pane.canFind():
            pane.find()
            return
        if target is self.deepSearchPanel or target is pane.searchBar:
            self.showDeepSearch()
        else:
            target.showFocused()

    def openPluginsFolder(self) -> None:
        PLUGINS_DIR.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(PLUGINS_DIR)))

    def checkForUpdates(self, manual: bool = False) -> None:
        self._updateChecker = UpdateChecker(parent=self)
        self._updateChecker.finished.connect(
            lambda release: self.showUpdateResult(release, manual))
        self._updateChecker.start()

    def showUpdateResult(self, release: Optional[Release], manual: bool) -> None:
        """Newer release: link in the status bar. Manual check: always answer."""
        if release and isNewer(release.version, VERSION):
            text = (f"{APPLICATION_NAME} {release.version} is available: "
                    f"<a href='{release.url}'>Download</a>")
            self._updateLabel.setText(text)
            self._updateLabel.show()
        elif release:
            text = f"You use the latest version ({VERSION})."
        else:
            text = "Could not reach GitHub to check for updates."
        if manual:
            QMessageBox.information(self, "Check for Updates", text)

    def loadThemes(self):
        self.themes = {}
        for file in THEMES_FOLDER.iterdir():
            if file.suffix == ".qss":
                self.themes[file.stem] = str(file)
        self.currTheme = DEFAULT_THEME

    # noinspection PyArgumentList
    def initActions(self):
        self.exitAct = QAction(EXIT_ICON, "E&xit", self,
                               statusTip="Exit the application",
                               triggered=lambda: self.close())

        self.aboutDialogAct = QAction("About", self,
                                      statusTip=f"Show information about {APPLICATION_NAME}",
                                      triggered=lambda: widgets.messsageBoxes.AboutMessageBox(self).exec())

        self.handoverDocumentationToolDialogAct = QAction("Handover Documentation tool", self,
                                          statusTip="Open Handover Documentation tool",
                                          triggered=self.openHandoverDocumentationTool)

        self.settingsDialogAct = QAction(SETTINGS_ICON, "Settings", self,
                                         statusTip=f"Edit application settings",
                                         triggered=lambda: SettingsDialog(self).exec())

        self.reportBugAct = QAction("Report Bug", self,
                                    statusTip="Report an error found",
                                    triggered=lambda: webbrowser.open(REPORT_ERROR_LINK))

        self.findAct = QAction("Find", self, shortcut=SC_SEARCH,
                               statusTip="Search in all fields, or in the item tab "
                                         "being worked in",
                               triggered=self.find)
        self.checkFilesAct = QAction(
            "Check Files", self, shortcut=SC_CHECK_FILES,
            statusTip="Check all open files against the AAS 3.1 schema",
            triggered=self.showProblems)
        self.searchAllFieldsAct = QAction(
            "Search in All Fields", self, shortcut=SC_SEARCH_ALL_FIELDS,
            statusTip="Search in all fields of all objects of opened files",
            triggered=self.showDeepSearch)

        self.openPluginsFolderAct = QAction(
            "Open Plugins Folder", self,
            statusTip="Folder for plugins (.py files with own views), loaded at start",
            triggered=self.openPluginsFolder)

        self.checkForUpdatesAct = QAction("Check for Updates", self,
                                          statusTip="Check GitHub for a newer release",
                                          triggered=lambda: self.checkForUpdates(manual=True))

        # Theme actions: checkable, so the menu shows the current one
        self.themeActs = []
        themeGroup = QActionGroup(self)
        for theme in self.themes:
            self.themeActs.append(QAction(theme, themeGroup, checkable=True,
                                          statusTip=f"Choose {theme} theme",
                                          triggered=lambda: self.toggleThemeSlot()))

        self.setHOrientationAct = QAction("Horizontal", self,
                                          statusTip=f"Set horizontal orientation",
                                          triggered=lambda: self.setOrientation(QtCore.Qt.Orientation.Horizontal))
        self.setVOrientationAct = QAction("Vertical", self,
                                          statusTip=f"Set vertical orientation",
                                          triggered=lambda: self.setOrientation(QtCore.Qt.Orientation.Vertical))
        orientationGroup = QActionGroup(self)
        for act in (self.setHOrientationAct, self.setVOrientationAct):
            act.setCheckable(True)
            orientationGroup.addAction(act)

    def setOrientation(self, o: QtCore.Qt.Orientation) -> None:
        super().setOrientation(o)
        self.setHOrientationAct.setChecked(o == QtCore.Qt.Orientation.Horizontal)
        self.setVOrientationAct.setChecked(o == QtCore.Qt.Orientation.Vertical)

    def initMenu(self):
        self.menubar = QMenuBar(self)
        self.menubar.setObjectName("menubar")
        self.setMenuBar(self.menubar)

        self.menuFile = QMenu("&File", self.menubar)
        self.menuNewAasFile = QMenu("New AAS file...", self.menuFile)
        self.menuNewAasFile.setIcon(NEW_PACK_ICON)
        for newPackAct in self.mainTreeView.newPackActs:
            self.menuNewAasFile.addAction(newPackAct)
        self.menuFile.addMenu(self.menuNewAasFile)
        self.menuFile.addAction(self.mainTreeView.openPackAct)
        # self.menuFile.addAction(self.mainTreeView.openPackFromServerAct)

        self.menuFile.addSeparator()
        self.menuOpenRecent = QMenu("Open Recent", self.menuFile)
        for recentFileAct in self.mainTreeView.recentFileActs:
            self.menuOpenRecent.addAction(recentFileAct)
        self.menuFile.addAction(self.menuOpenRecent.menuAction())
        self.mainTreeView.recentFilesSeparator = self.menuFile.addSeparator()
        self.mainTreeView.updateRecentFileActs()

        self.menuFile.addAction(self.mainTreeView.saveAct)
        self.menuFile.addAction(self.mainTreeView.saveAsAct)
        self.menuFile.addAction(self.mainTreeView.saveAllAct)
        self.menuFile.addSeparator()
        self.menuFile.addAction(self.settingsDialogAct)
        self.menuFile.addSeparator()
        self.menuFile.addAction(self.mainTreeView.revertAct)
        self.menuFile.addAction(self.mainTreeView.closeAct)
        self.menuFile.addAction(self.mainTreeView.closeAllAct)
        self.menuFile.addAction(self.exitAct)

        self.menuView = QMenu("&View", self.menubar)
        self.menuChooseTheme = QMenu("Choose Theme", self.menuView)
        for themeAct in self.themeActs:
            self.menuChooseTheme.addAction(themeAct)
        self.menuView.addAction(self.menuChooseTheme.menuAction())
        self.menuAppearance = QMenu("Appearance", self.menuView)
        self.menuAppearance.addAction(self.toolBar.toggleViewAction())
        self.menuView.addAction(self.menuAppearance.menuAction())
        self.menuAppearance = QMenu("Orientation", self.menuView)
        self.menuAppearance.addAction(self.setHOrientationAct)
        self.menuAppearance.addAction(self.setVOrientationAct)
        self.menuView.addAction(self.menuAppearance.menuAction())
        # Sub-menus, not sections: styled and macOS menus do not show section titles
        for title, view in (("Zoom Files", self.mainTreeView),
                            ("Zoom Details", self.itemPane.attrsTreeView)):
            zoomMenu = self.menuView.addMenu(title)
            zoomMenu.addAction(view.zoomInAct)
            zoomMenu.addAction(view.zoomOutAct)

        self.menuNavigate = QMenu("&Navigate", self.menubar)
        self.menuNavigate.addAction(self.findAct)
        self.menuNavigate.addAction(self.searchAllFieldsAct)
        self.menuNavigate.addAction(self.checkFilesAct)
        self.menuNavigate.addAction(self.mainTreeView.autoScrollToSrcAct)
        self.menuNavigate.addAction(self.mainTreeView.autoScrollFromSrcAct)

        self.menuTools = QMenu("&Tools", self.menubar)
        self.menuTools.addAction(self.handoverDocumentationToolDialogAct)

        self.menuHelp = QMenu("&Help", self.menubar)
        self.menuHelp.addAction(self.aboutDialogAct)
        self.menuHelp.addAction(self.reportBugAct)
        self.menuHelp.addAction(self.checkForUpdatesAct)
        self.menuHelp.addAction(self.openPluginsFolderAct)

        self.menubar.addAction(self.menuFile.menuAction())
        self.menubar.addAction(self.menuView.menuAction())
        self.menubar.addMenu(self.mainTreeView.header().menu)
        self.menubar.addAction(self.menuNavigate.menuAction())
        self.menubar.addAction(self.menuTools.menuAction())
        self.menubar.addAction(self.menuHelp.menuAction())

    def initToolbars(self):
        settingsBtn = QToolButton(icon=SETTINGS_ICON, toolTip="View settings")
        settingsBtn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menuSettings = QMenu("Settings")
        menuSettings.addAction(self.mainTreeView.zoomInAct)
        menuSettings.addAction(self.mainTreeView.zoomOutAct)
        menuSettings.addAction(self.mainTreeView.autoScrollToSrcAct)
        menuSettings.addAction(self.mainTreeView.autoScrollFromSrcAct)
        settingsBtn.setMenu(menuSettings)

        view = self.mainTreeView
        self.toolBar.addWidget(settingsBtn)
        self.toolBar.addSeparator()
        # Fixed labels: action texts change with the selection ("Save <file>")
        self.toolBar.addButton(view.saveAllAct, "Save All")
        self.toolBar.addButton(view.saveAct, "Save")
        self.toolBar.addButton(view.openPackAct, "Open")
        self.toolBar.addButton(view.newPackAct, "New File")
        self.toolBar.addSeparator()
        self.toolBar.addButton(view.collapseAllAct, "Collapse All")
        self.toolBar.addButton(view.expandAllAct, "Expand All")
        self.toolBar.addSeparator()
        self.toolBar.addButton(view.undoAct, "Undo")
        self.toolBar.addButton(view.redoAct, "Redo")
        self.toolBar.addButton(view.editCreateInDialogAct, "Edit in Dialog")
        self.toolBar.addButton(view.addAct, "Add")
        self.menuView.addMenu(self.toolBar.buttonsMenu(
            "Toolbar Buttons", AppSettings.TOOLBAR_HIDDEN_BUTTONS))

    def buildHandlers(self):
        self.itemPane.currItemChanged.connect(self.onCurrTabItemChanged)
        self.mainTreeView.selectionModel().currentChanged.connect(self.onSelectedPackItemChanged)
        self.mainTreeView.doubleClicked.connect(self.onDoubleClicked)

        self.mainTreeView.openInCurrTabClicked.connect(self.itemPane.openItem)
        self.mainTreeView.openInNewWindowClicked.connect(ItemPane.openItemInNewWindow)

        for signal in (self.packTreeModel.dataChanged, self.packTreeModel.rowsInserted,
                       self.packTreeModel.rowsRemoved):
            signal.connect(self.deepSearchPanel.markOutdated)
            signal.connect(self.problemsPanel.markOutdated)
        self.problemsPanel.resultSelected.connect(self.previewSearchResult)
        self.mainTreeView.fileChecked.connect(self.showUnreadableFile)
        self.mainTreeView.packOpenedTolerantly.connect(self.showDroppedObjects)
        self.mainTreeView.openFailed.connect(self.showOpenFailed)
        self.mainTreeView.droppedObjectsSaved.connect(self._droppedObjectsSaved)
        self.packTreeModel.rowsAboutToBeRemoved.connect(self._onFilesClosing)
        self.problemsPanel.resultActivated.connect(self.goToProblem)
        self.problemsPanel.repairRequested.connect(self.repairFile)
        self.problemsPanel.countChanged.connect(self._showProblemCount)
        self.mainTreeView.userOpenStarted.connect(self._onUserOpen)
        self.itemPane.repairView.saved.connect(self.openRepaired)
        self.deepSearchPanel.resultSelected.connect(self.previewSearchResult)
        self.deepSearchPanel.resultActivated.connect(self.goToSearchResult)

    def onCurrTabItemChanged(self, item: QModelIndex):
        if self.mainTreeView.autoScrollFromSrcAct.isChecked():
            if not item.siblingAtColumn(0) == self.mainTreeView.currentIndex().siblingAtColumn(0):
                self.mainTreeView.setCurrentIndex(item)

    def onSelectedPackItemChanged(self, item: QModelIndex):
        if getattr(self.packTreeModel, "refreshing", False):
            return  # rows are rebuilt: the item pane finds its object again
        pack = item.data(PACKAGE_ROLE)
        self.setWindowTitle(
            f"{pack.name} – {WINDOW_TITLE}[*]" if pack else f"{WINDOW_TITLE}[*]"
        )
        if self.mainTreeView.autoScrollToSrcAct.isChecked():
            self.itemPane.openItem(item)

    def onDoubleClicked(self, item: QModelIndex):
        if not self.mainTreeView.autoScrollToSrcAct.isChecked():
            self.itemPane.openItem(item)

    def toggleThemeSlot(self):
        action = self.sender()
        if action:
            self.toggleTheme(action.text())

    def toggleTheme(self, theme: str) -> None:
        if theme in self.themes:
            useTheme(theme)  # first: polishing widgets reads the link colour
            toggleStylesheet(self.themes[theme])
            self.currTheme = theme
            for act in self.themeActs:
                act.setChecked(act.text() == theme)
            # Links on screen keep the colour they were set with
            for widget in QApplication.allWidgets():
                if isinstance(widget, Card):
                    widget.recolourLinks()
                elif isinstance(widget, QLabel) and "<a " in widget.text():
                    text = widget.text()
                    widget.clear()
                    widget.setText(text)

    def closeEvent(self, a0: QCloseEvent) -> None:
        pane = self.itemPane
        if pane.isRepairing() and not pane.repairView.closeRepair():
            return a0.ignore()
        # Applying JSON changes a file: ask before the save question
        for itemPane in [pane, *ItemPane.openedWindows]:
            if not itemPane._resolveUnappliedJson(quitting=True):
                return a0.ignore()
        # Edits made in a detached tab window set the flag on that window, not on this one,
        # so rebuild it from the packages before deciding whether to ask for saving
        self.mainTreeView.updateWindowModified()
        if self.packTreeModel.openedFiles() and self.isWindowModified():
            reply = QMessageBox.question(
                self,
                "Window Close",
                "Do you want to save files before closing the window?",
                QMessageBox.StandardButton.Save
                | QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Save,
            )
            if reply == QMessageBox.StandardButton.Save:
                if not self.mainTreeView.saveAll():
                    return a0.ignore()
            elif reply == QMessageBox.StandardButton.Discard:
                # Discarding: stop recovery writes and drop the recovery files so the
                # next launch does not offer to restore discarded changes.
                self._recoveryTimer.stop()
                for pkg in self.packTreeModel.openedPacks():
                    if pkg.changed:
                        pkg.delete_recovery()
            else:
                return a0.ignore()
        a0.accept()
        for detached in ItemPane.openedWindows[:]:
            detached.jsonView.revert()  # answered above: closing must not ask again
            detached.close()
        self._recoveryLock.unlock()
        self._writerLock.unlock()
        self.writeSettings()

    def restoreSettingsFromLastSession(self):
        self.applyLastSessionTheme()
        self.applyLastSessionMainWindowSize()
        self.applyLastSessionOrientation()
        self.applyLastSessionLayouts()
        self.applyLastSessionTreeFontSizes()
        self.applyLastSessionTreeStates()

    def openLastSessionFiles(self, onlyRecovered: bool = False) -> None:
        running = liveWriters(RECOVERY_DIR)  # other instances: not crashed
        recovery_map = find_recovery_files(RECOVERY_DIR, skipWriters=running)
        openedAasFiles = AppSettings.AAS_FILES_TO_OPEN_ON_START.value()
        # Recovery files restored this launch: kept through the sweep below until their
        # first save, so a native crash before that save still has the restored data.
        keptRecoveries = []
        # resolve() to match find_recovery_files()'s resolved keys, so a
        # symlinked or '..'-containing path still lines up with its recovery.
        listed = {Path(file).resolve() for file in openedAasFiles}
        # Recoveries of files not in the list, e.g. of a second instance that crashed:
        # offered too, else the sweep below would delete them unasked
        unlisted = [file for file in recovery_map if file not in listed]
        for file in [*openedAasFiles, *unlisted]:
            file_path = Path(file).resolve()
            inSession = file_path in listed
            if file_path in recovery_map:
                reply = QMessageBox.question(
                    self, "Restore unsaved changes",
                    plainTip(f"A recovery file was found for:\n{file_path.name}\n\n"
                             "The app may have crashed with unsaved changes.\n"
                             "Do you want to restore the last auto-saved version?"),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.Yes,
                )
                if reply == QMessageBox.StandardButton.Yes:
                    rec = recovery_map[file_path]
                    # Kept whether or not the restore succeeds: a failed restore still
                    # keeps the recovery data as it may be salvageable by hand.
                    keptRecoveries.append(rec)
                    try:
                        pack = Package.restore_from_recovery(rec, file_path)
                    except Exception:
                        logging.exception("Failed to restore recovery file %s", rec)
                        QMessageBox.warning(
                            self, "Restore failed",
                            plainTip(f"The recovery file for {file_path.name} could not "
                                     f"be opened.\n\nIt was kept at:\n{rec}\n\n"
                                     "Opening the last saved version instead."))
                        self.openAASFile(file)
                    else:
                        self.mainTreeView.add_pack_to_tree(pack)
                        # Restored content is unsaved until the user writes it back
                        pack.changed = True
                        self.setWindowModified(True)
                else:
                    delete_recovery_file(recovery_map[file_path])
                    if inSession and not onlyRecovered:
                        self.openAASFile(file)
            elif not onlyRecovered:
                self.openAASFile(file)

        # Drop everything left in the recovery dir except the entries just restored:
        # declined files, orphans (recovery for files no longer opened on start),
        # stale .meta.json and leftover .tmp writes. Keeps the dir from growing forever.
        cleanup_recovery_dir(RECOVERY_DIR, keptRecoveries, skipWriters=running)

    def _save_recovery_files(self) -> bool:
        """False if unsaved changes could not be backed up."""
        # Persist open-file list before crash exits — closeEvent won't run. Restore
        # matches recovery files against this list, so it must stay current for a native
        # crash to offer them. Sync only when it changed to keep it off the disk on
        # every tick.
        openFiles = self.filesToOpenOnStart()
        if self._ownsRecovery and openFiles != self._lastPersistedOpenFiles:
            AppSettings.AAS_FILES_TO_OPEN_ON_START.setValue(openFiles)
            SETTINGS.sync()
            self._lastPersistedOpenFiles = openFiles
        writeFailed = False
        for pkg in self.packTreeModel.openedPacks():
            # Per-package flag: the window modified flag is shared and gets reset
            # whenever any package is saved or closed
            if pkg.changed:
                try:
                    pkg.write_recovery(RECOVERY_DIR, writer=self._writer)
                except Exception:
                    # Never let a failed recovery write abort the crash handler or the
                    # timer, but log it: a silent failure means the user believes they
                    # are protected while no recovery is being written (disk full, etc.).
                    writeFailed = True
                    logging.exception("Failed to write recovery file for %s", pkg.file)
        self._reportRecoveryWriteStatus(writeFailed)
        return not writeFailed

    def _reportRecoveryWriteStatus(self, writeFailed: bool):
        """Show a non-blocking status-bar warning while recovery writes are failing.

        Informant only: no dialog, no interruption. Shown once on the transition to
        failure and cleared once writes recover, so a persistently failing write does
        not spam a message on every tick.
        """
        if writeFailed and not self._recoveryWriteFailed:
            self._recoveryStatusLabel.setText(
                "⚠ Auto-recovery could not be saved — unsaved changes are not backed up. "
                "See log for details.")
            self._recoveryStatusLabel.show()
        elif not writeFailed and self._recoveryWriteFailed:
            self._recoveryStatusLabel.hide()
        self._recoveryWriteFailed = writeFailed

    def openAASFile(self, filePath: str) -> None:
        """Open the file in the background."""
        self.mainTreeView.openPack(filePath)

    def filesToOpenOnStart(self) -> list[str]:
        # Files still being read on quit belong to the session too. Text, not Path:
        # Qt would store a pickle, which another Python version may not read.
        files = self.packTreeModel.openedFiles() | self.mainTreeView.loadingFiles()
        return sorted(file.as_posix() for file in files)

    def applyLastSessionTreeStates(self):
        packTreeViewHeader: HeaderView = self.mainTreeView.header()
        packTreeViewHeaderState = AppSettings.PACKTREEVIEW_HEADER_STATE.value()
        if packTreeViewHeaderState:
            packTreeViewHeader.restoreState(packTreeViewHeaderState)
        else:
            packTreeViewHeader.showSectionWithNames(DEFAULT_COLUMNS_IN_PACKS_TABLE_TO_SHOW, only=True)
            # Room for names of nested items, else indentation hides them
            self.mainTreeView.setColumnWidth(0, 2 * ATTR_COLUMN_WIDTH)
        tabTreeViewHeaderState = AppSettings.TABTREEVIEW_HEADER_STATE.value()
        if tabTreeViewHeaderState:
            self.itemPane.attrsTreeView.header().restoreState(tabTreeViewHeaderState)

    def applyLastSessionTreeFontSizes(self):
        fontSizeFilesView = AppSettings.FONTSIZE_FILES_VIEW.value()
        fontSizeDetailedView = AppSettings.FONTSIZE_DETAILED_VIEW.value()
        PacksTable.currFont.setPointSize(fontSizeFilesView)
        DetailedInfoTable.currFont.setPointSize(fontSizeDetailedView)

    def applyLastSessionLayouts(self):
        splitterLeftSize = AppSettings.LEFT_ZONE_SIZE.value()
        splitterRightSize = AppSettings.RIGHT_ZONE_SIZE.value()
        self.mainLayoutWidget.resize(splitterLeftSize)
        self.subLayoutWidget.resize(splitterRightSize)

    def applyLastSessionOrientation(self):
        orientation = AppSettings.ORIENTATION.value()
        self.setOrientation(QtCore.Qt.Orientation(orientation))  # stored as int

    def applyLastSessionMainWindowSize(self):
        size = AppSettings.SIZE.value()
        self.resize(size)

    def applyLastSessionTheme(self):
        theme = AppSettings.THEME.value()
        # A theme of an older version may be gone
        self.toggleTheme(theme if theme in self.themes else DEFAULT_THEME)

    def writeSettings(self):
        AppSettings.THEME.setValue(self.currTheme)
        AppSettings.SIZE.setValue(self.size())
        AppSettings.LEFT_ZONE_SIZE.setValue(self.mainLayoutWidget.size())
        AppSettings.RIGHT_ZONE_SIZE.setValue(self.subLayoutWidget.size())
        if self._ownsRecovery:
            AppSettings.AAS_FILES_TO_OPEN_ON_START.setValue(self.filesToOpenOnStart())
        AppSettings.FONTSIZE_FILES_VIEW.setValue(PacksTable.currFont.pointSize())
        AppSettings.FONTSIZE_DETAILED_VIEW.setValue(DetailedInfoTable.currFont.pointSize())
        AppSettings.PACKTREEVIEW_HEADER_STATE.setValue(self.mainTreeView.header().saveState())
        AppSettings.TABTREEVIEW_HEADER_STATE.setValue(
            self.itemPane.attrsTreeView.header().saveState())

    def openHandoverDocumentationTool(self):
        from aas_editor.tools.handover_doc_llm.handover_documentation_tool import HandoverDocumentationToolDialog
        dialog = HandoverDocumentationToolDialog(self)

        def addToFile(submodel: Submodel) -> None:
            # Cancelled or refused: the tool stays open with the extracted documents
            if self.mainTreeView.add_handover_to_file(submodel, dialog.pdfFiles()):
                dialog.accept()

        dialog.handoverExtracted.connect(addToFile)
        dialog.exec()
        # Each dialog holds a web view; a running extraction needs its dialog
        thread = dialog.processingThread
        if thread:
            thread.finished.connect(dialog.deleteLater)
        else:
            dialog.deleteLater()


def _key(file: str | Path) -> str:
    return str(Path(file).absolute())
