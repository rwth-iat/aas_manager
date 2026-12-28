#  Copyright (C) 2021  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
from types import GeneratorType
from typing import Iterable

from basyx.aas.adapter.aasx import DictSupplementaryFileContainer
from basyx.aas.model import AbstractObjectStore

from aas_editor.models import StandardItem
from aas_editor.settings.app_settings import PACKAGE_ROLE, ATTRIBUTE_COLUMN
from aas_editor.utils.util_classes import ClassesInfo
from aas_editor.utils.util_type import isIterable
from aas_editor.package import Package, StoredFile


class PackTreeViewItem(StandardItem):
    """Children are built on first children() call, so opening a pack is cheap"""
    populated = False

    def __init__(self, obj, parent, **kwargs):
        super().__init__(obj, parent=parent, **kwargs)
        if obj is None and parent is None:
            self.child = []
        elif isinstance(obj, Package):
            self.typehint = Package
            self.package = obj
        else:
            self.package = parent.data(PACKAGE_ROLE)
        if isinstance(obj, GeneratorType):
            # A generator can be iterated once only; parent then replaces obj
            self.populate()

    def children(self) -> tuple:
        if not self.populated:
            self.populate()
        return super().children()

    def hasChildObjs(self) -> bool:
        """Whether populate() would create children, without creating them"""
        if ClassesInfo.hasPackViewAttrs(type(self.obj)):
            return bool(ClassesInfo.packViewAttrs(type(self.obj)))
        return isIterable(self.obj) and any(True for _ in self.obj)

    def populate(self):
        self.populated = True
        kwargs = {
            "parent": self,
            "new": self.new,
        }
        if ClassesInfo.hasPackViewAttrs(type(self.obj)):
            for attr in ClassesInfo.packViewAttrs(type(self.obj)):
                # set package objStore as obj, so that delete works
                itemObj = getattr(self.obj, attr)
                # Also of the files group, which no annotation gives: without a
                # type, anything pasted on it would replace the file store
                packItem = PackTreeViewItem(
                    itemObj, name=attr, **kwargs,
                    typehint=Iterable[ClassesInfo.addType(type(self.obj), attr)])
                if isinstance(itemObj, GeneratorType):
                    packItem.obj = self.obj.objStore
        elif isIterable(self.obj):
            if isinstance(self.obj, DictSupplementaryFileContainer):
                self._populateFileContainer(self.obj, **kwargs)
            elif isinstance(self.obj, AbstractObjectStore):
                # The store holds all types: only those of this group
                self._populateIterable(getattr(self.parentObj, self.objName), **kwargs)
            else:
                self._populateIterable(self.obj, **kwargs)

    @staticmethod
    def _populateIterable(obj, **kwargs):
        for sub_item_obj in obj:
            PackTreeViewItem(sub_item_obj, **kwargs)

    @staticmethod
    def _populateFileContainer(fileContainer, **kwargs):
        # populate file container
        for name in fileContainer:
            itemObj = StoredFile(name, fileContainer)
            PackTreeViewItem(itemObj, **kwargs)

    def _getEditRoleData(self, column, column_name):
        if column == ATTRIBUTE_COLUMN:
            return self.obj
        return super(PackTreeViewItem, self)._getEditRoleData(column, column_name)
