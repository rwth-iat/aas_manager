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
import traceback
from collections import namedtuple, deque
from collections.abc import Collection, MutableMapping, MutableSequence
from contextlib import contextmanager
from typing import Any, Iterable, Iterator, Union, AbstractSet, List, Optional

from PyQt6.QtCore import QAbstractItemModel, QVariant, QModelIndex, Qt, QSize, \
    QPersistentModelIndex, QObject, pyqtSignal
from PyQt6.QtGui import QFont
from basyx.aas.adapter.aasx import DictSupplementaryFileContainer
from basyx.aas.model import AdministrativeInformation, ConstrainedList, \
    Identifiable, NamespaceSet, Reference
from basyx.aas.model.datatypes import from_xsd, xsd_repr

from aas_editor.models import StandardItem
from aas_editor.package import Package
from aas_editor.settings.app_settings import NAME_ROLE, OBJECT_ROLE, ATTRIBUTE_COLUMN, \
    VALUE_COLUMN, PACKAGE_ROLE, PACK_ITEM_ROLE, DEFAULT_FONT, ADD_ITEM_ROLE, CLEAR_ROW_ROLE, \
    DATA_CHANGE_FAILED_ROLE, IS_LINK_ROLE, TYPE_COLUMN, \
    TYPE_ROLE, UNDO_ROLE, REDO_ROLE, MAX_UNDOS, UPDATE_ROLE, TYPE_HINT_COLUMN, COLUMN_NAME_ROLE, \
    LINKED_ITEM_ROLE, COPY_ROLE
from aas_editor.settings import DICT_TYPES, NOT_GIVEN
from aas_editor.settings.colors import textColors
from aas_editor.utils.util import copyWithoutParent

from aas_editor.utils.util_classes import ClassesInfo
from aas_editor.additional.classes import DictItem

SetDataItem = namedtuple("SetDataItem", ("index", "value", "role"))
# ADD_ITEM_ROLE value of a delete's undo: re-add obj at its old row
Reinsert = namedtuple("Reinsert", ("obj", "row"))
# item: what undoes the change in model; pack: the file it changed;
# top: its top-level row, which moves when rows above it go (a file closed);
# path: (row, its object) from the top to item.index, and its column
HistoryEntry = namedtuple("HistoryEntry",
                          ("model", "item", "pack", "top", "path", "column"))
Step = List[HistoryEntry]


class RefusedEdit(ValueError):
    """The edit is not possible: the user is told why, it is no bug to report."""


class History(QObject):
    """One undo/redo history for all models, in the order the changes were done.

    An entry keeps its model alive, so it can be undone after a view dropped the
    model (the item pane builds one per shown item). Undoing in reverse order
    brings every object back to the state the entry was recorded in.
    """
    changed = pyqtSignal()
    replayed = pyqtSignal(QObject)  # model a change was undone or redone in

    def __init__(self) -> None:
        super().__init__()
        self.undoSteps: deque[Step] = deque(maxlen=MAX_UNDOS)
        self.redoSteps: List[Step] = []
        self._step: Optional[Step] = None  # collects a group or a replay

    def record(self, model: "StandardTable", item: SetDataItem) -> None:
        index = QModelIndex(item.index)
        path = []
        top = parent = index
        while parent.isValid():
            path.insert(0, (parent.row(), model.objByIndex(parent).obj))
            top, parent = parent, parent.parent()
        entry = HistoryEntry(model, item, model.data(index, PACKAGE_ROLE),
                             QPersistentModelIndex(top), path, index.column())
        if self._step is not None:
            self._step.append(entry)
            return
        self._push([entry])

    def _push(self, step: Step) -> None:
        self.undoSteps.append(step)
        self.redoSteps.clear()
        self.changed.emit()

    @contextmanager
    def group(self) -> Iterator[None]:
        """Changes done inside are undone as one step."""
        if self._step is not None:  # inside a group or a replay already
            yield
            return
        self._step = []
        try:
            yield
        finally:
            step, self._step = self._step, None
            if step:
                self._push(step)

    def undo(self) -> bool:
        return self._replay(self.undoSteps, self.redoSteps)

    def redo(self) -> bool:
        return self._replay(self.redoSteps, self.undoSteps)

    def rollback(self) -> None:
        """Undo the last step for good: what a failed action did halfway."""
        if self.undo():
            self.redoSteps.pop()
            self.changed.emit()

    def _replay(self, source: MutableSequence[Step],
                target: MutableSequence[Step]) -> bool:
        if not source:
            return False
        step = source.pop()
        self._step = []  # the changes done now are what redoes (undoes) them
        try:
            done = [e for e in reversed(step)
                    if e.model.setData(self._index(e), e.item.value, e.item.role)]
        finally:
            inverse, self._step = self._step, None
        if inverse:
            target.append(inverse)
        for entry in done:
            if entry.pack is not None:
                entry.pack.changed = True
        for model in {id(entry.model): entry.model for entry in done}.values():
            self.replayed.emit(model)
        self.changed.emit()
        return bool(done)

    @staticmethod
    def _index(entry: HistoryEntry) -> QModelIndex:
        """The entry's row; found again by its path if the rows were rebuilt.

        Undone in reverse order, the tree has the shape it had at record time,
        but a set (e.g. the submodels of a file) may list its objects in another
        order: the object tells the row then.
        """
        if entry.item.index.isValid():
            return QModelIndex(entry.item.index)
        path = list(entry.path)
        if path and entry.top.isValid():
            path[0] = (entry.top.row(), path[0][1])
        index = QModelIndex()
        for depth, (row, obj) in enumerate(path, start=1):
            objs = [item.obj for item in entry.model.objByIndex(index).children()]
            if row >= len(objs) or objs[row] is not obj:
                row = next((i for i, other in enumerate(objs) if other is obj), row)
            column = entry.column if depth == len(path) else 0
            index = entry.model.index(row, column, index)
        return index

    def forget(self, pack: Package) -> None:
        """Drop the steps of a closed file: undo must not change it."""
        def kept(steps: Iterable[Step]) -> List[Step]:
            return [step for step in steps if all(e.pack is not pack for e in step)]
        self.undoSteps = deque(kept(self.undoSteps), maxlen=MAX_UNDOS)
        self.redoSteps = kept(self.redoSteps)
        self.changed.emit()

    def clear(self) -> None:
        self.undoSteps.clear()
        self.redoSteps.clear()
        self.changed.emit()


history = History()


def insertAt(
    container: Union[MutableSequence, MutableMapping, AbstractSet], obj: Any,
    row: Optional[int]
) -> None:
    """Add obj to the container so that iterating it yields obj at row."""
    if isinstance(container, MutableSequence):
        container.insert(len(container) if row is None else row, obj)
        return
    if not isinstance(container, DICT_TYPES) and obj in container:
        # The set would not change, but undo would take out its only entry
        raise RefusedEdit(f"Entry already exists: {obj}")
    # Sets and dicts keep insertion order: re-add the items after row
    tail = [] if row is None else list(container)[row:]
    if isinstance(container, DICT_TYPES):
        if obj.key in container:  # the add would overwrite that entry's text
            raise RefusedEdit(f"Key already exists: {obj.key}")
        container[obj.key] = obj.value  # first: a language set must not get empty
        for key in tail:
            container[key] = container.pop(key)
    else:
        before = list(container)
        try:
            for item in tail:
                container.discard(item)
            container.add(obj)
            for item in tail:
                container.add(item)
        except Exception:  # e.g. duplicate idShort: leave the set as it was
            for item in list(container):
                container.discard(item)
            for item in before:
                container.add(item)
            raise


def checkValueType(obj: Any, valueType: Optional[type], ignore: str = "") -> None:
    """:raise RefusedEdit if a value of obj could not be read as valueType"""
    for attr in ("value", "min", "max"):
        value = getattr(obj, attr, None)
        if attr == ignore or value is None:
            continue
        try:
            from_xsd(xsd_repr(value), valueType)
        except (ValueError, TypeError) as e:
            raise RefusedEdit(f"Change or clear the {attr} first, it does not fit "
                              f"the new value type: {value}") from e


def checkReadable(obj: Any, name: str, value: Any, pack: Optional[Package]) -> None:
    """:raise RefusedEdit if basyx sets the value, but could not open the saved file"""
    if name == "version" and isinstance(obj, AdministrativeInformation) \
            and not value and obj.revision:
        raise RefusedEdit("Clear the revision first, it requires a version "
                          "(Constraint AASd-005)")
    if name == "supplemental_semantic_id" and value and obj.semantic_id is None:
        raise RefusedEdit("Set the semantic_id first, supplemental ones require it "
                          "(Constraint AASd-118)")
    if name == "id" and isinstance(obj, Identifiable) and pack is not None \
            and any(other.id == value for other in pack.objStore if other is not obj):
        raise RefusedEdit(f"Another object of the file has this id: {value}")
    if name == "value_type":
        checkValueType(obj, value)


def replaceAttr(obj: Any, name: str, value: Any, pack: Optional[Package] = None) -> Any:
    """Set an attribute of an AAS object of pack; return what sets it back."""
    checkReadable(obj, name, value, pack)
    oldValue = getattr(obj, name)
    if isinstance(oldValue, (NamespaceSet, ConstrainedList)):
        return replaceContent(oldValue, value)
    if isinstance(oldValue, (list, set)) and value is not None:
        # Not basyx's default (), to which nothing can be added, nor a dialog's list
        value = type(oldValue)(value)
    elif value is None and name in ("submodel", "is_case_of"):
        value = set()  # as basyx's constructors do: None takes no additions
    elif isinstance(value, (str, Reference)) and value == oldValue:
        return oldValue  # basyx would find its name taken, by the object itself

    # basyx takes an object with a new id_short, semantic_id... out of its sets and
    # adds it at the end, or not at all if a rule refuses it
    sets = getattr(getattr(obj, "parent", None), "namespace_element_sets", ())
    places = [(set_, row) for set_ in sets
              for row, item in enumerate(set_) if item is obj]
    try:
        setattr(obj, name, value)
    except Exception:
        for set_, row in places:
            if obj not in set_:
                setattr(obj, name, oldValue)
                insertAt(set_, obj, row)
        raise
    for set_, row in places:
        if row < len(set_) - 1 and list(set_)[row] is not obj:
            set_.remove(obj)
            insertAt(set_, obj, row)
    return oldValue


def replaceContent(container: Union[NamespaceSet, ConstrainedList],
                   items: Iterable) -> list:
    """Replace the items of a container basyx keeps; return the old ones."""
    before, items = list(container), list(items)
    if isinstance(container, ConstrainedList):
        container[:] = items
        return before
    try:
        container.clear()
        for item in items:
            container.add(item)
    except Exception:
        container.clear()
        for item in before:
            container.add(item)
        raise
    return before


class StandardTable(QAbstractItemModel):
    currFont = QFont(DEFAULT_FONT)
    removing: Optional[tuple] = None  # (parent, first, last) while rows are removed

    def __init__(self, columns=("Item",), rootItem: StandardItem = None):
        super(StandardTable, self).__init__()
        self._rootItem = rootItem
        self._columns = columns
        self.lastErrorMsg = ""

    def index(self, row: int, column: int = 0, parent: QModelIndex = QModelIndex()) -> QModelIndex:
        # Called per role at every paint via the proxy: avoid hasIndex() -> rowCount()
        children = self.objByIndex(parent).children()
        if 0 <= row < len(children) and 0 <= column < len(self._columns):
            return self.createIndex(row, column, children[row])
        return QModelIndex()

    def parent(self, child: QModelIndex) -> QModelIndex:
        if not child.isValid():
            return QModelIndex()

        try:
            childObj = self.objByIndex(child)
            parentObj = childObj.parent()
        except (RuntimeError, AttributeError) as e:
            logging.exception(e)
            return QModelIndex()

        if parentObj == self._rootItem or not parentObj:
            return QModelIndex()

        grandParentObj = parentObj.parent()
        row = grandParentObj.childRow(parentObj)
        return self.createIndex(row, 0, parentObj)

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self.objByIndex(parent).children())

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self._columns)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = ...) -> Any:
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            return self._columns[section]

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags

        column = index.column()
        if column in (TYPE_COLUMN, TYPE_HINT_COLUMN):
            return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

        # Fixed columns always have display text; rendering it per paint is costly
        isFixedColumn = column in (ATTRIBUTE_COLUMN, VALUE_COLUMN)
        if not isFixedColumn and index.data(Qt.ItemDataRole.DisplayRole) is None:
            return Qt.ItemFlag.NoItemFlags

        return Qt.ItemFlag.ItemIsEditable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

    def hasChildren(self, parent: QModelIndex = ...) -> bool:
        return True if self.rowCount(parent) else False

    def objByIndex(self, index: QModelIndex):
        if not index.isValid():
            return self._rootItem
        return index.internalPointer()

    def iterItems(self, parent: QModelIndex = QModelIndex()) -> QModelIndex:
        def recurse(parent: QModelIndex):
            for row in range(self.rowCount(parent)):
                childIndex = self.index(row, 0, parent)
                yield childIndex
                child = self.objByIndex(childIndex)
                if child.children():
                    yield from recurse(childIndex)
        yield from recurse(parent)

    def match(self, start: QModelIndex, role: int, value: Any, hits: int = ...,
              flags: Qt.MatchFlag = ...) -> List[QModelIndex]:
        kwargs = {}
        if hits is not ...:
            kwargs["hits"] = hits
        if flags is not ...:
            kwargs["flags"] = flags

        tests = {
            OBJECT_ROLE: lambda data: data is value or data == value,
            TYPE_ROLE: lambda data: issubclass(value, data),
            Qt.ItemDataRole.DisplayRole: lambda data: value == data,
        }
        if role not in tests or hits == 0:
            return super(StandardTable, self).match(start, role, value, **kwargs)
        res = []
        for item in self.iterItems(start):
            try:
                if tests[role](item.data(role)):
                    res.append(item)
            except AttributeError:
                continue
            if hits == len(res):
                break
        return res

    def addItem(self, obj: Union[Package, 'SubmodelElement', Iterable],
                parent: QModelIndex = QModelIndex(), row: Optional[int] = None):
        """Add obj as last child of parent, or at row (undo of a delete)."""
        parent = parent.siblingAtColumn(0)
        # Build lazy children first, else populate() would add obj a second time
        self.rowCount(parent)
        self._addItemObjToParentObj(obj, parent, row)
        itemInitKwargs = self._getKwargsForItemInit(obj, parent)
        return self._addItem(parent, itemInitKwargs, row)

    def _getKwargsForItemInit(self, obj: Union[Package, 'SubmodelElement', Iterable], parent):
        parentItem = self.objByIndex(parent)
        kwargs = {
            "obj": obj,
            "parent": parentItem,
        }
        return kwargs

    def _addItemObjToParentObj(self, obj: Union[Package, 'SubmodelElement', Iterable],
                               parent: QModelIndex, row: Optional[int] = None):
        # Not parent.data(): Qt hands out a copy of a list or dict
        parentObj = self.objByIndex(parent).obj
        if isinstance(parentObj, (AbstractSet, MutableSequence, *DICT_TYPES)):
            insertAt(parentObj, obj, row)
        else:
            raise RefusedEdit(
                f"Nothing can be added to an object of type: {type(parentObj).__name__}")

    def _addItem(self, parent: QModelIndex, itemInitKwargs, row: Optional[int] = None):
        row = self.rowCount(parent) if row is None else row
        self.beginInsertRows(parent, row, row)
        item = self.itemTyp(**itemInitKwargs)
        # The new item is the last child: re-parent the siblings after row to
        # move it there (Qt keeps children in order of setParent)
        parentItem = item.parent()
        for sibling in parentItem.children()[row:-1]:
            sibling.setParent(None)
            sibling.setParent(parentItem)
        self.endInsertRows()
        itemIndex = self.index(item.row(), 0, parent)
        if not isinstance(item.obj, Package):  # opening a file is not undone
            history.record(self, SetDataItem(index=QPersistentModelIndex(itemIndex),
                                             value=NOT_GIVEN, role=CLEAR_ROW_ROLE))
        return itemIndex

    def beingRemoved(self, index: QModelIndex) -> bool:
        """True if index or one of its parents is in the rows being removed."""
        if self.removing is None:
            return False
        parent, first, last = self.removing
        while index.isValid():
            if index.parent() == parent and first <= index.row() <= last:
                return True
            index = index.parent()
        return False

    def update(self, index: QModelIndex):
        """Update item: remove all children rows, then add updated rows"""
        if not index.isValid():
            return QVariant()
        # Views must not take the rebuilt rows for added or removed items
        self.refreshing = True
        try:
            return self._update(index)
        finally:
            self.refreshing = False

    def _update(self, index: QModelIndex) -> bool:
        # Rows hang below column 0: announced for another column, views would keep
        # the old rows, with pointers to deleted items
        index = index.siblingAtColumn(0)
        item = self.objByIndex(index)
        if not getattr(item, "populated", True):
            # Rows never built (never expanded): they get built from the new
            # object when needed. Building them here would announce rows twice.
            pass
        else:
            oldRows = len(item.children())
            if oldRows:
                self.removeRows(0, oldRows, index)  # announces the removal itself
            item.populate()
            newRows = item.children()
            if newRows:
                # Announced first: a proxy that has not seen index yet reads its
                # rows now, and would count rows already there twice
                for row in newRows:
                    row.setParent(None)
                self.beginInsertRows(index, 0, len(newRows) - 1)
                for row in newRows:
                    row.setParent(item)
                self.endInsertRows()
        # The row itself; the last column must exist, or views ignore the signal
        lastColumn = self.columnCount(index.parent()) - 1
        self.dataChanged.emit(
            index.siblingAtColumn(0), index.siblingAtColumn(lastColumn)
        )
        return True

    def data(self, index: QModelIndex, role: int = ...) -> Any:
        if role == Qt.ItemDataRole.ForegroundRole:
            return self._getFgColor(index)
        if role == Qt.ItemDataRole.FontRole:
            return self._getFont(index)
        if role == Qt.ItemDataRole.SizeHintRole:
            fontSize = self.currFont.pointSize()
            return QSize(-1, int((fontSize+2)*1.9))
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        if role == DATA_CHANGE_FAILED_ROLE:
            return self.lastErrorMsg
        if role == UNDO_ROLE:
            return history.undoSteps
        if role == REDO_ROLE:
            return history.redoSteps
        if role == COLUMN_NAME_ROLE:
            column = index.column()
            return self._columns[column]
        if role == LINKED_ITEM_ROLE:
            return self.getLinkedItem(index)
        if role == COPY_ROLE:
            try:
                if index.column() in (ATTRIBUTE_COLUMN, VALUE_COLUMN):
                    return copyWithoutParent(index.data(OBJECT_ROLE))
                elif index.column() in (TYPE_COLUMN, TYPE_HINT_COLUMN):
                    return index.data(Qt.ItemDataRole.DisplayRole)
                else:
                    return copyWithoutParent(index.data(Qt.ItemDataRole.EditRole))
            except Exception as e:
                tb = traceback.format_exc()
                self.lastErrorMsg = f"Error occurred copying {index.data(NAME_ROLE)}: {e}\n\n{tb}"
                logging.exception(self.lastErrorMsg)
                self.dataChanged.emit(index, index, [DATA_CHANGE_FAILED_ROLE])
        else:
            item = self.objByIndex(index)
            column = index.column()
            return item.data(role, column, column_name=self._columns[column])

    def _getFgColor(self, index: QModelIndex):
        column = index.column()
        # color fg in red if obj type and typehint don't fit
        if index.data(IS_LINK_ROLE):
            return textColors().link
        elif column == ATTRIBUTE_COLUMN:
            if self.objByIndex(index).new:
                return textColors().new
            elif self.objByIndex(index).changed:
                return textColors().changed
        return QVariant()

    def _getFont(self, index: QModelIndex):
        font = QFont(self.currFont)
        if index.data(IS_LINK_ROLE):
            font.setUnderline(True)
        elif index.column() == ATTRIBUTE_COLUMN:
            font.setBold(True)
            font.setUnderline(True)
        elif index.column() not in (TYPE_COLUMN, TYPE_HINT_COLUMN):
            font.setItalic(True)
        return font

    def getLinkedItem(self, index: QModelIndex) -> QModelIndex:
        if not index.data(IS_LINK_ROLE):
            return QModelIndex()
        try:
            reference = self.data(index, OBJECT_ROLE)
            objStore = self.data(index, PACKAGE_ROLE).objStore
            obj = reference.resolve(objStore)
            linkedPackItem, = self.data(index, PACK_ITEM_ROLE).model().match(QModelIndex(), OBJECT_ROLE, obj, hits=1)
            return linkedPackItem
        except AttributeError:
            return QModelIndex()

    def setData(self, index: QModelIndex, value: Any, role: int = ...) -> bool:
        if isinstance(index, QPersistentModelIndex):
            index = QModelIndex(index)
        if not index.isValid() and role not in (Qt.ItemDataRole.FontRole, ADD_ITEM_ROLE, UNDO_ROLE, REDO_ROLE):
            return False  # not QVariant(): it is true, undo would count it as done
        elif role == Qt.ItemDataRole.FontRole:
            if isinstance(value, QFont):
                font = QFont(value)
                self.currFont.setPointSize(font.pointSize())
                self.dataChanged.emit(self.index(0), self.index(self.rowCount()))
                return True
        elif role == ADD_ITEM_ROLE:
            try:
                if isinstance(value, Reinsert):
                    self.addItem(value.obj, index, value.row)
                else:
                    self.addItem(value, index)
                return True
            except Exception as e:
                tb = traceback.format_exc()
                self.lastErrorMsg = f"Error occurred while adding item to {index.data(NAME_ROLE)}: {e}\n\n{tb}"
                logging.exception(self.lastErrorMsg)
                self.dataChanged.emit(index, index, [DATA_CHANGE_FAILED_ROLE])
        elif role == CLEAR_ROW_ROLE:
            try:
                parent = index.parent()
                cleared = self.clearRow(index.row(), parent, value)
                self.dataChanged.emit(parent, parent)
                return cleared
            except Exception as e:
                tb = traceback.format_exc()
                self.lastErrorMsg = f"{index.data(NAME_ROLE)} could not be deleted or set to default: {e}\n\n{tb}"
                self.dataChanged.emit(index, index, [DATA_CHANGE_FAILED_ROLE])
        elif role == Qt.ItemDataRole.EditRole:
            try:
                newValue, oldValue = self.editItem(index, value)
                self.setChanged(index)
                self.update(index)
                history.record(self, SetDataItem(index=QPersistentModelIndex(index),
                                                 value=oldValue, role=role))
                return True
            except Exception as e:
                tb = traceback.format_exc()
                self.lastErrorMsg = f"Error occurred while setting {getattr(self.objByIndex(index), 'objectName', 'UNKNOWN_OBJECT')}: {e}\n\n{tb}"
                self.dataChanged.emit(index, index, [DATA_CHANGE_FAILED_ROLE])
        elif role == UNDO_ROLE:
            return history.undo()
        elif role == REDO_ROLE:
            return history.redo()
        elif role == UPDATE_ROLE:
            self.update(index)
        else:
            raise ValueError(f"Unknown role: {role}")
        return False

    def editItem(self, index: QModelIndex, newValue):
        item = self.objByIndex(index)

        parentObj = item.parentObj
        if ClassesInfo.changedParentObject(type(parentObj)) and index.parent().isValid():
            parentObj = getattr(parentObj, ClassesInfo.changedParentObject(type(parentObj)))

        if isinstance(parentObj, MutableSequence):
            oldValue = item.obj
            # The row, not index(): that finds the first of equal entries
            parentObj[index.row()] = newValue
            item.obj = newValue
        elif isinstance(parentObj, AbstractSet):
            oldValue = item.obj
            row = list(parentObj).index(oldValue)
            parentObj.remove(oldValue)
            try:
                insertAt(parentObj, newValue, row)  # same place, not the end
            except Exception:
                insertAt(parentObj, oldValue, row)
                raise
            item.obj = newValue
        elif isinstance(item.obj, DictItem):
            oldValue: DictItem = item.obj
            if newValue.key != oldValue.key:
                # Added first: it may be refused, or replace the only language
                insertAt(parentObj, newValue, list(parentObj).index(oldValue.key))
                parentObj.pop(oldValue.key)
            else:
                parentObj[newValue.key] = newValue.value
            item.obj = newValue
        elif isinstance(parentObj, tuple):
            raise RefusedEdit("Edit the whole object instead of one entry")
        else:
            try:
                oldValue = replaceAttr(parentObj, item.objName, newValue,
                                       index.data(PACKAGE_ROLE))
            except TypeError as e:
                # FIXME: Warning:pyi40aas specific code part for setting Property.value
                valueTypeRow = next((row for row, i in enumerate(item.parent().children())
                                     if i.objName == "value_type"), None)
                if valueTypeRow is None:
                    raise e
                checkValueType(parentObj, type(newValue), ignore=item.objName)
                oldValue = getattr(parentObj, item.objName)
                setattr(parentObj, item.objName, None)  # it fits only the old type
                self.setData(self.index(valueTypeRow, 0, index.parent()),
                             type(newValue), Qt.ItemDataRole.EditRole)
                setattr(parentObj, item.objName, newValue)
            item.obj = getattr(parentObj, item.objName)
        return newValue, oldValue

    def setChanged(self, index: QModelIndex) -> None:
        """Set the item and all parents as changed"""
        if not index.isValid():
            return
        self.objByIndex(index).changed = True
        if index.parent().isValid():
            self.setChanged(index.parent())
        else:
            packItem: QModelIndex = index.data(PACK_ITEM_ROLE)
            if packItem and packItem.isValid():
                packItem.model().dataChanged.emit(packItem, packItem)

    def removeRows(self, row: int, count: int, parent: QModelIndex = ...) -> bool:
        parentItem = self.objByIndex(parent)

        # Views reacting to the removal must not take these rows as still there
        self.removing = (parent, row, row + count - 1)
        try:
            self.beginRemoveRows(parent, row, row+count-1)
            for n in range(count):
                child = parentItem.children()[row]
                child.setParent(None)
                # child.deleteLater()
            self.endRemoveRows()
        finally:
            self.removing = None
        return True

    def clearRows(self, row: int, count: int,
                  parent: QModelIndex = ..., defaultVal=NOT_GIVEN) -> bool:
        """Delete rows if they are children of Iterable else set to Default.

        False if that changed nothing: it was refused, or was the default."""
        parentItem = self.objByIndex(parent)
        parentObj = parentItem.data(OBJECT_ROLE)

        # if parentObj is Submodel and the parentObj is not rootItem
        # set submodel_element as parentObj
        if parent.isValid():
            try:
                parentAttr = ClassesInfo.changedParentObject(type(parentObj))
                parentObj = getattr(parentObj, parentAttr)
            except AttributeError:
                pass

        for currRow in range(row+count-1, row-1, -1):
            child = parentItem.children()[currRow]
            if isinstance(parentObj, (MutableSequence, *DICT_TYPES, AbstractSet,
                                      DictSupplementaryFileContainer)):
                if isinstance(parentObj, DictSupplementaryFileContainer):
                    # Kept outside the package: undo adds the file again, as the
                    # same object: older steps (a rename) are of it
                    oldValue, name = child.obj, child.obj.name
                    kept = DictSupplementaryFileContainer()
                    kept.add_file(name, oldValue.file(), oldValue.mime_type)
                    parentObj.delete_file(name)
                    oldValue.setFileStore(name, kept)
                elif isinstance(parentObj, MutableSequence):
                    oldValue = parentObj.pop(currRow)
                elif isinstance(parentObj, DICT_TYPES):
                    oldValue: DictItem = child.data(OBJECT_ROLE)
                    parentObj.pop(oldValue.key)
                elif isinstance(parentObj, AbstractSet):
                    parentObj.discard(child.obj)
                    oldValue = child.obj
                else:
                    raise TypeError(
                        f"Unknown parent object type: "
                        f"object could not be deleted or set to default: "
                        f"{type(parentObj)}")
                self.removeRow(currRow, parent)
                history.record(self, SetDataItem(index=QPersistentModelIndex(parent),
                                                 value=Reinsert(oldValue, currRow),
                                                 role=ADD_ITEM_ROLE))
            else:
                if not defaultVal == NOT_GIVEN:
                    if child.obj == defaultVal or (
                            isinstance(child.obj, Collection)
                            and not child.obj and not defaultVal):
                        return False  # already cleared: no undo step
                    index = self.index(currRow, 0, parent)
                    if not self.setData(index, defaultVal, Qt.ItemDataRole.EditRole):
                        return False
                elif isinstance(child.obj, Package):
                    # close package: not undone, and its changes neither
                    self.removeRow(currRow, parent)
                    history.forget(child.obj)
                elif isinstance(parentObj, tuple):
                    raise RefusedEdit("Edit the whole object instead of one entry")
                else:
                    raise RefusedEdit(f"{child.objectName} is required")
        return True

    def clearRow(self, row: int, parent: QModelIndex = ..., defaultVal=NOT_GIVEN) -> bool:
        """Delete row if it is child of Iterable else set to Default"""
        return self.clearRows(row, 1, parent, defaultVal)
