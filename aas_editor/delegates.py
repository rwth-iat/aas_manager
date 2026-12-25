#  Copyright (C) 2021  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
from basyx.aas.model.aas import *
from basyx.aas.model.base import *
from basyx.aas.model.concept import *
from basyx.aas.model.submodel import *

from enum import Enum

from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import QWidget, QStyledItemDelegate, QStyleOptionViewItem, QStyle, \
    QCompleter, QCheckBox
from PyQt6 import QtCore
from PyQt6.QtCore import Qt, QModelIndex

from aas_editor.settings import DEFAULT_COMPLETIONS
from aas_editor.additional.classes import DictItem
from aas_editor.utils.util_type import issubtype, isoftype
from aas_editor.widgets.editWidgets import (
    ComboBox,
    CompleterComboBox,
    DictItemEdit,
    LineEdit,
    intValidator,
)


class ColorDelegate(QStyledItemDelegate):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.hoverIndex = QModelIndex()

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex):
        opt = QStyleOptionViewItem(option)
        # paint row of the tree with MouseOver style if one cell of the row is chosen
        if not opt.state & QStyle.StateFlag.State_HasFocus \
                and not opt.state & QStyle.StateFlag.State_Selected:
            view = opt.styleObject
            hoverIndex: QModelIndex = view.currentIndex()
            if not opt.state & QStyle.StateFlag.State_MouseOver and index.siblingAtColumn(0) == hoverIndex.siblingAtColumn(0):
                opt.state |= QStyle.StateFlag.State_MouseOver

        # Search highlight from the model; filled here because QSS item styling
        # ignores BackgroundRole
        highlight = index.data(Qt.ItemDataRole.BackgroundRole)
        if highlight is not None:
            painter.fillRect(opt.rect, highlight)
        super(ColorDelegate, self).paint(painter, opt, index)


class EditDelegate(ColorDelegate):
    editableTypesInTable = (bool, int, str, Enum)

    def createEditor(self, parent: QWidget, option: 'QStyleOptionViewItem',
                     index: QtCore.QModelIndex) -> QWidget:
        objType = type(index.data(Qt.ItemDataRole.EditRole))
        attr = index.data(Qt.ItemDataRole.DisplayRole)
        if issubtype(objType, bool):
            widget = QCheckBox(parent)
        elif issubtype(objType, str):
            widget = LineEdit(parent)
            completions = DEFAULT_COMPLETIONS.get(objType, {}).get(attr, [])
            if completions:
                completer = QCompleter(parent, completions=completions)
                completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
                widget.setCompleter(completer)
        elif issubtype(objType, int):
            widget = LineEdit(parent)
            widget.setValidator(intValidator())
        elif issubtype(objType, Enum):
            # add enum types to types
            enums = [member for member in objType]
            if len(enums) <= 6:
                widget = ComboBox(parent)
            else:
                widget = CompleterComboBox(parent)
            widget.setAutoFillBackground(True)
        elif issubtype(objType, DictItem):
            widget = DictItemEdit(parent)
        else:
            return super().createEditor(parent, option, index)
        return widget

    def setEditorData(self, editor: QWidget, index: QtCore.QModelIndex) -> None:
        if isinstance(index.data(Qt.ItemDataRole.EditRole), Enum):
            currItem = index.data(Qt.ItemDataRole.EditRole)
            items = [member for member in type(currItem)]
            for item in items:
                editor.addItem(item.name, item)
            editor.model().sort(0, Qt.SortOrder.AscendingOrder)
            # Not setCurrentText(): in an editable box it leaves the first item chosen
            editor.setCurrentIndex(editor.findText(currItem.name))
        elif isinstance(index.data(Qt.ItemDataRole.EditRole), DictItem):
            currItem = index.data(Qt.ItemDataRole.EditRole)
            editor.setCurrentData(currItem)
        else:
            super().setEditorData(editor, index)

    def setModelData(self, editor: QWidget, model: QtCore.QAbstractItemModel,
                     index: QtCore.QModelIndex) -> None:
        current = index.data(Qt.ItemDataRole.EditRole)
        if isinstance(current, Enum):
            row = editor.findText(editor.currentText(), Qt.MatchFlag.MatchFixedString)
            if row < 0:  # typed something else: keep the value
                return
            value = editor.itemData(row)
        elif isinstance(current, DictItem):
            value = editor.currentData()
        elif isoftype(current, int) and not isinstance(current, bool):
            if not editor.text().strip("+-"):  # empty: keep the value
                return
            value = int(editor.text())
        else:  # what Qt's delegate writes: the editor's user property
            value = editor.property(editor.metaObject().userProperty().name())
        if value == current:
            return  # left without a change: no undo step, the file stays unchanged
        model.setData(index, value, Qt.ItemDataRole.EditRole)

    def updateEditorGeometry(self, editor: QWidget, option: 'QStyleOptionViewItem',
                             index: QtCore.QModelIndex) -> None:
        editor.setGeometry(option.rect)
