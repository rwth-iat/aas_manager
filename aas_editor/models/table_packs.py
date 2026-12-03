#  Copyright (C) 2021  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/

from typing import Any, Iterable, Optional, Union

from PyQt6.QtCore import QModelIndex, Qt
from PyQt6.QtGui import QFont

from aas_editor.models import StandardTable, PackTreeViewItem
from aas_editor.models.table_standard import insertAt
from aas_editor.package import Package
from aas_editor.settings.app_settings import (
    PACKAGE_ROLE,
    DEFAULT_FONT,
    OPENED_PACKS_ROLE,
    OPENED_FILES_ROLE,
    DEFAULT_COLUMNS_IN_PACKS_TABLE,
    OBJECT_ROLE,
    COLUMN_NAME_ROLE,
    NAME_ROLE,
    TYPE_COLUMN_NAME,
)
from aas_editor.settings.aas_settings import (
    CONCEPT_DESCRIPTIONS,
    FILESTORE,
    SHELLS,
    SUBMODELS,
)
from aas_editor.utils.util_classes import ClassesInfo


GROUP_LABELS = {SHELLS: "Shells", SUBMODELS: "Submodels",
                CONCEPT_DESCRIPTIONS: "Concept descriptions", FILESTORE: "Files"}


class PacksTable(StandardTable):
    itemTyp = PackTreeViewItem
    currFont = QFont(DEFAULT_FONT)

    def openedPacks(self):
        packs = set()
        for i in range(self.rowCount()):
            item = self.index(row=i)
            pack: Package = item.data(PACKAGE_ROLE)
            if pack:
                try:
                    packs.add(pack)
                except AttributeError:
                    continue
        return packs

    def openedFiles(self):
        files = set([pack.file for pack in self.openedPacks()])
        return files

    def _packChanged(self, pack: Package) -> None:
        for row in range(self.rowCount()):
            index = self.index(row, 0)
            if self.objByIndex(index).obj is pack:
                self.dataChanged.emit(index, index, [Qt.ItemDataRole.DisplayRole])

    def data(self, index: QModelIndex, role: int = ...) -> Any:
        if (
            role == Qt.ItemDataRole.DisplayRole
            and index.parent().isValid()
            and not index.parent().parent().isValid()
            and index.data(NAME_ROLE) in GROUP_LABELS
        ):  # shells, submodels... of a file
            if index.column() == 0:
                pack = index.data(PACKAGE_ROLE)
                # Only the shown group: each count walks the whole store
                count = {SHELLS: lambda: pack.numOfShells,
                         SUBMODELS: lambda: pack.numOfSubmodels,
                         CONCEPT_DESCRIPTIONS: lambda: pack.numOfConceptDescriptions,
                         FILESTORE: lambda: len(pack.fileStore),
                         }[index.data(NAME_ROLE)]()
                return f"{GROUP_LABELS[index.data(NAME_ROLE)]} ({count})"
            if index.data(COLUMN_NAME_ROLE) == TYPE_COLUMN_NAME:
                return "Group"
        if role == Qt.ItemDataRole.DisplayRole and index.column() == 0 \
                and not index.parent().isValid():
            pack = self.objByIndex(index).obj
            if isinstance(pack, Package) and pack.changed:
                return f"{super().data(index, role)} *"  # unsaved changes
        if role == Qt.ItemDataRole.ForegroundRole:
            return self._getFgColor(index)
        elif role == OPENED_PACKS_ROLE:
            return self.openedPacks()
        elif role == OPENED_FILES_ROLE:
            return self.openedFiles()
        else:
            return super(PacksTable, self).data(index, role)

    def hasChildren(self, parent: QModelIndex = QModelIndex()) -> bool:
        item = self.objByIndex(parent)
        if not item.populated:
            return item.hasChildObjs()
        return super().hasChildren(parent)

    def canFetchMore(self, parent: QModelIndex) -> bool:
        # Lets the proxy answer hasChildren() without mapping (building) children
        return not self.objByIndex(parent).populated

    def fetchMore(self, parent: QModelIndex) -> None:
        # No row count was observed before: populating silently is consistent
        self.objByIndex(parent).children()

    def editItem(self, index: QModelIndex, value):
        value = None if str(value) == "None" else value
        if index.data(COLUMN_NAME_ROLE) not in DEFAULT_COLUMNS_IN_PACKS_TABLE:
            parentObj = index.data(OBJECT_ROLE)
            objName = index.data(COLUMN_NAME_ROLE)
            oldValue = getattr(parentObj, objName)
            setattr(parentObj, objName, value)
            return value, oldValue
        else:
            return super().editItem(index, value)

    def _addItemObjToParentObj(self, obj: Union[Package, 'SubmodelElement', Iterable],
                               parent: QModelIndex, row: Optional[int] = None):
        parentObj = parent.data(OBJECT_ROLE)
        parentObjCls = type(parentObj)
        parentName = parent.data(NAME_ROLE)
        if isinstance(obj, Package):
            return
        elif parentName in ClassesInfo.packViewAttrs(Package):
            package: Package = parent.data(PACKAGE_ROLE)
            package.add(obj)
        elif ClassesInfo.changedParentObject(parentObjCls): #FIXME: Refactor
            parentObj = getattr(parentObj, ClassesInfo.changedParentObject(parentObjCls))
            insertAt(parentObj, obj, row)
        else:
            return super()._addItemObjToParentObj(obj, parent, row)

    def _getKwargsForItemInit(self, obj: Union[Package, 'SubmodelElement', Iterable], parent):
        kwargs = super()._getKwargsForItemInit(obj, parent)
        if isinstance(obj, Package):
            obj.onChanged = self._packChanged
            kwargs["parent"] = self._rootItem
            kwargs["new"] = False
        return kwargs

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        flags = super().flags(index)

        if Qt.ItemFlag.ItemIsEditable & flags and not self._isEditable(index):
            flags ^= Qt.ItemFlag.ItemIsEditable
        return flags

    def _isEditable(self, index: QModelIndex):
        objtype = type(index.data(OBJECT_ROLE))
        return not ClassesInfo.isForbiddenToEditInGui(objtype)
