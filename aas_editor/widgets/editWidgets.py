#  Copyright (C) 2025  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
import ast
import datetime
import decimal
import html
from abc import abstractmethod
from collections import namedtuple
from enum import Enum
from typing import Optional, Type, TypeVar

import dateutil
import pytz
from PyQt6 import QtGui
from PyQt6.QtCore import pyqtSignal, QDate, QDateTime, QTime, QTimeZone, Qt, QTimer
from PyQt6.QtCore import QRegularExpression
from PyQt6.QtGui import QMouseEvent, QRegularExpressionValidator
from PyQt6.QtWidgets import QLineEdit, QComboBox, QWidget, QCompleter, QHBoxLayout, QPlainTextEdit, QPushButton, \
    QFileDialog, QVBoxLayout, QDateEdit, QDateTimeEdit, QCheckBox
from basyx.aas.model.datatypes import Date, from_xsd

from aas_editor.additional.classes import DictItem
from aas_editor.utils.util import inheritors
from aas_editor.utils.util_classes import PreObject
from aas_editor.utils.json_check import FieldRule
from aas_editor.utils.util_type import isoftype, issubtype, getTypeName, getArgs
from aas_editor.widgets.buttons import CloseButton


def intValidator() -> QRegularExpressionValidator:
    """Any size of integer: QIntValidator stops at 32 bits, xs:long does not."""
    return QRegularExpressionValidator(QRegularExpression(r"[+-]?\d*"))


class LineEdit(QLineEdit):
    def __init__(self, parent=None, **kwargs):
        super(LineEdit, self).__init__(parent, **kwargs)
        self.setMaxLength(2**31 - 1)  # by default Qt cuts text at 32767
        self.setToolTip(self.text())
        self.textChanged.connect(self.onTextChanged)

    def onTextChanged(self, text):
        # Text of a file must not become HTML: Qt would load its images
        self.setToolTip(f"<qt>{html.escape(text)}</qt>"
                        if Qt.mightBeRichText(text) else text)


class ComboBox(QComboBox):
    def __init__(self, parent: Optional[QWidget] = ...):
        super(ComboBox, self).__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, e: QtGui.QWheelEvent) -> None:
        if not self.hasFocus():
            e.ignore()
        else:
            super(ComboBox, self).wheelEvent(e)


class CompleterComboBox(ComboBox):
    def __init__(self, parent: Optional[QWidget] = ...):
        super(CompleterComboBox, self).__init__(parent)
        lineEdit = CompleterLineEdit()
        lineEdit.setObjectName("comboLine")
        lineEdit.setStyleSheet("#comboLine{border:0;}")
        self.setLineEdit(lineEdit)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        completer = self.completer()
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)


class CompleterLineEdit(QLineEdit):
    clicked = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = ...) -> None:
        if parent is ...:
            super(CompleterLineEdit, self).__init__()
        else:
            super(CompleterLineEdit, self).__init__(parent)
        self.textEdited.connect(self.onTextEdited)

    def mouseReleaseEvent(self, a0: QMouseEvent) -> None:
        if a0.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            self.completer().setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
            self.callPopup()
            self.selectAll()
        super(CompleterLineEdit, self).mouseReleaseEvent(a0)

    def onTextEdited(self):
        # force to show all items when text is empty
        if not self.text():
            self.completer().setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
            # completion list will be hidden now; we will show it again after a delay
            QTimer.singleShot(100, self.callPopup)
        else:
            self.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)

    def callPopup(self):
        self.completer().setCompletionPrefix("")
        self.completer().complete()


class DictItemEdit(QWidget):
    def __init__(self, parent=None):
        super(DictItemEdit, self).__init__(parent)
        self.layout = QHBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)

        self.keyWidget = LineEdit()
        self.valueWidget = LineEdit()
        self.layout.addWidget(self.keyWidget)
        self.layout.addWidget(self.valueWidget)
        self.setLayout(self.layout)

    def setKeyText(self, text: str):
        self.keyWidget.setText(text)

    def setValueText(self, text: str):
        self.valueWidget.setText(text)

    def setCurrentData(self, data: DictItem):
        self.setKeyText(data.key)
        self.setValueText(data.value)

    def currentData(self) -> DictItem:
        keyData = self.keyWidget.text()
        valueData = self.valueWidget.text()
        return DictItem(keyData, valueData)


class BytesEdit(QWidget):
    MAX_SHOWN = 100_000  # bytes; Qt needs seconds to lay out more as one line

    def __init__(self, parent=None):
        super(BytesEdit, self).__init__(parent)
        self._initLayout()

        self.data: Optional[bytes] = None  # only when too big to show
        self.plainTextEdit = QPlainTextEdit("b''", self)
        plusButton = QPushButton(f"Choose file", self,
                                 toolTip="Choose file",
                                 clicked=self.chooseFile)

        self.layout().addWidget(self.plainTextEdit)
        self.layout().addWidget(plusButton)

    def chooseFile(self):
        file, _ = QFileDialog.getOpenFileName(self, "Choose file")
        if file:
            with open(file, "rb") as f:
                self.setBytes(f.read())

    def _initLayout(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

    def setBytes(self, data: bytes) -> None:
        tooBig = len(data) > self.MAX_SHOWN
        self.data = data if tooBig else None
        self.plainTextEdit.setReadOnly(tooBig)
        self.plainTextEdit.setPlainText(
            f"{len(data)} bytes, too many to show" if tooBig else str(data))

    def getPreObj(self):
        if self.data is not None:
            return PreObject.useExistingObject(self.data)
        text = self.plainTextEdit.toPlainText()
        if not text:
            return PreObject(type(None), (), {})
        try:
            value = ast.literal_eval(text)  # a literal only, never code
        except (ValueError, SyntaxError):
            value = None
        if not isinstance(value, bytes):
            raise ValueError("Value must be of type: b'text'")
        return PreObject.useExistingObject(value)

    def getObj2add(self):
        return self.getPreObj().init()

    def setPlainText(self, text):
        self.plainTextEdit.setPlainText(text)


def withZone(dateTime: datetime.datetime,
             tzinfo: Optional[datetime.tzinfo]) -> datetime.datetime:
    if hasattr(tzinfo, "localize"):  # pytz zones need localize, replace gives LMT
        return tzinfo.localize(dateTime.replace(tzinfo=None))
    return dateTime.replace(tzinfo=tzinfo)


def _zone(data: str | datetime.tzinfo | None) -> Optional[datetime.tzinfo]:
    """Combo box data of a time zone: a pytz name or a fixed tzinfo."""
    return pytz.timezone(data) if isinstance(data, str) else data


class WidgetWithTZinfo(QWidget):
    @abstractmethod
    def __init__(self, parent=None):
        super(WidgetWithTZinfo, self).__init__(parent)
        self._initLayout()

    def _initLayout(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

    def initTZinfoEdit(self):
        self.tzinfoEdit = SpecialInputWidget(datetime.tzinfo)
        self.layout().addWidget(self.tzinfoEdit)


class DurationEdit(QWidget):
    def __init__(self, parent=None, useValidators=True):
        super(DurationEdit, self).__init__(parent)
        self.useValidators = useValidators
        self._initLayout()
        self.initLineEdits()

    def _initLayout(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

    def initLineEdits(self):
        self.yearsEdit = QLineEdit(self)
        self.monthsEdit = QLineEdit(self)
        self.daysEdit = QLineEdit(self)
        self.hoursEdit = QLineEdit(self)
        self.minutesEdit = QLineEdit(self)
        self.secondsEdit = QLineEdit(self)
        self.microsecondsEdit = QLineEdit(self)

        self.yearsEdit.setPlaceholderText("years")
        self.monthsEdit.setPlaceholderText("months")
        self.daysEdit.setPlaceholderText("days")
        self.hoursEdit.setPlaceholderText("hours")
        self.minutesEdit.setPlaceholderText("minutes")
        self.secondsEdit.setPlaceholderText("s")
        self.microsecondsEdit.setPlaceholderText("μs")

        self.lineEdits = (self.yearsEdit, self.monthsEdit, self.daysEdit,
                          self.hoursEdit, self.minutesEdit, self.secondsEdit, self.microsecondsEdit)
        for lineEdit in self.lineEdits:
            self.layout().addWidget(lineEdit)
            if self.useValidators:
                lineEdit.setValidator(intValidator())

    def duration(self) -> dateutil.relativedelta.relativedelta:
        return self.getObj2add()

    def setVal(self, val: dateutil.relativedelta.relativedelta):
        Duration_kwargs = namedtuple("Duration_kwargs", "years months days hours minutes seconds microseconds")
        if isoftype(val, PreObject):
            if val.existingObjUsed:
                val = val.existingObj
            else:
                val = Duration_kwargs(**val.kwargs)
        if isinstance(val, (dateutil.relativedelta.relativedelta, Duration_kwargs)):
            self.yearsEdit.setText(str(val.years))
            self.monthsEdit.setText(str(val.months))
            self.daysEdit.setText(str(val.days))
            self.hoursEdit.setText(str(val.hours))
            self.minutesEdit.setText(str(val.minutes))
            self.secondsEdit.setText(str(val.seconds))
            self.microsecondsEdit.setText(str(val.microseconds))
        else:
            raise TypeError("arg1 must be instance of type dateutil.relativedelta.relativedelta:", type(val))

    def setDuration(self, val: dateutil.relativedelta.relativedelta):
        self.setVal(val)

    def getPreObj(self):
        kwargs = {
            "years": PreObject(int, (self.yearsEdit.text(),), {}) if self.yearsEdit.text() else 0,
            "months": PreObject(int, (self.monthsEdit.text(),), {}) if self.monthsEdit.text() else 0,
            "days": PreObject(int, (self.daysEdit.text(),), {}) if self.daysEdit.text() else 0,
            "hours": PreObject(int, (self.hoursEdit.text(),), {}) if self.hoursEdit.text() else 0,
            "minutes": PreObject(int, (self.minutesEdit.text(),), {}) if self.minutesEdit.text() else 0,
            "seconds": PreObject(int, (self.secondsEdit.text(),), {}) if self.secondsEdit.text() else 0,
            "microseconds": PreObject(int, (self.microsecondsEdit.text(),), {}) if self.microsecondsEdit.text() else 0,
        }
        return PreObject(dateutil.relativedelta.relativedelta, tuple(), kwargs)

    def getObj2add(self):
        return self.getPreObj().init()


# All that Qt's editors can show; by default they start in 1752
DATE_RANGE = (QDate(100, 1, 1), QDate(9999, 12, 31))


class DateEdit(QDateEdit):
    def __init__(self, parent=None):
        super(DateEdit, self).__init__(parent)
        # As set and as shown: an unedited value is returned as it was
        self.original: Optional[datetime.date] = None
        self.shown: Optional[datetime.date] = None
        self.initQDateEdit()

    def initQDateEdit(self):
        self.setKeyboardTracking(False)
        self.setDisplayFormat("dd.MM.yyyy")
        self.setDateRange(*DATE_RANGE)

    def date(self) -> Date:
        date = super().date().toPyDate()
        if date == self.shown:
            date = self.original
        return Date(date.year, date.month, date.day,
                    getattr(self.original, "tzinfo", None))

    def setDate(self, val: datetime.date):
        assert isinstance(val, datetime.date), "val must be instance of type datetime.date"
        super().setDate(val)
        self.original = val
        self.shown = super().date().toPyDate()


class DateTimeEdit(WidgetWithTZinfo):
    def __init__(self, parent=None):
        super(DateTimeEdit, self).__init__(parent)
        # As set and as shown (no microseconds): unedited, it is returned as it was
        self.original: Optional[datetime.datetime] = None
        self.shown: Optional[datetime.datetime] = None
        self.initQDateTimeEdit()
        self.initTZinfoEdit()

    def initQDateTimeEdit(self):
        self.dateTimeEdit = QDateTimeEdit(self)
        self.dateTimeEdit.setKeyboardTracking(False)
        self.dateTimeEdit.setDisplayFormat("dd.MM.yyyy hh:mm:ss.zzz")
        # Wall clock only: local time has no 02:30 on the day summer time starts
        self.dateTimeEdit.setTimeZone(QTimeZone.utc())
        self.dateTimeEdit.setDateRange(*DATE_RANGE)
        self.layout().addWidget(self.dateTimeEdit)

    def dateTime(self) -> datetime.datetime:
        dateTime = self.dateTimeEdit.dateTime().toPyDateTime()
        if dateTime == self.shown:
            dateTime = self.original
        return withZone(dateTime, self.tzinfoEdit.getObj2add())

    def setDateTime(self, val: datetime.datetime):
        assert isinstance(val, datetime.datetime), "val must be instance of type datetime.datetime"
        self.original = val.replace(tzinfo=None)  # wall clock as given
        self.dateTimeEdit.setDateTime(
            QDateTime(QDate(val.date()), QTime(val.time()), QTimeZone.utc()))
        self.shown = self.dateTimeEdit.dateTime().toPyDateTime()
        self.tzinfoEdit.setVal(val.tzinfo)


class TimeEdit(WidgetWithTZinfo):
    def __init__(self, parent=None):
        super(TimeEdit, self).__init__(parent)
        # As set and as shown (no microseconds): unedited, it is returned as it was
        self.original: Optional[datetime.time] = None
        self.shown: Optional[datetime.time] = None
        self.initQTimeEdit()
        self.initTZinfoEdit()

    def initQTimeEdit(self):
        self.timeEdit = QDateTimeEdit(self)
        self.timeEdit.setKeyboardTracking(False)
        self.timeEdit.setDisplayFormat("hh:mm:ss.zzz")
        self.layout().addWidget(self.timeEdit)

    def time(self) -> datetime.time:
        time = self.timeEdit.time().toPyTime()
        if time == self.shown:
            time = self.original
        tzinfo = self.tzinfoEdit.getObj2add()
        if hasattr(tzinfo, "localize"):  # pytz: offset of today, not of the year 1900
            tzinfo = tzinfo.localize(
                datetime.datetime.now().replace(tzinfo=None)
            ).tzinfo
        return time.replace(tzinfo=tzinfo)

    def setTime(self, val: datetime.time):
        assert isinstance(val, datetime.time), "val must be instance of type datetime.time"
        self.original = val.replace(tzinfo=None)
        self.timeEdit.setTime(self.original)
        self.shown = self.timeEdit.time().toPyTime()
        self.tzinfoEdit.setVal(val.tzinfo)


def updateOkButton(widget: QWidget) -> None:
    """The dialog's OK button follows the rule checks of the fields it has."""
    dialog = widget.window()
    if hasattr(dialog, "updateOkButton"):
        dialog.updateOkButton()


class StandardInputWidget(QWidget):
    closeClicked = pyqtSignal()

    types = (bool, str, int, float, decimal.Decimal, Enum, Type)

    def __init__(self, attrType, parent=None, objVal=None, optional=False, useValidators=True, **kwargs):
        super(StandardInputWidget, self).__init__(parent)
        self.rule = None  # schema rule of a text field, see setRule
        self.invalid = False
        self.objType = attrType
        self.optional = optional
        self.useValidators = useValidators
        self.widget = self._initWidget(**kwargs)
        self.setVal(objVal)
        self.setupLayout()

    def setupLayout(self):
        widgetLayout = QHBoxLayout(self)
        widgetLayout.setContentsMargins(1, 1, 1, 1)
        widgetLayout.addWidget(self.widget)
        self.setLayout(widgetLayout)

    def setRule(self, rule: FieldRule) -> None:
        """Check the text while typing: red frame and message; the dialog's OK
        button stays disabled while a field is invalid."""
        self.rule = rule
        self.widget.textChanged.connect(self._checkRule)
        self._checkRule()

    def _checkRule(self) -> None:
        message = self.rule.check(self.widget.text())
        self.invalid = message is not None
        self.widget.setStyleSheet("border: 1px solid #e74c3c;" if self.invalid else "")
        self.widget.setToolTip(message if self.invalid else self.rule.description)
        updateOkButton(self)

    def setClosable(self, closable=True):
        if closable:
            # Add close btn next to widget
            self.closeBtn = CloseButton(self)
            self.closeBtn.clicked.connect(lambda x: self.closeClicked.emit())
            self.layout().insertWidget(0, self.closeBtn)

    def _initWidget(self, **kwargs):
        if issubtype(self.objType, bool):
            widget = QCheckBox(self)
        elif issubtype(self.objType, str):
            widget = LineEdit(self)
            if kwargs.get("completions"):
                completer = QCompleter(kwargs["completions"], self)
                completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
                widget.setCompleter(completer)
        elif issubtype(self.objType, int):
            widget = LineEdit(self)
            if self.useValidators:
                widget.setValidator(intValidator())
        elif issubtype(self.objType, (float, decimal.Decimal)):
            widget = LineEdit(self)
        elif issubtype(self.objType, (Enum, Type)):
            if issubtype(self.objType, Enum):
                # add enum types to types
                types = [member for member in self.objType]
            else:  # Type
                union = getArgs(self.objType)[0]
                if type(union) == TypeVar:
                    # add Type inheritors to types
                    baseType = union.__bound__
                    types = inheritors(baseType)
                else:
                    # add Union Type attrs to types
                    types = getArgs(union)

            widget = ComboBox(self) if len(types) <= 6 else CompleterComboBox(self)

            for typ in types:
                widget.addItem(getTypeName(typ), typ)
            widget.model().sort(0, Qt.SortOrder.AscendingOrder)

            if widget.count():
                widget.setCurrentIndex(0)
        else:
            raise TypeError(f"Unsupported type: {self.objType}")

        return widget

    def getPreObj(self):
        if issubtype(self.objType, bool):
            return PreObject(self.objType, (self.widget.isChecked(),), {})
        elif issubtype(self.objType, decimal.Decimal):
            # Decimal's own error does not name the text
            return PreObject.useExistingObject(
                from_xsd(self.widget.text(), decimal.Decimal))
        elif issubtype(self.objType, (str, int, float)):
            return PreObject(self.objType, (self.widget.text(),), {})
        elif issubtype(self.objType, Enum):
            return PreObject(self.objType, (self.widget.currentData(),), {})
        elif issubtype(self.objType, Type):
            return PreObject.useExistingObject(self.widget.currentData())

    def getObj2add(self):
        return self.getPreObj().init()

    def setVal(self, val):
        if isoftype(val, PreObject):
            if val.existingObjUsed:
                val = val.existingObj
            else:
                val = val.args[0]

        if issubtype(self.objType, bool) and isoftype(val, bool):
            self.widget.setChecked(bool(val))
        elif issubtype(self.objType, (str, int, float)) and isoftype(val, (str, int, float)):
            self.widget.setText(str(val))
        elif issubtype(self.objType, decimal.Decimal) and isoftype(val, (decimal.Decimal, int, float)):
            self.widget.setText(str(val))
        elif issubtype(self.objType, (Enum, Type)):
            index = self.widget.findData(val)
            if index >= 0:
                self.widget.setCurrentIndex(index)


class SpecialInputWidget(StandardInputWidget):
    types = (dateutil.relativedelta.relativedelta,
             datetime.time, datetime.date, datetime.datetime, datetime.tzinfo,
             bytes, bytearray)

    def _initWidget(self, **kwargs):
        if issubtype(self.objType, datetime.tzinfo):
            timezones = pytz.all_timezones
            widget = CompleterComboBox(self)
            widget.addItem("None", None)
            for timezone in timezones:
                widget.addItem(timezone, timezone)
        elif issubtype(self.objType, datetime.datetime):
            widget = DateTimeEdit(self)
        elif issubtype(self.objType, datetime.date):
            widget = DateEdit(self)
        elif issubtype(self.objType, datetime.time):
            widget = TimeEdit(self)
        elif issubtype(self.objType, dateutil.relativedelta.relativedelta):
            widget = DurationEdit(self, useValidators=self.useValidators)
        elif issubtype(self.objType, (bytes, bytearray)):
            widget = BytesEdit(self)
        else:
            raise TypeError(f"Unsupported type: {self.objType}")
        return widget

    def getPreObj(self):
        if issubtype(self.objType, datetime.tzinfo):
            return PreObject.useExistingObject(_zone(self.widget.currentData()))
        elif issubtype(self.objType, datetime.datetime):
            return PreObject.useExistingObject(self.widget.dateTime())
        elif issubtype(self.objType, datetime.date):
            return PreObject.useExistingObject(self.widget.date())
        elif issubtype(self.objType, datetime.time):
            return PreObject.useExistingObject(self.widget.time())
        elif issubtype(self.objType, (dateutil.relativedelta.relativedelta, bytes, bytearray)):
            return self.widget.getPreObj()

    def getObj2add(self):
        """Return resulting obj due to user input data"""
        if issubtype(self.objType, datetime.tzinfo):
            obj = _zone(self.widget.currentData())
        elif issubtype(self.objType, datetime.datetime):
            obj = self.widget.dateTime()
        elif issubtype(self.objType, datetime.date):
            obj = self.widget.date()
        elif issubtype(self.objType, datetime.time):
            obj = self.widget.time()
        elif issubtype(self.objType, (dateutil.relativedelta.relativedelta, bytes, bytearray)):
            obj = self.widget.getObj2add()
            if obj is not None and issubtype(self.objType, bytearray):
                obj = self.objType(obj)  # Base64Binary or HexBinary
        else:
            raise TypeError(f"Unsupported type: {self.objType}")
        return obj

    def setVal(self, val):
        if isoftype(val, PreObject):
            if issubtype(self.objType, bytes) and issubtype(val.objType, bytes):
                self.widget.setPlainText(val.args[0])
                # TODO: impement for date types
        elif val is not None:
            if issubtype(self.objType, datetime.datetime) and isoftype(val, datetime.datetime):
                self.widget.setDateTime(val)
            elif issubtype(self.objType, datetime.date) and isoftype(val, datetime.date):
                self.widget.setDate(val)
            elif issubtype(self.objType, datetime.time) and isoftype(val, datetime.time):
                self.widget.setTime(val)
            elif issubtype(self.objType, datetime.tzinfo) and isoftype(val, datetime.tzinfo):
                index = self.widget.findData(getattr(val, "zone", str(val)))
                if index < 0:  # a fixed offset such as +02:00
                    self.widget.addItem(str(val), val)
                    index = self.widget.count() - 1
                self.widget.setCurrentIndex(index)
            elif issubtype(self.objType, dateutil.relativedelta.relativedelta) \
                    and isoftype(val, dateutil.relativedelta.relativedelta):
                self.widget.setDuration(val)
            elif issubtype(self.objType, (bytes, bytearray)) \
                    and isoftype(val, (bytes, bytearray)):
                self.widget.setBytes(bytes(val))
