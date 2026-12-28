#  Copyright (C) 2025  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/

import json
import logging
import traceback
import typing
import uuid
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional

from PyQt6 import QtCore
from PyQt6.QtCore import (
    Qt,
    QMimeData,
    QModelIndex,
    QPoint,
    QStandardPaths,
    QThreadPool,
    pyqtSignal,
)
from PyQt6.QtGui import QDropEvent, QDragEnterEvent, QKeyEvent, QClipboard, QAction
from PyQt6.QtWidgets import QMessageBox, QFileDialog, QMenu, QApplication, \
    QInputDialog, QProgressDialog
from basyx.aas.adapter.aasx import AASXReader, DictSupplementaryFileContainer
from basyx.aas.adapter.json import read_aas_json_file, AASToJsonEncoder
from basyx.aas.adapter.xml import read_aas_xml_file
from basyx.aas.model import (
    File,
    Key,
    ModelReference,
    SetIdentifiableStore,
    Submodel,
    Referable,
    Identifiable,
    ModellingKind,
)
from basyx.aas.util import traversal

import aas_editor.widgets as widgets
import aas_editor.widgets.messsageBoxes
from aas_editor.delegates import EditDelegate
from aas_editor.package import Package, StoredFile
from aas_editor.settings import FILTER_AAS_FILES, AAS_FILE_TYPE_FILTERS, NOT_GIVEN, REFERABLE_INHERITORS_ATTRS, \
    AAS_FILE_TYPES, SUBMODELS, FILESTORE
from aas_editor.settings.app_settings import NAME_ROLE, OBJECT_ROLE, PACKAGE_ROLE, \
    MAX_RECENT_FILES, OPENED_PACKS_ROLE, ADD_ITEM_ROLE, \
    CLEAR_ROW_ROLE, AppSettings, COLUMN_NAME_ROLE, OBJECT_COLUMN_NAME, \
    OBJECT_VALUE_COLUMN_NAME, DEFAULT_COLUMNS_IN_PACKS_TABLE_TO_SHOW, COPY_ROLE, SUBMODEL_TEMPLATES_FOLDER, \
    RECOVERY_DIR, SETTINGS
from aas_editor.settings.shortcuts import (
    SC_CLOSE_FILE,
    SC_OPEN,
    SC_SAVE_ALL,
    SC_SAVE_AS,
)
from aas_editor.settings.icons import NEW_PACK_ICON, OPEN_ICON, OPEN_DRAG_ICON, SAVE_ICON, SAVE_ALL_ICON, ADD_ICON, \
    EDIT_JSON_ICON
from aas_editor.models.table_standard import history
from aas_editor.utils import util_type
from aas_editor.utils.util import getDefaultVal, getReqParams4init, getAttrTypeHint, \
    plainTip
from aas_editor.utils.util_classes import ClassesInfo
from aas_editor.treeviews.base import HeaderView, TreeView
from aas_editor import dialogs

# Own pool: one reader keeps open order and avoids GIL contention; macOS pool
# threads get 512 KB stacks, too small for deeply nested files (SIGBUS)
READ_POOL = QThreadPool()
READ_POOL.setMaxThreadCount(1)
READ_POOL.setStackSize(16 * 1024 * 1024)


class PackHeaderView(HeaderView):
    def initMenu(self) -> None:
        # Actions owned by the menu (addAction with a text): clearing deletes them
        self.clearMenu()
        self.menu.addAction("Show Basic Columns", lambda: self.showSectionWithNames(
            DEFAULT_COLUMNS_IN_PACKS_TABLE_TO_SHOW, only=True))

        allColumnsMenu = self.menu.addMenu("Select Columns")
        for i in self.actions():
            allColumnsMenu.addAction(i)

        showColumns4typeMenu = self.menu.addMenu("Show Columns for Attributes of Type")
        for cls, sectionNames in REFERABLE_INHERITORS_ATTRS.items():
            clsname = util_type.getTypeName(cls)
            showColumnsAct = showColumns4typeMenu.addAction(
                clsname, partial(self.showSectionWithNames, sectionNames, only=True))
            showColumnsAct.setStatusTip(f"Show attributes of Type: {clsname}")

        self.menu.addSeparator()
        self.menu.addAction("Show all columns", self.showAllSections)
        self.menu.addAction("Hide all columns", self.hideAllSections)
        self.menu.addAction("Resize columns equally", self.resizeSectionsEqual)

    def resizeSectionsEqual(self):
        self.resizeSections(HeaderView.ResizeMode.Stretch)
        self.resizeSections(HeaderView.ResizeMode.Interactive)

    def openMenu(self, point: QPoint):
        chosenSection = self.logicalIndexAt(point)
        hideChosenSection = self.menu.addAction(
            "Hide column", lambda: self.hideSection(chosenSection))
        self.menu.exec(self.viewport().mapToGlobal(point))
        self.menu.removeAction(hideChosenSection)
        hideChosenSection.deleteLater()


def readTemplateSubmodels(smFile: Path) -> typing.List[Submodel]:
    try:
        fileType = smFile.suffix.lower()
        if fileType == ".xml":
            objStore = read_aas_xml_file(smFile.as_posix())
        elif fileType == ".json":
            objStore = read_aas_json_file(smFile.as_posix())
        else:
            objStore = SetIdentifiableStore()
            AASXReader(smFile.as_posix()).read_into(objStore, DictSupplementaryFileContainer())
    except Exception as e:
        # A broken template file gives an empty menu instead of crashing the app
        logging.exception(f"Error while reading {smFile}: {e}. Submodels can not be read")
        return []
    return [obj for obj in objStore if isinstance(obj, Submodel)]


def readTemplateFiles(smFile: Path, submodel: Submodel) -> dict[str, StoredFile]:
    """The embedded files the submodel refers to, by name, from the template's AASX."""
    aasx = smFile.with_suffix(".aasx")
    names = {element.value for element in traversal.walk_submodel(submodel)
             if isinstance(element, File) and element.value}
    if not names or not aasx.exists():
        return {}
    files = DictSupplementaryFileContainer()
    try:
        with AASXReader(aasx.as_posix()) as reader:
            reader.read_into(SetIdentifiableStore(), files)
    except Exception:  # the submodel is usable without them
        logging.exception(f"Embedded files of the template unreadable: {aasx}")
    return {name: StoredFile(name, files) for name in names if name in files}


def replaceSubmodelId(submodel: Submodel, newId: str) -> None:
    """Set the id, also in the references of the submodel to its own elements."""
    oldId, submodel.id = submodel.id, newId
    for element in traversal.walk_submodel(submodel):
        for attr in ("first", "second", "value"):  # relationships, ReferenceElement
            ref = getattr(element, attr, None)
            # One key only: the submodel itself, e.g. the template it is made from
            if isinstance(ref, ModelReference) and len(ref.key) > 1 \
                    and ref.key[0].value == oldId:
                key = (Key(ref.key[0].type, newId), *ref.key[1:])
                setattr(element, attr,
                        ModelReference(key, ref.type, ref.referred_semantic_id))


def templateMenuPath(filepath: Path) -> typing.List[str]:
    """Menu path of a template file: version folders go into its label."""
    folders = [part for part in filepath.parts[:-1] if not part.isdigit()]
    version = ".".join(part for part in filepath.parts[:-1] if part.isdigit())
    return [*folders, f"{filepath.name} (v{version})" if version else filepath.name]


class PackTreeView(TreeView):
    EMPTY_VIEW_MSG = "Drop AAS files here or use File > Open"
    EMPTY_VIEW_ICON = OPEN_DRAG_ICON
    # Emitted from pool threads; queued to the GUI thread as the view lives there
    packRead = pyqtSignal(str, object)
    packReadFailed = pyqtSignal(str, bool, str, object)  # ..., FileCheck or None
    # FileCheck of a file the reader refused, and the reader's error
    fileChecked = pyqtSignal(object, str)
    packOpenedTolerantly = pyqtSignal(object)  # Package with dropped objects
    # A file could not be opened (normally, or tolerantly too); the reader's error.
    # Without a listener the view asks with a message box instead.
    openFailed = pyqtSignal(str, bool, str)
    userOpenStarted = pyqtSignal()  # the user opens files: earlier failures are old
    # Saved without its dropped objects, over the file or as another: stale notices
    droppedObjectsSaved = pyqtSignal(str)

    def __init__(self, parent=None, **kwargs):
        self.scanFolderForExistFiles()
        super(PackTreeView, self).__init__(parent,
                                           emptyViewMsg=self.EMPTY_VIEW_MSG,
                                           emptyViewIcon=self.EMPTY_VIEW_ICON, **kwargs)
        PackTreeView.__instance = self
        self.recentFilesSeparator = None
        self.setAcceptDrops(True)
        self.setExpandsOnDoubleClick(False)
        self.setSelectionBehavior(self.SelectionBehavior.SelectItems)
        self.setHeader(PackHeaderView(Qt.Orientation.Horizontal, self))
        # Files being read in the background -> callback run once opened
        self._loading: dict[Path, Optional[Callable[[Package], None]]] = {}
        self._loadProgress: Optional[QProgressDialog] = None
        self.packRead.connect(self._onPackRead)
        self.packReadFailed.connect(self._onPackReadFailed)

    # List template files in SUBMODEL_TEMPLATES_FOLDER (relative paths); parsing is
    # deferred to readTemplateSubmodels when the menu is opened, to keep startup fast
    def scanFolderForExistFiles(self):
        sm_templates_path = SUBMODEL_TEMPLATES_FOLDER

        if not sm_templates_path.is_dir():
            sm_templates_path.mkdir()

        # JSON parses fastest; a template shipped in several formats is listed only once
        smFiles = [file for suffix in ("json", "xml", "aasx")
                   for file in sm_templates_path.rglob(f"*.{suffix}")]
        listedTemplates = set()
        self.templateFiles = []
        for smFile in smFiles:
            if smFile.with_suffix("") in listedTemplates:
                continue
            listedTemplates.add(smFile.with_suffix(""))
            self.templateFiles.append(smFile.relative_to(sm_templates_path))

    @property
    def defaultNewFileType(self):
        return AppSettings.DEFAULT_NEW_FILETYPE.value()

    # noinspection PyArgumentList
    def initActions(self):
        super(PackTreeView, self).initActions()
        self.addAct.setText("Add package")
        self.addAct.setEnabled(True)


        self.addAsJsonAct = QAction(ADD_ICON, "Add as JSON", self,
                              statusTip="Add item to selected object from JSON",
                              triggered=lambda: self.onAddJson(),
                              enabled=True)
        self.addEditingAction(self.addAsJsonAct)

        self.editJsonAct = QAction("Edit as JSON", self,
                                   icon=EDIT_JSON_ICON,
                                   statusTip="Edit the object in JSON",
                                   triggered=lambda: self.onEditJson(),
                                   enabled=True)
        self.addEditingAction(self.editJsonAct)

        self.copyJsonAct = QAction("Copy as JSON", self,
                                   statusTip="Copy the object in JSON",
                                   triggered=lambda: self.onJsonCopy(),
                                   enabled=True)

        self.copyIdShortPathAct = QAction("Copy idShortPath", self,
                                   statusTip="Copy idShort Path of the object",
                                   triggered=lambda: self.onIdShortPathCopy(),
                                   enabled=True)

        self.newPackActs = []
        for filetype in AAS_FILE_TYPE_FILTERS:
            newPackAct = QAction(NEW_PACK_ICON, f"New AAS file as {filetype}", self,
                                 statusTip=f"Create new AAS file as {filetype}",
                                 triggered=partial(self.newPackWithDialog, filetype=filetype),
                                 enabled=True)
            self.newPackActs.append(newPackAct)
        self.newPackAct = QAction(NEW_PACK_ICON, "New AAS file", self,
                                  statusTip="Create new AAS file of the default type",
                                  triggered=lambda: self.newPackWithDialog())

        self.openPackAct = QAction(OPEN_ICON, "&Open AAS file", self,
                                   shortcut=SC_OPEN,
                                   statusTip="Open AAS file",
                                   triggered=lambda: self.openPackWithDialog(),
                                   enabled=True)

        # Recent files actions
        self.recentFileActs = []
        for i in range(MAX_RECENT_FILES):
            recentFileAct = QAction("", self, visible=False)
            recentFileAct.triggered.connect(
                partial(lambda act: self._openRecent(act.data()), recentFileAct))
            self.recentFileActs.append(recentFileAct)

        self.saveAct = QAction(SAVE_ICON, "Save", self,
                               statusTip="Save current file",
                               triggered=lambda: self.savePack(),
                               enabled=False)

        self.saveAsAct = QAction("Save As...", self,
                                 shortcut=SC_SAVE_AS,
                                 statusTip="Save current file as...",
                                 triggered=lambda: self.savePackAsWithDialog(),
                                 enabled=False)

        self.saveInActs = []
        for filetype in AAS_FILE_TYPES:
            saveInAct = QAction(f"Save in {filetype}", self,
                                statusTip=f"Save in {filetype}",
                                triggered=partial(self.savePackInTypeWithDialog, filetype=filetype),
                                enabled=False)
            self.saveInActs.append(saveInAct)

        self.saveAllAct = QAction(SAVE_ALL_ICON, "&Save All", self,
                                  shortcut=SC_SAVE_ALL,
                                  statusTip="Save all files",
                                  triggered=lambda: self.saveAll(),
                                  enabled=True)

        self.closeAct = QAction("Close AAS file", self,
                                shortcut=SC_CLOSE_FILE,
                                statusTip="Close current file",
                                triggered=lambda: self.closeFileWithDialog(),
                                enabled=False)

        self.revertAct = QAction(
            "Revert to Saved",
            self,
            statusTip="Drop unsaved changes of the current file and reload it",
            triggered=lambda: self.revertPackWithDialog(),
            enabled=False,
        )

        self.closeAllAct = QAction("Close all", self,
                                   statusTip="Close all files",
                                   triggered=lambda: self.closeAllFilesWithDialog(),
                                   enabled=False)

        self.autoScrollToSrcAct = QAction("Autoscroll to source", self,
                                          # icon=AUTOSCROLL_TO_SRC_ICON,
                                          toolTip="Autoscroll to source",
                                          statusTip="Autoscroll to source",
                                          checkable=True)
        self.autoScrollToSrcAct.toggle()
        self.autoScrollFromSrcAct = QAction("Autoscroll from source", self,
                                            # icon=AUTOSCROLL_FROM_SRC_ICON,
                                            toolTip="Autoscroll from source",
                                            statusTip="Autoscroll from source",
                                            checkable=True)

        self.autoScrollFromSrcAct.toggle()
        self.setItemDelegate(EditDelegate(self))

    def onTemplateFileChosen(self, filepath: Path) -> None:
        # File is re-read on each click, so pasted submodels are fresh objects
        file = SUBMODEL_TEMPLATES_FOLDER / filepath
        submodels = readTemplateSubmodels(file)
        for other in (
            file.with_suffix(suffix) for suffix in (".aasx", ".json", ".xml")
        ):
            if submodels:
                break
            if other != file and other.exists():  # same template, other format
                submodels = readTemplateSubmodels(other)
        if not submodels:
            QMessageBox.warning(
                self, "Add submodel from template",
                plainTip(f"No submodels found in: {filepath}")
            )
            return
        submodels.sort(key=lambda sm: sm.id_short or sm.id)
        byLabel = {f"{sm.id_short} ({sm.id})" if sm.id_short else sm.id: sm for sm in submodels}
        if len(byLabel) == 1:
            [submodel] = byLabel.values()
        else:
            label, ok = QInputDialog.getItem(
                self,
                "Add submodel from template",
                f"Submodels in {filepath.name}:",
                list(byLabel),
                0,
                False,
            )
            if not ok:
                return
            submodel = byLabel[label]
        # A new submodel of this asset, not the template itself
        replaceSubmodelId(submodel, f"urn:uuid:{uuid.uuid4()}")
        submodel.kind = ModellingKind.INSTANCE
        self.pasteSubmodel(submodel, readTemplateFiles(file, submodel))

    def pasteSubmodel(self, submodel: Submodel, files: dict[str, StoredFile]) -> None:
        """Paste the submodel with its files; none of them stays if it is not added."""
        submodels = self.currentIndex()
        packIndex = submodels.parent()
        package = packIndex.data(PACKAGE_ROLE)
        changed, count = package.changed, package.numOfSubmodels
        if package.file.suffix.lower() != ".aasx":
            files = {}  # JSON and XML cannot hold them
        with history.group():
            self._addFilesOf(submodel, files, package)
            self.setCurrentIndex(submodels)  # the view went to the added files
            self.treeClipboard.clear()
            self.treeClipboard.append(submodel)
            self.onPaste()
        if files and package.numOfSubmodels == count:
            history.rollback()
            package.changed = changed

    def _addFilesOf(self, submodel: Submodel, files: dict[str, StoredFile],
                    package: Package) -> None:
        """Add the files (by their name in the File elements) to the package; the
        elements get the names the files have there."""
        model = self.sourceModel()  # the search filter may hide the files group
        [packIndex] = model.match(QModelIndex(), OBJECT_ROLE, package, hits=1)
        group = next(index for row in range(model.rowCount(packIndex))
                     if (index := model.index(row, 0, packIndex)).data(NAME_ROLE)
                     == FILESTORE)
        for stored in files.values():
            model.setData(group, stored, ADD_ITEM_ROLE)
        for element in traversal.walk_submodel(submodel):
            if isinstance(element, File) and element.value in files:
                element.value = files[element.value].name

    def onEditCreate(self, objVal=None, index=QModelIndex()) -> bool:
        """
        :param objVal: value to set in dialog input widgets
        :param index: QModelIndex of the item to edit
        :raise KeyError if no typehint found and no objVal was given
        """
        if not index.isValid():
            index = self.currentIndex()
        if not index.isValid():
            return False

        objVal = objVal if objVal else index.data(Qt.ItemDataRole.EditRole)
        attribute = index.data(COLUMN_NAME_ROLE)
        parentObj = index.data(OBJECT_ROLE)
        try:
            if attribute == OBJECT_COLUMN_NAME:
                attrTypeHint = type(parentObj)
            else:
                attrTypeHint = getAttrTypeHint(type(parentObj), attribute)
        except KeyError as e:
            if objVal:
                attrTypeHint = type(objVal)
            else:
                raise KeyError("No typehint found for the given item", attribute)
        attrTypeHint, objVal = self._valueForDialog(
            parentObj, attribute, attrTypeHint, objVal)
        return self.replItemWithDialog(index=index, objTypeHint=attrTypeHint, title=f"Edit/Create {attribute}",
                                       objVal=objVal)

    def onEditJson(self):
        index = self.currentIndex()
        if index.isValid() and index.data(COLUMN_NAME_ROLE) == OBJECT_COLUMN_NAME:
            obj_json = self.copyJsonOfCurrentObject()
            return self.replItemWithDialog(index=index, objVal=obj_json, editDialogType=dialogs.EditObjJsonDialog)

    # noinspection PyUnresolvedReferences
    def initMenu(self):
        super(PackTreeView, self).initMenu()
        self.attrsMenu.insertAction(self.pasteAct, self.copyJsonAct)
        self.attrsMenu.insertAction(self.pasteAct, self.copyIdShortPathAct)

        self.initMenuAddExistingSubmodels()
        self.attrsMenu.insertAction(self.addAct, self.addAsJsonAct)
        self.attrsMenu.insertAction(self.editCreateInDialogAct, self.editJsonAct)

        self.attrsMenu.addSeparator()
        self.attrsMenu.addAction(self.saveAct)
        self.attrsMenu.addAction(self.saveAsAct)
        saveInMenu = self.attrsMenu.addMenu("Save in JSON/XML/AASX")
        for act in self.saveInActs:
            saveInMenu.addAction(act)
        self.attrsMenu.addAction(self.saveAllAct)
        self.attrsMenu.addAction(self.closeAct)
        self.attrsMenu.addAction(self.closeAllAct)
        # self.attrsMenu.insertAction(self.addAct, self.addExistingSubmodelsAct)

        self.openInCurrTabAct.triggered.connect(
            lambda: self.openInCurrTabClicked.emit(self.currentIndex()))
        self.openInNewWindowAct.triggered.connect(
            lambda: self.openInNewWindowClicked.emit(self.currentIndex()))

    # Create Menu for adding existing submodels.
    def initMenuAddExistingSubmodels(self):
        # 1. Initialize the root submenu
        self.addExistSubmodelsMenu = QMenu("Add submodel from template", self.attrsMenu)
        self.addExistSubmodelsMenu.setIcon(ADD_ICON)
        self.addExistSubmodelsMenu.menuAction().setEnabled(False)

        # 2. Iterate through your file paths
        for filepath in self.templateFiles:
            # current_level tracks where we are in the tree for this specific file
            current_level = self.addExistSubmodelsMenu

            clean_parts = templateMenuPath(filepath)

            # Use parts to build the nested structure; last part is the file itself
            for part in clean_parts[:-1]:
                # Look for an existing submenu with this title
                found_menu = None
                for action in current_level.actions():
                    menu = action.menu()
                    if menu and menu.title() == part:
                        found_menu = menu
                        break

                # If not found, create it and set its title
                if found_menu:
                    current_level = found_menu
                else:
                    current_level = current_level.addMenu(part)

            # 3. File entry: clicking it reads the file and lets the user pick a submodel
            fileAct = current_level.addAction(clean_parts[-1])
            fileAct.setStatusTip("Choose a submodel from this file to copy into current package")
            fileAct.triggered.connect(partial(self.onTemplateFileChosen, filepath))
        self.attrsMenu.insertMenu(self.addAct, self.addExistSubmodelsMenu)

    def updateActions(self, index: QModelIndex):
        super(PackTreeView, self).updateActions(index)
        self.updateCopyPasteSubmodelActs(index)
        self.updateOpenInActs(index)
        self.updateSaveActs(index)
        self.updateCloseActs(index)

    def updateCopyCutPasteDelActs(self, index: QModelIndex):
        super().updateCopyCutPasteDelActs(index)
        indexValid = index.isValid()
        obj = index.data(OBJECT_ROLE)
        isReferable = isinstance(obj, Referable)
        isIdentifiable = isinstance(obj, Identifiable)

        self.copyJsonAct.setEnabled(indexValid and isReferable)
        self.copyIdShortPathAct.setEnabled(indexValid and isReferable and not isIdentifiable)

    def updateCopyPasteSubmodelActs(self, index: QModelIndex):
        """Make the 'Add existing submodel' menu visible if the 'submodel' element is clicked."""
        attrName = index.data(NAME_ROLE)
        self.addExistSubmodelsMenu.menuAction().setEnabled(attrName == "submodels")

    def updateOpenInActs(self, index: QModelIndex):
        if index.isValid():
            for act in self.openInActs:
                act.setEnabled(True)

    def updateSaveActs(self, index: QModelIndex):
        self.saveAct.setEnabled(self.isSaveOk())
        text = f"Save {index.data(PACKAGE_ROLE)}" if self.isSaveOk() else "Save"
        self.saveAct.setText(text)
        self.saveAct.setToolTip(plainTip(text))
        self.saveAsAct.setEnabled(self.isSaveOk())
        for act in self.saveInActs:
            act.setEnabled(self.isSaveOk())
        self.saveAllAct.setEnabled(self.isSaveAllOk())

    def updateCloseActs(self, index: QModelIndex):
        self.closeAct.setEnabled(self.isCloseOk())
        self.revertAct.setEnabled(self.isCloseOk())
        self.closeAllAct.setEnabled(self.isCloseAllOk())

    def updateAddActs(self, index: QModelIndex):
        super().updateAddActs(index)

        attrName = index.data(NAME_ROLE)
        if attrName in ClassesInfo.packViewAttrs(Package):
            addActText = ClassesInfo.addActText(Package, attrName)
            self.addAct.setEnabled(True)
            self.addAct.setText(addActText)

        # Update add as JSON action based on add action
        self.addAsJsonAct.setEnabled(self.addAct.isEnabled())
        self.addAsJsonAct.setText(f"{self.addAct.text()} as JSON")
        if type(index.data(OBJECT_ROLE)) is Package:
            self.addAsJsonAct.setEnabled(False)

        # If no index is selected, enable adding a new package
        if not index.isValid():
            self.addAct.setEnabled(True)
            self.addAct.setText("Add package")

    def updateEditActs(self, index: QModelIndex):
        super().updateEditActs(index)
        self.editJsonAct.setEnabled(bool(index.flags() & Qt.ItemFlag.ItemIsEditable))

    def isSaveOk(self) -> bool:
        pack = self.currentIndex().data(PACKAGE_ROLE)
        return True if pack else False

    def isCloseOk(self) -> bool:
        pack = self.currentIndex().data(PACKAGE_ROLE)
        return True if pack else False

    def isSaveAllOk(self) -> bool:
        return True if self.model().data(QModelIndex(), OPENED_PACKS_ROLE) else False

    def isCloseAllOk(self) -> bool:
        return True if self.model().data(QModelIndex(), OPENED_PACKS_ROLE) else False

    @staticmethod
    def _addType(index: QModelIndex) -> Optional[type]:
        """What can be added to the row: a group of a file or operation, an element."""
        parentObj = index.data(OBJECT_ROLE)
        parentParentObj = index.parent().data(OBJECT_ROLE) if index.parent().isValid() else None

        if parentParentObj is not None and ClassesInfo.packViewAttrs(type(parentParentObj)):
            return ClassesInfo.addType(type(parentParentObj), index.data(NAME_ROLE))
        return ClassesInfo.addType(type(parentObj))

    def _get_add_type_for_parent(self, index: QModelIndex):
        addType = self._addType(index)
        if addType is None:
            raise TypeError("Parent type is not extendable:", type(index.data(OBJECT_ROLE)))
        return addType

    def onAddAct(self, parent: QModelIndex = None, **kwargs):
        parent = parent if parent else self.currentIndex()
        try:
            if not parent.isValid():
                return self.newPackWithDialog()
            objTypeHint = self._get_add_type_for_parent(parent)
            self.addItemWithDialog(parent=parent, objTypeHint=objTypeHint, **kwargs)
        except Exception as e:
            widgets.messsageBoxes.ErrorMessageBox.withTraceback(self, str(e)).exec()

    def onAddJson(self, parent: QModelIndex = None, **kwargs):
        kwargs["editDialogType"] = dialogs.EditObjJsonDialog
        self.onAddAct(parent=parent, **kwargs)

    def addItemWithDialog(self, parent: QModelIndex, objTypeHint, objVal=None,
                          title="", rmDefParams=False, **kwargs):
        if objTypeHint is Package:
            self.newPackWithDialog()
        elif objTypeHint is StoredFile:
            self.addFileWithDialog(parent)
        else:
            super().addItemWithDialog(parent=parent, objTypeHint=objTypeHint, objVal=objVal,
                                      title=title, rmDefParams=rmDefParams, **kwargs)


    def onJsonCopy(self):
        json2copy = self.copyJsonOfCurrentObject()
        self.treeClipboard.clear()
        self.treeClipboard.append(json2copy, objRepr=json2copy)
        clipboard = QApplication.clipboard()
        clipboard.setText(json2copy, QClipboard.Mode.Clipboard)

    def copyJsonOfCurrentObject(self) -> str:
        index = self.currentIndex()
        data2copy = index.data(COPY_ROLE)
        json2copy = json.dumps(data2copy, cls=AASToJsonEncoder, indent=2)
        return json2copy

    def onIdShortPathCopy(self):
        index = self.currentIndex()
        obj = index.data(OBJECT_ROLE)
        if isinstance(obj, Referable):
            idShortPath = obj.get_id_short_path()
            self.treeClipboard.clear()
            self.treeClipboard.append(idShortPath, objRepr=idShortPath)
            clipboard = QApplication.clipboard()
            clipboard.setText(idShortPath, QClipboard.Mode.Clipboard)

    def newPackWithDialog(self, filetype=None, filter=FILTER_AAS_FILES):
        saved = False
        filetype = self.defaultNewFileType if filetype is None else filetype
        file = str(self.startFolder() / f"new_aas_file.{filetype}")

        while not saved:
            file, _ = QFileDialog.getSaveFileName(self, 'Create new AAS File', file,
                                                  filter=filter,
                                                  initialFilter=AAS_FILE_TYPE_FILTERS[filetype])
            if file:
                pack = Package()
                saved = self.savePack(pack, file)
                if saved:
                    self.add_pack_to_tree(pack)
                    return pack
            else:
                # cancel pressed
                return

    @staticmethod
    def startFolder() -> Path:
        """Folder of the last opened or saved file, else Documents, else home."""
        files = SETTINGS.value("recentFiles", []) or []
        for file in files:
            if Path(file).parent.is_dir():
                return Path(file).parent
        documents = Path(
            QStandardPaths.writableLocation(
                QStandardPaths.StandardLocation.DocumentsLocation
            )
        )
        return documents if documents.is_dir() else Path.home()

    def openPackWithDialog(self, filter=FILTER_AAS_FILES):
        file, _ = QFileDialog.getOpenFileName(
            self, "Open AAS file", str(self.startFolder()), filter=filter
        )
        if file:
            self.userOpenStarted.emit()
            self.openPack(file)

    def addFileWithDialog(self, parent: QModelIndex):
        opened = False
        file = ""
        while not opened:
            file, _ = QFileDialog.getOpenFileName(self, "Add file", file)
            if file:
                storedFile = StoredFile(filePath=file)
                opened = self._setItemData(parent, storedFile, ADD_ITEM_ROLE)
            else:
                # cancel pressed
                return

    def openPack(self, file: str, *,
                 onOpened: Optional[Callable[[Package], None]] = None,
                 failsafe: bool = False) -> None:
        """Read the file in a background thread, then add it to the tree.

        Returns at once; onOpened gets the package once it is in the tree.
        failsafe: tolerant mode, skipping what cannot be read.
        """
        absFile = Path(file).absolute()
        if absFile in self._loading:
            return
        opened = self._openedAs(absFile)
        if opened is not None:
            self.showOpenedFile(opened.file)
            return
        self._loading[absFile] = onOpened
        # str: session restore passes Path objects, the read signals carry str
        self._readPackInBackground(str(file), failsafe=failsafe)
        self._updateLoadProgress()

    def _openedAs(self, file: Path) -> Optional[Package]:
        """The package opened from this file, also through a link or other case."""
        return next((pack for pack in self.model().data(QModelIndex(), OPENED_PACKS_ROLE)
                     if _isSameFile(pack.file, file)), None)

    def showOpenedFile(self, file: Path) -> None:
        """Select the row of an opened file: opening it again just shows it."""
        for row in range(self.model().rowCount()):
            index = self.model().index(row, 0)
            if index.data(PACKAGE_ROLE).file == file:
                self.setCurrentIndex(index)
                self.scrollTo(index)
                return

    def _openRecent(self, file: str) -> None:
        self.userOpenStarted.emit()
        self.openPack(file)

    def openTolerantly(self, file: str) -> None:
        self.openPack(file, failsafe=True)

    def loadingFiles(self) -> set[Path]:
        return set(self._loading)

    def _readPackInBackground(self, file: str, failsafe: bool) -> None:
        def read() -> None:
            # Plain Python only here: no Qt widget or model access off the GUI thread
            try:
                pack = Package(file, failsafe=failsafe)
            except BaseException:  # anything else would leave the file loading forever
                tb = traceback.format_exc()
                self.packReadFailed.emit(file, failsafe, tb,
                                         None if failsafe else _checkUnreadable(file))
            else:
                self.packRead.emit(file, pack)

        READ_POOL.start(read)

    def _finishLoad(self, file: str) -> Optional[Callable[[Package], None]]:
        onOpened = self._loading.pop(Path(file).absolute(), None)
        self._updateLoadProgress()
        return onOpened

    def _updateLoadProgress(self) -> None:
        if not self._loading:
            if self._loadProgress is not None:
                self._loadProgress.close()
                self._loadProgress.deleteLater()
                self._loadProgress = None
            return
        if self._loadProgress is None:
            self._loadProgress = QProgressDialog(self)
            self._loadProgress.setWindowTitle("Opening AAS file")
            self._loadProgress.setCancelButton(None)
            self._loadProgress.setRange(0, 0)  # busy indicator
            # Small files finish before the dialog would show up
            self._loadProgress.setMinimumDuration(300)
            self._loadProgress.setValue(0)
        names = "\n".join(file.name for file in self._loading)
        self._loadProgress.setLabelText(f"Opening:\n{names}")

    def _onPackRead(self, file: str, pack: Package) -> None:
        onOpened = self._finishLoad(file)
        self.updateRecentFiles(pack.file.absolute().as_posix())
        self.add_pack_to_tree(pack)
        if pack.dropped:
            self.packOpenedTolerantly.emit(pack)
        if onOpened is not None:
            onOpened(pack)

    def _onPackReadFailed(self, file: str, failsafe: bool, tb: str,
                          check: "Optional[FileCheck]") -> None:
        error = tb.strip().splitlines()[-1]
        if check is not None:
            self.fileChecked.emit(check, error)
        if self.receivers(self.openFailed):  # the main window shows a notice
            self._finishLoad(file)
            if failsafe:
                self.removeFromRecentFiles(file)
            self.openFailed.emit(file, failsafe, error)
            return
        if failsafe:
            self._finishLoad(file)
            self.removeFromRecentFiles(file)
            error = tb.strip().splitlines()[-1]
            widgets.messsageBoxes.ErrorMessageBox.withDetailedText(
                self, f"Package {file} couldn't be opened: {error}\n\n{tb}").exec()
            return
        msgBox = QMessageBox()
        msgBox.setIcon(QMessageBox.Icon.Warning)
        msgBox.setText(plainTip(f"Error while reading package:\n{file}"))
        msgBox.setInformativeText(plainTip(
            f"{_checkSummary(check)}\n\nProceeding may result in missing or incorrect "
            "objects. Continue anyway?"))
        msgBox.setStandardButtons(
            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Yes)
        msgBox.setDefaultButton(QMessageBox.StandardButton.Yes)
        msgBox.setDetailedText(tb)
        if msgBox.exec() == QMessageBox.StandardButton.Yes:
            self._readPackInBackground(file, failsafe=True)
        else:
            self._finishLoad(file)

    def indexOfObjects(self, objects: typing.Sequence[object]) -> QModelIndex:
        """View row of objects[-1], found along the object path from the package.

        Invalid if a row is missing or hidden by the search filter.
        """
        from aas_editor.models.deep_search import isGroupRow

        model = self.sourceModel()
        index = QModelIndex()
        for obj in objects:
            children = [model.index(row, 0, index)
                        for row in range(model.rowCount(index))]
            # Objects may sit in a group row: shells, submodels, files...
            children += [model.index(row, 0, group) for group in children
                         if isGroupRow(group.data(OBJECT_ROLE))
                         for row in range(model.rowCount(group))]
            index = next((child for child in children
                          if _sameObject(child.data(OBJECT_ROLE), obj)), QModelIndex())
            if not index.isValid():
                return QModelIndex()
        return self.model().mapFromSource(index)

    def add_pack_to_tree(self, pack: Package):
        self.model().setData(QModelIndex(), pack, ADD_ITEM_ROLE)

    def updateWindowModified(self) -> None:
        """Derive the shared window modified flag from the per-package changed flags.

        The flag drives the save prompts on close, so it must never be cleared while any
        opened package still holds unsaved changes.
        """
        packs = self.model().data(QModelIndex(), OPENED_PACKS_ROLE)
        self.setWindowModified(any(pack.changed for pack in packs))

    def savePack(self, pack: Package = None, file: str = None) -> bool:
        pack = self.currentIndex().data(PACKAGE_ROLE) if pack is None else pack
        if pack is None:
            return False
        originalFile = pack.file  # write(file) changes pack.file on Save-As
        target = pack.file if file is None else Path(file).absolute()
        if self._openedAs(target) not in (None, pack):
            QMessageBox.warning(
                self,
                "Not saved",
                plainTip(f"Close it first or choose another file. Open in AAS "
                         f"Manager: {target.name}"),
            )
            return False
        if target.suffix.lower() not in (".aasx", ".json", ".xml"):
            QMessageBox.warning(
                self, "Not saved",
                plainTip(f"End the file name with .aasx, .json or .xml: {target.name}"))
            return False
        # Also after a Save As: the original still holds the dropped objects
        losesDropped = bool(pack.dropped) \
            and _isSameFile(target, pack.droppedFrom)
        if losesDropped:
            answer = self._askSaveWithoutDropped(pack)
            if answer == QMessageBox.StandardButton.Yes:
                return self.savePackAsWithDialog(pack=pack)
            if answer != QMessageBox.StandardButton.Save:
                return False
        if target.suffix.lower() != ".aasx" and len(pack.fileStore):
            answer = QMessageBox.question(
                self, "Embedded files would be lost",
                plainTip(f"{target.suffix[1:].upper()} files cannot hold the embedded "
                         f"files of {pack.name}. Save without them?"),
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel)
            if answer != QMessageBox.StandardButton.Save:
                return False
        try:
            pack.write(file)
        except Exception as e:  # any: the caller (e.g. quitting) must know it failed
            logging.exception(f"Could not save {target}")
            QMessageBox.warning(self, "Not saved",
                                plainTip(f"Could not save {target.name}: {e}"))
            return False
        if pack.dropped:  # the original is overwritten or no longer open
            self.droppedObjectsSaved.emit(originalFile.absolute().as_posix())
        if losesDropped:
            pack.dropped = []
        pack.changed = False
        pack.delete_recovery()
        self.updateRecentFiles(pack.file.absolute().as_posix())
        self.updateWindowModified()
        return True

    def _askSaveWithoutDropped(self, pack: Package) -> QMessageBox.StandardButton:
        count = len(pack.dropped)
        objects = f"{count} object{'' if count == 1 else 's'}"
        buttons = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Save \
            | QMessageBox.StandardButton.Cancel
        box = QMessageBox(QMessageBox.Icon.Warning, "Objects would be lost",
                          plainTip(f"{objects} of {pack.droppedFrom.name} could not be "
                                   f"read when opening it tolerantly and would be lost "
                                   f"when saving over the file."), buttons, self)
        box.setInformativeText("Save as a copy to keep the original file, or save "
                               "anyway.")
        box.setDetailedText("\n".join(d.text() for d in pack.dropped))
        box.button(QMessageBox.StandardButton.Yes).setText("Save as Copy…")
        box.button(QMessageBox.StandardButton.Save).setText("Save Anyway")
        box.setDefaultButton(QMessageBox.StandardButton.Yes)
        return box.exec()

    def savePackInTypeWithDialog(self, filetype=None, pack: Package = None) -> bool:
        pack = self.currentIndex().data(PACKAGE_ROLE) if pack is None else pack
        file = pack.file.as_posix() if filetype is None else pack.file.with_suffix(f".{filetype}").as_posix()
        return self.savePackAsWithDialog(file, pack)

    def savePackAsWithDialog(self, file=None, pack: Package = None, filter=FILTER_AAS_FILES) -> bool:
        pack = self.currentIndex().data(PACKAGE_ROLE) if pack is None else pack
        if pack is None:
            return False
        file = pack.file.as_posix() if file is None else file
        while True:
            file, _ = QFileDialog.getSaveFileName(
                self, "Save AAS File", file, filter=filter
            )
            if not file:  # cancel pressed
                return False
            if self.savePack(pack, file):
                return True

    def saveAll(self) -> bool:
        # Unchanged files stay as they are on disk
        saved = [
            self.savePack(pack)
            for pack in self.model().data(QModelIndex(), OPENED_PACKS_ROLE)
            if pack.changed
        ]
        self.updateWindowModified()
        return all(saved)

    def closeFileWithDialog(self, pack: Optional[Package] = None) -> None:
        pack = self.currentIndex().data(PACKAGE_ROLE) if pack is None else pack
        try:
            packItem, = self.model().match(QModelIndex(), OBJECT_ROLE, pack, hits=1)
        except ValueError:
            QMessageBox.critical(self, "Not found error",
                                 plainTip(f"The file to close is not found: {pack}"))
            return

        if packItem.isValid():
            if not self._resolveUnappliedJson(pack):
                return
            try:
                if pack.changed:
                    dialog = QMessageBox(
                        QMessageBox.Icon.NoIcon,
                        f"Close {pack}",
                        plainTip(f"Do you want to save your changes in {pack} before "
                                 f"closing?"),
                        standardButtons=QMessageBox.StandardButton.Save
                        | QMessageBox.StandardButton.Cancel
                        | QMessageBox.StandardButton.Discard,
                        parent=self,
                    )
                    dialog.setDefaultButton(QMessageBox.StandardButton.Save)
                    dialog.button(QMessageBox.StandardButton.Save).setText(
                        "&Save and Close"
                    )
                    res = dialog.exec()
                    if res == QMessageBox.StandardButton.Save:
                        if not self.savePack(pack):
                            return
                    elif res == QMessageBox.StandardButton.Cancel:
                        return
                    elif res == QMessageBox.StandardButton.Discard:
                        # Discarding: drop the recovery file so it is not offered for
                        # restore next launch. (A failed Save keeps it, as a safety net.)
                        pack.delete_recovery()
                self.closeFile(packItem)
            except AttributeError as e:
                QMessageBox.critical(self, "Error", f"No chosen package to close: {e}")

    def revertPackWithDialog(self) -> None:
        """Drop unsaved changes: close the file without saving and read it again."""
        pack = self.currentIndex().data(PACKAGE_ROLE)
        if pack is None:
            return
        if not pack.file.exists():
            QMessageBox.warning(
                self, "Revert to saved", plainTip(f"Never saved: {pack.file.name}")
            )
            return
        if pack.changed:
            answer = QMessageBox.question(
                self, "Revert to saved",
                plainTip(f"Drop all unsaved changes of {pack.file.name} and reload "
                         f"it?"),
                QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel)
            if answer != QMessageBox.StandardButton.Discard:
                return
        packItem, = self.model().match(QModelIndex(), OBJECT_ROLE, pack, hits=1)
        pack.delete_recovery()
        self.closeFile(packItem)
        # As it was opened (tolerantly or not); closing dropped its undo steps
        self.openPack(str(pack.file), failsafe=pack.failsafe or bool(pack.dropped))

    def _resolveUnappliedJson(self, pack: Optional[Package] = None) -> bool:
        """Closing pack (None: all) drops JSON typed for it but not applied: ask
        first. False if cancelled."""
        from aas_editor.widgets.tab import ItemPane

        panes = [*self.window().findChildren(ItemPane), *ItemPane.openedWindows]
        return all(pane._resolveUnappliedJson(quitting=True) for pane in panes
                   if pack is None or pane.packItem.data(PACKAGE_ROLE) is pack)

    def closeAllFilesWithDialog(self):
        if not self._resolveUnappliedJson():
            return
        self.updateWindowModified()
        if self.isWindowModified():
            dialog = QMessageBox(QMessageBox.Icon.NoIcon, f"Close all AAS files",
                                 f"Do you want to save your changes before closing? ",
                                 standardButtons=QMessageBox.StandardButton.Save |
                                                 QMessageBox.StandardButton.Cancel |
                                                 QMessageBox.StandardButton.Discard)
            dialog.setDefaultButton(QMessageBox.StandardButton.Save)
            dialog.button(QMessageBox.StandardButton.Save).setText("&Save and Close All")
            res = dialog.exec()
            if res == QMessageBox.StandardButton.Save:
                if not self.saveAll():
                    return
            elif res == QMessageBox.StandardButton.Cancel:
                return
            elif res == QMessageBox.StandardButton.Discard:
                # Explicitly discarding all: drop recovery files for unsaved packages
                # so they are not offered for restore on next launch.
                for pack in self.model().data(QModelIndex(), OPENED_PACKS_ROLE):
                    if pack.changed:
                        pack.delete_recovery()
        self.closeAllFiles()

    def closeAllFiles(self):
        for pack in self.model().data(QModelIndex(), OPENED_PACKS_ROLE):
            packItem, = self.model().match(QModelIndex(), OBJECT_ROLE, pack, hits=1)
            self.closeFile(packItem)

    def closeFile(self, packItem: QModelIndex):
        self.model().setData(packItem, NOT_GIVEN, CLEAR_ROW_ROLE)
        self.updateWindowModified()
        # Updated on the way out of the file, while it still counted as open
        self.updateActions(self.currentIndex())

    @staticmethod
    def isRecoveryFile(file) -> bool:
        """Recovery files are internal auto-saves and must never reach the recent files list."""
        try:
            # resolve() (not absolute()) so symlinks and '..' segments normalise; an
            # unresolved path could slip a recovery file past this check into recents.
            return Path(file).resolve().parent == RECOVERY_DIR.resolve()
        except (TypeError, ValueError, OSError):
            return False

    def updateRecentFiles(self, file: str):
        if self.isRecoveryFile(file):
            return
        self.removeFromRecentFiles(file)
        files = SETTINGS.value('recentFiles', [])
        files.insert(0, file)
        del files[MAX_RECENT_FILES:]
        SETTINGS.setValue('recentFiles', files)
        self.updateRecentFileActs()

    def removeFromRecentFiles(self, file: str):
        files = SETTINGS.value('recentFiles', [])
        try:
            files.remove(file)
        except ValueError:
            pass
        except AttributeError:
            files = []
        SETTINGS.setValue('recentFiles', files)
        self.updateRecentFileActs()

    def updateRecentFileActs(self):
        files = SETTINGS.value('recentFiles', [])
        try:
            files = files[:MAX_RECENT_FILES]
        except TypeError:
            files = []

        for i, file in enumerate(files):
            recentFileAct = self.recentFileActs[i]
            recentFileAct.setText(Path(file).name)
            recentFileAct.setData(file)
            recentFileAct.setStatusTip(file)
            recentFileAct.setToolTip(plainTip(file))
            recentFileAct.setVisible(True)

        for i in range(len(files), MAX_RECENT_FILES):
            self.recentFileActs[i].setVisible(False)

        if self.recentFilesSeparator is not None:
            self.recentFilesSeparator.setVisible(bool(files))

    def collapse(self, index: QtCore.QModelIndex) -> None:
        newIndex = index.siblingAtColumn(0)
        if not self.isExpanded(index) or not self.model().index(0, 0, index).isValid():
            if newIndex.parent() != self.rootIndex():
                newIndex = newIndex.parent()
        self.setCurrentIndex(newIndex)
        super(PackTreeView, self).collapse(newIndex)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Right, Qt.Key.Key_Left):
            self.setFocus()
            currIndex = self.currentIndex()
            if event.key() == Qt.Key.Key_Right:
                self.navigate2nextEnabledItemInRow(currIndex)
            else:
                self.navigate2nextEnabledItemInRow(currIndex, leftDirection=True)
        else:
            super(PackTreeView, self).keyPressEvent(event)

    def navigate2nextEnabledItemInRow(self, index: QModelIndex, leftDirection=False):
        delta = -1 if leftDirection else +1
        currCol = index.column()
        if index.isValid():
            visCol = self.header().visualIndex(currCol)
            i = delta
            while True:
                newLogCol = self.header().logicalIndex(visCol + i)
                nextItem = index.siblingAtColumn(newLogCol)
                if visCol + i < 0 or visCol + i >= self.header().count():
                    break
                if not self.header().isSectionHidden(newLogCol) and nextItem.flags() & Qt.ItemFlag.ItemIsEnabled:
                    self.setCurrentIndex(index.siblingAtColumn(newLogCol))
                    break
                i += delta

    @staticmethod
    def droppedAasFiles(mimeData: QMimeData) -> list[str]:
        return [
            url.toLocalFile()
            for url in mimeData.urls()
            if url.isLocalFile()
            and Path(url.toLocalFile()).suffix.lower() in (".aasx", ".json", ".xml")
        ]

    def dragEnterEvent(self, event: QDragEnterEvent):
        if self.droppedAasFiles(event.mimeData()):
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if self.droppedAasFiles(event.mimeData()):
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, e: QDropEvent) -> None:
        self.userOpenStarted.emit()
        for file in self.droppedAasFiles(e.mimeData()):
            self.openPack(file)

    def onOneItemDelClear(self, index: QModelIndex):
        attribute = index.data(COLUMN_NAME_ROLE)
        if isinstance(index.data(OBJECT_ROLE), Package):
            self.closeFileWithDialog(index.data(OBJECT_ROLE))
        elif attribute in (OBJECT_COLUMN_NAME, OBJECT_VALUE_COLUMN_NAME):
            super(PackTreeView, self).onOneItemDelClear(index)
        else:
            parentObjType = type(index.data(OBJECT_ROLE))
            try:
                defaultVal = getDefaultVal(parentObjType, attribute)
            except AttributeError:
                QMessageBox.warning(self, "Not changed", f"{attribute} is required")
                return
            self._setItemData(index, defaultVal, Qt.ItemDataRole.EditRole)

    def isPasteOk(self, index: QModelIndex) -> bool:
        if self.treeClipboard.isEmpty() or not index.isValid():
            return False

        attrName = index.data(COLUMN_NAME_ROLE)
        if attrName in (OBJECT_COLUMN_NAME, OBJECT_VALUE_COLUMN_NAME):
            # Into the row or beside it; a row is no attribute to replace
            obj = self.treeClipboard.objForPasteCheck
            return any(isinstance(obj, self._addType(row) or ())
                       for row in (index, index.parent())
                       if row.parent().isValid())  # files are opened, not pasted

        currObj = index.data(OBJECT_ROLE)
        currObjType = type(currObj)
        try:
            attrTypehint = getAttrTypeHint(currObjType, attrName, delOptional=False)
        except KeyError as e:
            logging.exception(e)
            return False

        try:
            if util_type.fitsType(self.treeClipboard.objects[-1], attrTypehint):
                return True
            if ClassesInfo.addType(currObjType) and isinstance(self.treeClipboard.objForPasteCheck, ClassesInfo.addType(currObjType)):
                return True
        except (AttributeError, TypeError) as e:
            logging.exception(e)
        return False

    def onPaste(self):
        index = self.currentIndex()
        attrName = index.data(COLUMN_NAME_ROLE)
        if attrName in (OBJECT_COLUMN_NAME, OBJECT_VALUE_COLUMN_NAME):
            super(PackTreeView, self).onPaste()
        else:
            obj2paste = self.treeClipboard.objects[-1]
            targetTypeHint = getAttrTypeHint(type(index.data(OBJECT_ROLE)), attrName, delOptional=False)
            reqAttrsDict = getReqParams4init(type(obj2paste), rmDefParams=True)

            # if no req. attrs, paste data without dialog
            # else paste data with dialog for asking to check req. attrs
            if util_type.fitsType(obj2paste, targetTypeHint):
                self._onPasteReplace(index, obj2paste, withDialog=bool(reqAttrsDict))

    def add_handover_to_file(
        self, handover_submodel: Submodel,
        files: Optional[typing.Dict[str, str]] = None
    ) -> bool:
        """Add the given handover submodel to the currently open package file.

        Returns whether it was added.

        files: PDF name in the File elements -> its path.
        The PDFs go into the package with the submodel: one undo step, and
        none of them stays if the submodel cannot be added.
        """
        try:
            package = self._ensure_package()
            if not package:
                return False
            packIndex = self.model().match(QModelIndex(), OBJECT_ROLE, package,
                                           hits=1)[0]
            groups = {self.model().index(row, 0, packIndex).data(NAME_ROLE):
                      self.model().index(row, 0, packIndex)
                      for row in range(self.model().rowCount(packIndex))}
            if SUBMODELS not in groups:
                QMessageBox.warning(self, "Update Warning",
                                    "Submodels node not found in package tree.")
                return False
            # Read all PDFs first: a missing one changes nothing
            read = DictSupplementaryFileContainer()
            pdfs = {}
            for name, path in (files or {}).items():
                with Path(path).open("rb") as pdf:
                    pdfs[name] = StoredFile(read.add_file(
                        f"/aasx/files/{name}", pdf, "application/pdf"), read)
            changed = package.changed
            with history.group():
                self._addFilesOf(handover_submodel, pdfs, package)
                self.setFocus()
                self.setCurrentIndex(groups[SUBMODELS])
                self.treeClipboard.clear()
                self.treeClipboard.append(handover_submodel)
                added = self._setItemData(groups[SUBMODELS], handover_submodel,
                                          ADD_ITEM_ROLE)
            if not added:
                if pdfs:  # the PDFs just added, without a submodel
                    history.rollback()
                    package.changed = changed
                return False
            QMessageBox.information(self, "Success",
                                    plainTip(f"Handover submodel added to "
                                             f"{package.file.name}"))
            return True
        except Exception as e:
            logging.exception("Failed to add handover submodel")
            widgets.messsageBoxes.ErrorMessageBox.withTraceback(self, f"Failed to add handover submodel: {e}").exec()
            return False

    def _ensure_package(self):
        currentIndex = self.currentIndex()
        package = currentIndex.data(PACKAGE_ROLE)

        if package:
            return package

        reply = QMessageBox.question(
            self,
            "No Package Open",
            "No AAS file is selected. Would you like to create a new file for the handover submodel?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Yes,
        )

        if reply == QMessageBox.StandardButton.Yes:
            return self.newPackWithDialog()

        return None


def _isSameFile(a: Path, b: Path) -> bool:
    """Also through links, and names in other case where the disk ignores it."""
    try:
        return a == b or a.samefile(b)
    except OSError:  # one of them does not exist
        return False


def _sameObject(a: object, b: object) -> bool:
    """StoredFile rows are rebuilt on each read: compare those by name."""
    if isinstance(a, StoredFile) and isinstance(b, StoredFile):
        return a.name == b.name
    return a is b


if TYPE_CHECKING:
    from aas_editor.utils.file_check import FileCheck


def _checkUnreadable(file: str) -> "Optional[FileCheck]":
    """Why basyx could not read the file: check it against the AAS schema."""
    from aas_editor.utils.file_check import checkFile

    try:
        return checkFile(Path(file))
    except Exception:  # noqa: BLE001  the check must never stop the loading
        logging.exception(f"Checking unreadable file failed: {file}")
        return None


def _checkSummary(check: "FileCheck") -> str:
    if check is None or check.error:
        reason = f" ({check.error})" if check is not None else ""
        return f"The file might not align with the official schema{reason}."
    count = len(check.problems)
    if not count:
        return "The file follows the AAS 3.1 schema; the reader still refused it " \
               "(details below and in the Problems tab)."
    return f"{count} problem{'' if count == 1 else 's'} found against the AAS 3.1 " \
           f"schema, listed in the Problems tab."
