#  Copyright (C) 2025  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
import logging
import copy
from enum import unique, Enum
from inspect import isabstract
from typing import Any, List, Dict, Optional, Union, Iterable

from PyQt6.QtCore import pyqtSignal, Qt, QTimer
from PyQt6.QtWidgets import QGroupBox, QFormLayout, QWidget, QPushButton, QDialog, \
    QLineEdit
from basyx.aas.model import LangStringSet, Referable, ModelReference
from basyx.aas.model.datatypes import String

import aas_editor.widgets as widgets
import aas_editor.widgets.buttons
from aas_editor.additional.classes import typedDictItem
from aas_editor.widgets.widgetUtil import InputWidgetUtil
from aas_editor.settings import DEFAULT_COMPLETIONS, DEFAULTS, OBJECT_ROLE
from aas_editor.utils.util import getReqParams4init, getParamsAndTypehints4init, getDefaultVal, delAASParent

from aas_editor.utils.util_classes import ClassesInfo, PreObject
from aas_editor.utils.util_type import isOptional, issubtype, getTypeName, typeHintToType, isoftype, isIterable, isIterableType, getArgs
from aas_editor.utils.util import isValOk4Typehint, toValueType
from aas_editor.widgets.editWidgets import StandardInputWidget, updateOkButton
from aas_editor.utils.json_check import fieldRule
from aas_editor.widgets.messsageBoxes import ErrorMessageBox


@unique
class GroupBoxType(Enum):
    SIMPLE = 0
    CLOSABLE = 1


class GroupBox(QGroupBox):
    """Groupbox which also can be closable groupbox"""
    closeClicked = pyqtSignal()

    def __init__(self, objTypeHint, parent=None, title="", paramsToHide: dict = None, rmDefParams=True,
                 objVal=None, paramsToAttrs=None, optional=False, **kwargs):
        super().__init__(parent)
        if title:
            self.setTitle(title)

        self.objTypeHint = objTypeHint
        self.paramsToHide = paramsToHide if paramsToHide else ClassesInfo.defaultParamsToHide(objTypeHint)
        self.paramsToAttrs = paramsToAttrs if paramsToAttrs else ClassesInfo.paramsToAttrs(objTypeHint)
        self.rmDefParams = rmDefParams
        self.objVal = objVal
        self.optional = optional

        self.setAlignment(Qt.AlignmentFlag.AlignLeft)
        # Not the macOS default, which keeps fields narrow and cuts texts off
        self.setLayout(QFormLayout(
            self, fieldGrowthPolicy=QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow))
        self.type = GroupBoxType.SIMPLE
        self.toggled.connect(lambda x: self.closeClicked.emit())

    def layout(self) -> QFormLayout:
        return super().layout()

    def setClosable(self, b: bool) -> None:
        self.type = GroupBoxType.CLOSABLE if b else GroupBoxType.SIMPLE
        self.setCheckable(b)

    def setVal(self, val):
        pass

    def adjustSize(self) -> None:
        oldSize = self.size()
        super(GroupBox, self).adjustSize()
        newSize = self.size()
        if oldSize != newSize:
            window = self.window()
            # Timer owned by the window: gone with it, so no call on a closed dialog
            timer = QTimer(window, singleShot=True, interval=0)
            timer.timeout.connect(window.adjustSize)
            timer.timeout.connect(timer.deleteLater)
            timer.start()
        newSize = self.size()
        if newSize.width() < oldSize.width():
            self.resize(oldSize.width(), newSize.height())


class ObjGroupBox(GroupBox):
    def __init__(self, objTypeHint, parent=None, paramsToHide: dict = None, objVal=None, paramsToAttrs: dict = None,
                 **kwargs):
        super().__init__(objTypeHint, objVal=objVal, parent=parent, paramsToHide=paramsToHide,
                         paramsToAttrs=paramsToAttrs, **kwargs)

        self.inputWidgets: List[QWidget] = []
        self.paramWidgets: Dict[str, QWidget] = {}
        # Of each field that follows value_type: the value it was made from and
        # what it showed then. Left untouched, it gives that value to the next type
        self._sources: Dict[str, tuple[Any, Any]] = {}

        reqInitParamsTypehints = getReqParams4init(self.objTypeHint, self.rmDefParams, self.paramsToHide,
                                                   delOptional=False)
        self.defaultParams =  tuple(getParamsAndTypehints4init(self.objTypeHint)[1].keys())

        sortedReqInitParamsTypehints = sorted(reqInitParamsTypehints.items(),
                                              key=lambda x: int(x[0] in self.defaultParams))
        self.reqParamsDict = dict(sortedReqInitParamsTypehints)
        self.kwargs = kwargs.copy() if kwargs else {}
        self.initLayout()

    def initLayout(self):
        if self.reqParamsDict:
            for param in self.reqParamsDict:
                self.kwargs["completions"] = DEFAULT_COMPLETIONS.get(self.objTypeHint, {}).get(param, [])
                val = self.getVal4param(param)
                widget = self.getInitialInputWidget(param, val, **self.kwargs)
                self.insertInputWidget(widget, param)

    def getVal4param(self, param):
        attr = self.paramsToAttrs.get(param, param)
        if hasattr(self.objVal, attr):
            val = getattr(self.objVal, attr)
        else:
            val = DEFAULTS.get(self.objTypeHint, {}).get(param, getDefaultVal(self.objTypeHint, param, None))
        return val

    def getInitialInputWidget(self, param: str, val, **kwargs) -> QWidget:
        paramTypeHint = self.reqParamsDict[param]
        if isOptional(paramTypeHint):
            if val is None or \
                    (isinstance(val, PreObject) and
                     val.existingObjUsed and
                     val.existingObj is None):
                return self.getCreatePushBtn(param)
        return self.getInputWidget(param, val, **kwargs)

    def getInputWidget(self, param: str, val, **kwargs) -> QWidget:
        paramTypeHint = self.reqParamsDict[param]
        logging.debug(f"Getting widget for param: {param} of type: {paramTypeHint}")
        source = val
        if self._followsValueType(param):
            valueType = self._valueType()
            paramTypeHint = Optional[valueType]
            try:
                val = toValueType(val, valueType)
            except (ValueError, TypeError):
                val = None
        widget = InputWidgetUtil.getInputWidget(paramTypeHint, objVal=val, **kwargs)
        self.paramWidgets[param] = widget
        if self._followsValueType(param):
            self._sources[param] = source, self._shown(widget)
        elif param == "value_type":
            widget.widget.currentIndexChanged.connect(self._onValueTypeChanged)
        if isinstance(widget, StandardInputWidget) and issubtype(widget.objType, str):
            rule = fieldRule(getattr(self.objTypeHint, "__name__", ""), param)
            if rule is not None:
                widget.setRule(rule)

        if widget.optional and isinstance(widget, (GroupBox, StandardInputWidget)):
            widget.setClosable(True)
            widget.closeClicked.connect(self.replaceOptionalParamWidgetWithCreateBtn)
        return widget

    def _followsValueType(self, param: str) -> bool:
        return param in ("value", "min", "max") and "value_type" in self.reqParamsDict

    def _valueType(self) -> type:
        widget = self.paramWidgets.get("value_type")
        return widget.widget.currentData() if widget else String  # AAS default

    @staticmethod
    def _shown(widget: QWidget) -> Any:
        """The text of a text field, even if it is no valid value; else the value."""
        field = getattr(widget, "widget", None)
        if isinstance(field, QLineEdit):
            return field.text()
        try:
            return widget.getObj2add()
        except (ValueError, TypeError):
            return None

    def _onValueTypeChanged(self) -> None:
        """Give value, min and max the field of the new type."""
        if self._valueType() is None:  # no type is chosen while one is typed
            return
        for param in [p for p in self.paramWidgets if self._followsValueType(p)]:
            old = self.paramWidgets[param]
            source, shownAtFirst = self._sources[param]
            shown = self._shown(old)
            if shown != shownAtFirst:
                source = shown
            row = self.findWidgetRow(old)
            self.delInputWidget(old)
            self.insertInputWidget(
                self.getInputWidget(param, source, **self.kwargs), param, row)

    def insertInputWidget(self, widget: QWidget, param: str, row: int = -1):
        title = self.getWidgetTitle(param)
        self.layout().insertRow(row, title, widget)
        self.inputWidgets.append(widget)
        self.adjustSize()

    def getWidgetTitle(self, param: str):
        title = param.strip("_")
        if param not in self.defaultParams:
            title = f"{title}*"
        return title

    def getPreObj(self):
        # Optional but without a default in the constructor: not created is None
        kwargs = {param: None for param in self.reqParamsDict
                  if param not in self.defaultParams}
        for param, widget in self.paramWidgets.items():
            kwargs[param] = widget.getPreObj()
        for param, value in self.paramsToHide.items():
            value = delAASParent(value)
            kwargs[param] = value
        return PreObject(self.objTypeHint, (), kwargs)

    def getObj2add(self):
        """Return resulting obj due to user input data"""
        return self.getPreObj().init()

    def delInputWidget(self, widget: QWidget):
        self.inputWidgets.remove(widget)
        for paramName, paramWidget in self.paramWidgets.items():
            if widget is paramWidget:
                self.paramWidgets.pop(paramName)
                break
        self.layout().removeRow(widget)
        self.adjustSize()
        updateOkButton(self)

    def replaceOptionalParamWidgetWithCreateBtn(self):
        widget = self.sender()
        widgetRow = self.findWidgetRow(widget)

        widgets = list(self.paramWidgets.values())
        if widgetRow is not None and widget in widgets:
            params = list(self.paramWidgets.keys())
            paramName = params[widgets.index(widget)]
            btn = self.getCreatePushBtn(paramName)
            self.layout().insertRow(widgetRow, self.getWidgetTitle(paramName), btn)
            self.delInputWidget(widget)
        self.layout().update()

    def findWidgetRow(self, widget: QWidget):
        layout: QFormLayout = self.layout()
        for row in range(layout.rowCount()):
            item = layout.itemAt(row, QFormLayout.ItemRole.FieldRole)
            if widget == item.widget():
                return row
        return None

    def getCreatePushBtn(self, paramName: str):
        btn = widgets.buttons.CreateOptionalParamBtn("Create", paramName=paramName,
                                                     parent=self, clicked=self.addWidget4optionalParam)
        return btn

    def addWidget4optionalParam(self):
        layout: QFormLayout = self.layout()
        for row in range(layout.rowCount()):
            try:
                item = layout.itemAt(row, QFormLayout.ItemRole.FieldRole)
                if self.sender() == item.widget():
                    createBtn: widgets.buttons.CreateOptionalParamBtn = item.widget()
                    kwargs = copy.copy(self.kwargs)
                    kwargs.update({"optional": True})
                    widget = self.getInputWidget(createBtn.paramName, val=None, **kwargs)
                    layout.removeRow(row)
                    self.insertInputWidget(widget, createBtn.paramName, row)
                    if self._followsValueType(createBtn.paramName) \
                            and "value_type" not in self.paramWidgets:
                        self._createValueType()
                    break
            except Exception as e:
                ErrorMessageBox.withTraceback(self, str(e)).exec()

    def _createValueType(self) -> None:
        """basyx takes a value only together with its type."""
        btn = next(btn for btn in self.findChildren(widgets.buttons.CreateOptionalParamBtn)
                   if btn.paramName == "value_type")
        row = self.findWidgetRow(btn)
        widget = self.getInputWidget("value_type", String, **self.kwargs)
        self.layout().removeRow(row)
        self.insertInputWidget(widget, "value_type", row)

    def setVal(self, val):
        if val and isValOk4Typehint(val, self.objTypeHint):
            self.objVal = val
            for widget in reversed(self.inputWidgets):
                self.delInputWidget(widget)
            self.initLayout()
        else:
            logging.debug(
                f"Value does not fit to req obj type {type(val)} {self.objTypeHint}"
            )


class SingleWidgetGroupBox(GroupBox):
    def __init__(self, widget: Union[widgets.editWidgets.StandardInputWidget, widgets.editWidgets.SpecialInputWidget], parent=None):
        super(SingleWidgetGroupBox, self).__init__(widget.objType, parent)
        self.inputWidget = widget
        self.layout().addWidget(widget)

    def getPreObj(self):
        return self.inputWidget.getPreObj()

    def getObj2add(self):
        """Return resulting obj due to user input data"""
        return self.getPreObj().init()

    def setVal(self, val):
        self.inputWidget.setVal(val)


class IterableGroupBox(GroupBox):
    def __init__(self, objTypeHint, **kwargs):
        super().__init__(objTypeHint, **kwargs)
        self.argTypes = list(getArgs(self.objTypeHint))
        self.kwargs = kwargs.copy() if kwargs else {}
        plusButton = QPushButton(f"Add Item", self,
                                 toolTip="Add item",
                                 clicked=lambda: self._addInputWidget())
        self.layout().addRow(plusButton)
        self.inputWidgets = []
        self.setVal(self.objVal)

    def _getItemType(self):
        if ... in self.argTypes:
            self.argTypes.remove(...)

        if not issubtype(self.objTypeHint, dict):
            if len(self.argTypes) == 1:
                argType = self.argTypes[0]
            else:
                raise TypeError(f"expected 1 argument, got {len(self.argTypes)}", self.argTypes)
        else:  # if parentType = dict
            if len(self.argTypes) == 2:
                argType = typedDictItem(*self.argTypes)
            else:
                raise TypeError(f"expected 2 arguments, got {len(self.argTypes)}", self.argTypes)
        return argType

    def _addInputWidget(self, objVal=None):
        itemType = self._getItemType()

        self.kwargs.update({
            "title": f"{getTypeName(itemType)} {len(self.inputWidgets) + 1}",
            "rmDefParams": self.rmDefParams,
            "objVal": objVal
        })
        widget = InputWidgetUtil.getInputWidget(itemType, **self.kwargs)
        if not isinstance(widget, GroupBox):
            widget = SingleWidgetGroupBox(widget)
        widget.setClosable(True)
        widget.setFlat(True)
        widget.toggled.connect(lambda: self.delInputWidget(widget))
        self.inputWidgets.append(widget)
        self.layout().insertRow(self.layout().rowCount() - 1, widget)
        self.adjustSize()

    def delInputWidget(self, widget: QWidget):
        self.layout().takeRow(widget)  # removeWidget would leave an empty row
        widget.close()
        self.inputWidgets.remove(widget)
        for i, widget in enumerate(self.inputWidgets):
            res: str = widget.title().rstrip("0123456789")
            widget.setTitle(f"{res}{i + 1}")
        self.adjustSize()
        self.window().adjustSize()
        updateOkButton(self)

    def getPreObj(self):
        listObj = []
        for widget in self.inputWidgets:
            listObj.append(widget.getPreObj())
        typ = typeHintToType(self.objTypeHint)
        if typ is dict:  # it would keep only the last value of a key
            keys = [item.init().key for item in listObj]
            for key in keys:
                if keys.count(key) > 1:
                    raise ValueError(f"Key is given more than once: '{key}'")
        return PreObject(typ, (listObj,), {})

    def getObj2add(self):
        """Return resulting obj due to user input data"""
        return self.getPreObj().init()

    def setVal(self, val):
        if isinstance(val, dict):
            item = self._getItemType()
            val = [item(key, value) for key, value in val.items()]
        elif isoftype(val, PreObject) and issubtype(val.objType, dict):
            item = self._getItemType()
            val = [
                item(entry[0], entry[1]) for entry in val.args
            ]  # FIXME: look how PreObjects for dicts are created
        elif isoftype(val, PreObject) and issubtype(val.objType, LangStringSet):
            item = self._getItemType()
            val = [
                item(entry[0], entry[1]) for entry in val.args[0].args[0]
            ]  # FIXME: look how PreObjects for dicts are created

        if val and \
                (isIterable(val) or
                 (isoftype(val, PreObject) and isIterableType(val.objType))):
            for widget in reversed(self.inputWidgets):
                self.delInputWidget(widget)
            self.objVal = val
            for val in self.objVal:
                self._addInputWidget(val)
        else:
            logging.debug("Value is not iterable")
            for widget in reversed(self.inputWidgets):
                self.delInputWidget(widget)


class LangStringSetGroupBox(IterableGroupBox):
    def __init__(self, objTypeHint, **kwargs):
        self.langStringTypeHint = objTypeHint
        objTypeHint = Dict[str, str]
        super().__init__(objTypeHint, **kwargs)

    def getPreObj(self):
        preObjDict = super().getPreObj()
        return PreObject(self.langStringTypeHint, (preObjDict,), {})

    def setVal(self, val):
        if isinstance(val, LangStringSet):
            super().setVal(copy.copy(val._dict))
        else:
            super().setVal(val)


class TypeOptionObjGroupBox(GroupBox):
    """GroupBox with option to choose widget for which type will be generated"""

    def __init__(self, objTypes: Iterable, defType=str, **kwargs):
        objTypes = list(objTypes)
        super(TypeOptionObjGroupBox, self).__init__(objTypes[0], **kwargs)

        self.objTypes = objTypes
        # remove abstract types
        for typ in list(self.objTypes):
            if isabstract(typ):
                self.objTypes.remove(typ)

        self.initTypeComboBox(defType=defType)
        currObjType = self.typeComboBox.currentData()

        kwargs["parent"] = self
        kwargs["title"] = ""
        self.widget = QWidget()
        self.replaceGroupBoxWidget(currObjType, **kwargs)
        self.layout().addRow(self.widget)

        # change input widget for new type if type in combobox changed
        self.typeComboBox.currentIndexChanged.connect(
            lambda i: self.replaceGroupBoxWidget(self.typeComboBox.itemData(i), **kwargs))

    def initTypeComboBox(self, defType=str):
        """Init func for ComboBox where desired Type of input data will be chosen"""
        self.typeComboBox = widgets.editWidgets.CompleterComboBox(self)
        for typ in self.objTypes:
            self.typeComboBox.addItem(getTypeName(typ), typ)
            self.typeComboBox.model().sort(0, Qt.SortOrder.AscendingOrder)
        if self.objVal is not None:  # 0, False and "" are values too
            objValType = self.objVal.objType if isoftype(self.objVal, PreObject) else type(self.objVal)
            self.typeComboBox.setCurrentIndex(self.typeComboBox.findData(objValType))
        elif defType is not None and defType in self.objTypes:
            index = self.typeComboBox.findText(getTypeName(defType), Qt.MatchFlag.MatchExactly)
            if index > -1:
                self.typeComboBox.setCurrentIndex(index)
        else:
            self.typeComboBox.setCurrentIndex(0)
        self.layout().addRow(self.typeComboBox)

    def replaceGroupBoxWidget(self, objType, **kwargs):
        """Changes input GroupBox due to objType structure"""
        kwargs["objVal"] = self.objVal
        kwargs["paramsToHide"] = {}
        kwargs["paramsToAttrs"] = {}
        newWidget = InputWidgetUtil.getInputWidget(objType, includeInheritedTyps=False, **kwargs)
        self.layout().replaceWidget(self.widget, newWidget)
        self.widget.close()
        newWidget.showMinimized()
        self.widget = newWidget
        if isinstance(self.widget, QGroupBox):
            self.widget.setFlat(True)
        if isinstance(self.widget, (ObjGroupBox, IterableGroupBox)) and not self.widget.inputWidgets:
            self.widget.hide()
        self.adjustSize()
        updateOkButton(self)

    def getPreObj(self):
        return self.widget.getPreObj()

    def getObj2add(self):
        """Return resulting obj due to user input data"""
        return self.widget.getObj2add()


class ModelReferenceGroupBox(ObjGroupBox):
    # use CHOOSE_FRM_VIEW if no chooseFrmView is given
    # can be changed outside of class
    CHOOSE_FRM_VIEW = None

    def __init__(self, objTypeHint, chooseFrmView=None, **kwargs):
        super(ModelReferenceGroupBox, self).__init__(objTypeHint, **kwargs)
        self.chooseFrmView: 'TreeView' = chooseFrmView if chooseFrmView else self.CHOOSE_FRM_VIEW
        if self.chooseFrmView:
            plusButton = QPushButton(f"Choose from local", self,
                                     toolTip="Choose element for reference",
                                     clicked=self.chooseFromLocal)
            self.layout().addRow(plusButton)

    def chooseFromLocal(self):
        from aas_editor.treeviews.treeview_pack import PackTreeView
        from aas_editor.dialogs import ChooseItemDialog

        tree = PackTreeView(editEnabled=False)
        sourceModel = self.chooseFrmView.sourceModel()
        tree.setModel(sourceModel)

        dialog = ChooseItemDialog(
            view=tree, parent=self, title="Choose item for reference",
            validator=lambda chosenIndex: isinstance(chosenIndex.data(OBJECT_ROLE), Referable))

        if dialog.exec() == QDialog.DialogCode.Accepted:
            logging.debug("Item adding accepted")
            item = dialog.getChosenItem()
            referable = item.data(OBJECT_ROLE)
            reference = ModelReference.from_referable(referable)
            self.setVal(reference)
        else:
            logging.debug("Item adding cancelled")
        dialog.deleteLater()


class OptionGroupBox(QGroupBox):
    def currOption(self):
        pass

    def chosenOption(self):
        pass

    def applyChosenOption(self):
        pass
