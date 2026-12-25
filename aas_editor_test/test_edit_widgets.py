"""Value editors give back what they were given, or what the user typed."""
# QtWebEngineWidgets must be imported before the QApplication exists (qapp)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
import datetime
import decimal

import dateutil.relativedelta as rd
import pytest
import pytz
from basyx.aas.model import datatypes as dt


@pytest.fixture
def widgets(qapp):
    from aas_editor.widgets import editWidgets

    return editWidgets


def test_duration_roundtrip(widgets) -> None:
    value = rd.relativedelta(days=3, hours=2)
    assert widgets.SpecialInputWidget(dt.Duration, objVal=value).getObj2add() == value


@pytest.mark.parametrize(
    "value",
    [
        datetime.datetime(2024, 6, 1, 12, 0, tzinfo=datetime.timezone.utc),
        datetime.datetime(
            2024, 6, 1, 12, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=2))
        ),
        pytz.timezone("Europe/Berlin").localize(datetime.datetime(2024, 6, 1, 12, 0)),
    ],
)
def test_datetime_keeps_timezone(widgets, value) -> None:
    out = widgets.SpecialInputWidget(dt.DateTime, objVal=value).getObj2add()
    assert out == value and out.utcoffset() == value.utcoffset()


def test_chosen_zone_gives_its_real_offset(widgets) -> None:
    edit = widgets.SpecialInputWidget(
        dt.DateTime, objVal=datetime.datetime(2024, 6, 1, 12, 0)
    )
    zones = edit.widget.tzinfoEdit.widget
    zones.setCurrentIndex(zones.findData("Europe/Berlin"))
    assert edit.getObj2add().utcoffset() == datetime.timedelta(hours=2)


def test_decimal_keeps_precision(widgets) -> None:
    value = decimal.Decimal("12345678901234567890.123456789")
    assert widgets.StandardInputWidget(dt.Decimal, objVal=value).getObj2add() == value


def test_long_beyond_32_bits_is_accepted(widgets) -> None:
    edit = widgets.StandardInputWidget(dt.Long, objVal=dt.Long(5000000000))
    assert edit.widget.hasAcceptableInput()
    assert edit.getObj2add() == 5000000000


def test_bytes_are_not_evaluated_as_code(widgets) -> None:
    edit = widgets.SpecialInputWidget(bytes)
    edit.widget.plainTextEdit.setPlainText(
        "b'' + bytes(str(__import__('os').getpid()), 'ascii') + b''"
    )
    with pytest.raises(ValueError):
        edit.getObj2add()
    edit.widget.plainTextEdit.setPlainText("b'\\x00ab'")
    assert edit.getObj2add() == b"\x00ab"


class TestCellEditor:
    @pytest.fixture
    def cell(self, qapp):
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QStandardItem, QStandardItemModel
        from PyQt6.QtWidgets import QStyleOptionViewItem, QTreeView

        from aas_editor.delegates import EditDelegate

        def make(value):
            model = QStandardItemModel()
            item = QStandardItem()
            item.setData(value, Qt.ItemDataRole.EditRole)
            model.appendRow(item)
            view = QTreeView()
            view.setModel(model)
            delegate = EditDelegate(view)
            index = model.index(0, 0)
            editor = delegate.createEditor(
                view.viewport(), QStyleOptionViewItem(), index
            )
            delegate.setEditorData(editor, index)
            return view, delegate, editor, index
        return make

    def test_bool_cell(self, cell) -> None:
        from PyQt6.QtCore import Qt

        view, delegate, editor, index = cell(True)
        editor.setChecked(False)
        delegate.setModelData(editor, index.model(), index)
        assert index.data(Qt.ItemDataRole.EditRole) is False

    def test_empty_int_cell_keeps_value(self, cell) -> None:
        from PyQt6.QtCore import Qt

        view, delegate, editor, index = cell(5)
        editor.setText("")
        delegate.setModelData(editor, index.model(), index)
        assert index.data(Qt.ItemDataRole.EditRole) == 5

    def test_big_int_cell(self, cell) -> None:
        from PyQt6.QtCore import Qt

        view, delegate, editor, index = cell(5)
        editor.setText("5000000000")
        assert editor.hasAcceptableInput()
        delegate.setModelData(editor, index.model(), index)
        assert index.data(Qt.ItemDataRole.EditRole) == 5000000000


class TestLanguageStrings:
    def value(self):
        from basyx.aas import model

        return model.MultiLanguageTextType({"en": "hello", "de": "hallo"})

    def test_dialog_roundtrip(self, qapp) -> None:
        from basyx.aas import model

        from aas_editor.widgets.widgetUtil import InputWidgetUtil

        widget = InputWidgetUtil.getInputWidget(
            model.MultiLanguageTextType, objVal=self.value()
        )
        assert dict(widget.getObj2add()) == {"en": "hello", "de": "hallo"}

    def test_dialog_works_after_untyped_dict_item_dialog(self, qapp) -> None:
        from basyx.aas import model

        from aas_editor.additional.classes import DictItem
        from aas_editor.utils.util import getReqParams4init
        from aas_editor.widgets.widgetUtil import InputWidgetUtil

        from aas_editor.utils import util

        util._paramsAndTypehints4init.cache_clear()  # as on a fresh start
        getReqParams4init(DictItem, rmDefParams=True)  # as pasting a DictItem does
        widget = InputWidgetUtil.getInputWidget(
            model.MultiLanguageTextType, objVal=self.value()
        )
        assert dict(widget.getObj2add()) == {"en": "hello", "de": "hallo"}

    def test_language_row_has_typed_typehint(self, qapp) -> None:
        from basyx.aas import model

        from aas_editor.utils.util import (
            getIterItemTypeHint,
            getParamsAndTypehints4init,
        )

        rowType = getIterItemTypeHint(model.MultiLanguageTextType)
        assert getParamsAndTypehints4init(rowType, withDefaults=False) == {
            "key": str,
            "value": str,
        }


def acceptedDialog(typeHint, obj):
    """What the edit dialog gives back when it is accepted without a change."""
    from aas_editor.dialogs import EditObjDialog

    dialog = EditObjDialog(typeHint, None, objVal=obj, rmDefParams=False)
    dialog.accept()
    return dialog.getObj2add()


@pytest.mark.parametrize(
    "valueType, value",
    [
        (dt.Int, 0),
        (dt.Integer, 0),
        (dt.Double, 0.0),
        (dt.Decimal, decimal.Decimal(0)),
        (dt.Boolean, False),
        (dt.Duration, rd.relativedelta()),
        (dt.String, ""),
        (dt.AnyURI, dt.AnyURI("")),
    ],
)
def test_dialog_keeps_zero_and_empty_values(qapp, valueType, value) -> None:
    from basyx.aas import model

    from aas_editor.utils.util import getAttrTypeHint

    prop = model.Property("p", valueType, value)
    assert acceptedDialog(model.Property, prop).value == value
    # The value alone, as "Edit" on its row: another type would change value_type
    out = acceptedDialog(getAttrTypeHint(model.Property, "value"), prop.value)
    assert type(out) is type(prop.value) and out == value


@pytest.mark.parametrize("valueType", [dt.Base64Binary, dt.HexBinary])
@pytest.mark.parametrize("data", [b"ab\x00\xff'\"", b""])
def test_dialog_keeps_binary_values(qapp, valueType, data) -> None:
    from basyx.aas import model

    from aas_editor.utils.util import getAttrTypeHint

    prop = model.Property("p", valueType, valueType(data))
    assert acceptedDialog(model.Property, prop).value == data
    out = acceptedDialog(getAttrTypeHint(model.Property, "value"), prop.value)
    assert type(out) is valueType and out == data


UTC = datetime.timezone.utc
PLUS_2 = datetime.timezone(datetime.timedelta(hours=2))


@pytest.mark.parametrize(
    "valueType, value",
    [
        (dt.Date, dt.Date(2020, 1, 2, PLUS_2)),
        (dt.Date, dt.Date(2020, 1, 2, UTC)),
        (dt.Date, dt.Date(1500, 1, 1)),
        (dt.Date, dt.Date(1, 1, 1)),
        (dt.DateTime, datetime.datetime(2020, 1, 2, 3, 4, 5, 123456, UTC)),
        (dt.DateTime, datetime.datetime(1500, 1, 1)),
        (dt.DateTime, datetime.datetime(1, 1, 1)),
        (dt.DateTime, datetime.datetime(9999, 12, 31, 23, 59, 59, 999999)),
        (dt.Time, datetime.time(1, 2, 3, 456789, PLUS_2)),
    ],
)
def test_date_and_time_stay_exact(widgets, valueType, value) -> None:
    out = widgets.SpecialInputWidget(valueType, objVal=value).getObj2add()
    assert dt.xsd_repr(out) == dt.xsd_repr(value)


def test_edited_date_keeps_its_zone(widgets) -> None:
    edit = widgets.SpecialInputWidget(dt.Date, objVal=dt.Date(1500, 1, 2, PLUS_2))
    assert edit.widget.text() == "02.01.1500"
    edit.widget.setSelectedSection(edit.widget.Section.DaySection)
    edit.widget.stepBy(1)
    assert dt.xsd_repr(edit.getObj2add()) == "1500-01-03+02:00"


@pytest.fixture
def berlin(monkeypatch):
    import time

    if not hasattr(time, "tzset"):
        pytest.skip("the zone of the process cannot be set here")
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_datetime_in_the_hour_local_time_skips(berlin, widgets) -> None:
    value = datetime.datetime(2020, 3, 29, 2, 30, tzinfo=UTC)
    edit = widgets.SpecialInputWidget(dt.DateTime, objVal=value)
    assert edit.widget.dateTimeEdit.text() == "29.03.2020 02:30:00.000"
    assert edit.getObj2add() == value
    edit.widget.dateTimeEdit.setSelectedSection(
        edit.widget.dateTimeEdit.Section.MinuteSection
    )
    edit.widget.dateTimeEdit.stepBy(1)
    assert edit.getObj2add() == value.replace(minute=31)


def test_long_text_is_not_cut(widgets) -> None:
    text = "x" * 40_000  # QLineEdit's own limit is 32767
    assert widgets.StandardInputWidget(str, objVal=text).getObj2add() == text


HOSTILE = '<img src="file://host/share/a.png">'  # Qt would load it


def test_text_of_a_file_is_no_html_in_tooltip_or_error_box(widgets) -> None:
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QTextDocument

    from aas_editor.widgets.messsageBoxes import ErrorMessageBox

    edit = widgets.LineEdit()
    edit.setText(HOSTILE)
    shown = QTextDocument()
    shown.setHtml(edit.toolTip())
    assert shown.toPlainText() == HOSTILE
    edit.setText("a & b")
    assert edit.toolTip() == "a & b"
    for box in (
        ErrorMessageBox(None),
        ErrorMessageBox.withTraceback(None, HOSTILE),
        ErrorMessageBox.withDetailedText(None, HOSTILE),
    ):
        assert box.textFormat() == Qt.TextFormat.PlainText


def test_dialog_entity_without_type(qapp) -> None:
    """entityType is optional since metamodel 3.1; the constructor wants None."""
    from basyx.aas import model

    out = acceptedDialog(model.Entity, model.Entity("e", None))
    assert (out.id_short, out.entity_type) == ("e", None)


def test_big_bytes_are_kept_but_not_shown(widgets, monkeypatch, tmp_path) -> None:
    """As text, 5 MB would block the window for about 15 seconds."""
    data = bytes(range(256)) * 1000
    edit = widgets.SpecialInputWidget(bytes, objVal=data)
    assert len(edit.widget.plainTextEdit.toPlainText()) < 100
    assert edit.widget.plainTextEdit.isReadOnly()
    assert edit.getObj2add() == data

    file = tmp_path / "small.bin"
    for chosen in (b"\x00ab", data[::-1]):
        file.write_bytes(chosen)
        monkeypatch.setattr(widgets.QFileDialog, "getOpenFileName",
                            lambda *args: (str(file), ""))
        edit.widget.chooseFile()
        assert edit.getObj2add() == chosen
        assert edit.widget.plainTextEdit.isReadOnly() is (len(chosen) > 100)


def test_wrong_decimal_is_named(widgets) -> None:
    edit = widgets.StandardInputWidget(dt.Decimal)
    edit.widget.setText("1,5")
    with pytest.raises(ValueError, match="1,5"):
        edit.getObj2add()
