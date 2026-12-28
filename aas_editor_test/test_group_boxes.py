# QtWebEngineWidgets must be imported before the QApplication exists (qapp)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
import sys

import pytest


def test_resize_after_dialog_closed_raises_nothing(qapp, monkeypatch) -> None:
    from PyQt6.QtCore import QSize
    from PyQt6.QtWidgets import QDialog, QVBoxLayout

    from aas_editor.widgets.groupBoxes import GroupBox

    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc: errors.append(exc))
    dialog = QDialog()
    box = GroupBox(str, parent=dialog)
    QVBoxLayout(dialog).addWidget(box)
    box.resize(QSize(900, 900))
    box.adjustSize()  # schedules the window's resize
    from PyQt6 import sip

    sip.delete(box)  # e.g. the type of a field was switched
    for _ in range(5):
        qapp.processEvents()
    assert errors == []


class TestJsonDialog:
    COLLECTION = """{"modelType": "SubmodelElementCollection", "idShort": "c",
        "value": [
            {"modelType": "Property", "idShort": "a", "valueType": "xs:int"},
            {"modelType": "%s", "idShort": "b", "valueType": "%s"}]}"""

    def accepted(self, text: str) -> object:
        from aas_editor.dialogs import EditObjJsonDialog

        dialog = EditObjJsonDialog(None, objVal=text)
        dialog.accept()
        return dialog.getObj2add()

    def test_valid_object(self, qapp) -> None:
        obj = self.accepted(self.COLLECTION % ("Property", "xs:int"))
        assert {child.id_short for child in obj.value} == {"a", "b"}

    @pytest.mark.parametrize(
        "text",
        [
            COLLECTION % ("Propertyx", "xs:int"),  # the child was left out silently
            COLLECTION % ("Property", "xs:foo"),
            "{}",
            '{"idShort": "a"}',
            "5",
            "{",
        ],
    )
    def test_wrong_json_is_refused(self, qapp, text) -> None:
        with pytest.raises(ValueError) as error:
            self.accepted(text)
        assert len(str(error.value)) < 200


def test_same_language_twice_is_refused(qapp) -> None:
    """A dict would keep the last text only."""
    from basyx.aas import model

    from aas_editor.widgets.widgetUtil import InputWidgetUtil

    box = InputWidgetUtil.getInputWidget(
        model.MultiLanguageTextType, objVal=model.MultiLanguageTextType({"en": "a"})
    )
    box._addInputWidget()
    fields = box.inputWidgets[-1].paramWidgets
    fields["key"].widget.setText("en")
    fields["value"].widget.setText("b")
    with pytest.raises(ValueError, match="en"):
        box.getObj2add()
    fields["key"].widget.setText("de")
    assert dict(box.getObj2add()) == {"en": "a", "de": "b"}


def test_ok_button_after_type_change(qapp) -> None:
    from basyx.aas import model
    from PyQt6.QtWidgets import QPushButton

    from aas_editor.dialogs import EditObjDialog

    dialog = EditObjDialog(model.SubmodelElement, None, rmDefParams=False)
    dialog.show()
    box = dialog.inputWidget
    create = box.widget.findChildren(QPushButton)[0]
    assert create.paramName == "id_short"
    create.click()
    qapp.processEvents()  # shows the new field
    box.widget.paramWidgets["id_short"].widget.setText("1 wrong")
    assert not dialog.buttonOk.isEnabled()
    types = box.typeComboBox
    types.setCurrentIndex(types.findData(model.Capability))
    assert dialog.buttonOk.isEnabled()  # the wrong field is gone
    dialog.reject()


def test_language_field_offers_languages(qapp) -> None:
    from basyx.aas import model

    from aas_editor.settings import LANGUAGES
    from aas_editor.widgets.widgetUtil import InputWidgetUtil

    box = InputWidgetUtil.getInputWidget(model.MultiLanguageTextType)
    box._addInputWidget()
    completer = box.inputWidgets[0].paramWidgets["key"].widget.completer()
    assert completer.model().stringList() == LANGUAGES


def test_item_added_after_a_removal_is_shown_last(qapp) -> None:
    """The order counts, e.g. of the keys of a reference."""
    from basyx.aas import model
    from PyQt6.QtWidgets import QPushButton

    from aas_editor.dialogs import EditObjDialog

    keys = tuple(model.Key(model.KeyTypes.GLOBAL_REFERENCE, f"k{i}") for i in range(3))
    dialog = EditObjDialog(
        model.ExternalReference, None, objVal=model.ExternalReference(keys),
        rmDefParams=False,
    )
    dialog.show()
    box = dialog.inputWidget.paramWidgets["key"]
    box.inputWidgets[0].setChecked(False)
    next(b for b in box.findChildren(QPushButton) if b.text() == "Add Item").click()
    qapp.processEvents()
    tops = [item.y() for item in box.inputWidgets]
    assert len(tops) == 3 and tops == sorted(tops)
    dialog.reject()


def test_generated_id_short_of_a_list_item_is_not_taken_over(qapp) -> None:
    """basyx names list items itself: pasted into a collection, the item would
    be saved as 'generated_submodel_list_hack_...'."""
    from basyx.aas import model

    from aas_editor.dialogs import EditObjDialog

    item = model.Capability(None)
    parent = model.SubmodelElementList("l", model.Capability, [item])
    generated = item.id_short
    dialog = EditObjDialog(model.Capability, None, objVal=item, rmDefParams=False)
    dialog.accept()
    new = dialog.getObj2add()
    assert new.id_short is None
    assert item.id_short == generated and item.parent is parent
    parent.value[0] = new  # edited in place: gets a name again
    assert new.id_short


class TestOneTypeField:
    """value_type alone decides which field value, min and max have."""

    @pytest.fixture
    def openBox(self, qapp):
        from aas_editor.dialogs import EditObjDialog

        dialogs = []

        def openBox(obj):
            dialog = EditObjDialog(type(obj), None, objVal=obj, rmDefParams=False)
            dialogs.append(dialog)
            dialog.show()
            return dialog.inputWidget
        yield openBox
        for dialog in dialogs:
            dialog.reject()

    @staticmethod
    def chooseType(box, valueType: type) -> None:
        types = box.paramWidgets["value_type"].widget
        types.setCurrentIndex(types.findData(valueType))

    @staticmethod
    def field(box, param: str = "value"):
        """The text field, no second choice of the type."""
        assert not hasattr(box.paramWidgets[param], "typeComboBox")
        return box.paramWidgets[param].widget

    @pytest.mark.parametrize("typeName", ["Property", "Qualifier", "Extension"])
    def test_value_follows_the_type(self, openBox, typeName) -> None:
        from basyx.aas import model
        from basyx.aas.model import datatypes as dt

        box = openBox(getattr(model, typeName)("a", dt.Integer, 5))
        assert self.field(box).text() == "5"
        self.chooseType(box, dt.String)
        assert self.field(box).text() == "5"  # it fits: kept
        obj = box.getObj2add()
        assert (obj.value, obj.value_type) == ("5", dt.String)

    def test_both_limits_of_a_range_follow(self, openBox) -> None:
        from basyx.aas import model
        from basyx.aas.model import datatypes as dt

        box = openBox(model.Range("r", dt.Integer, 1, 9))
        self.chooseType(box, dt.Double)
        self.field(box, "max").setText("9.5")
        obj = box.getObj2add()
        assert (obj.min, obj.max, obj.value_type) == (1.0, 9.5, dt.Double)

    def test_value_that_does_not_fit_comes_back(self, openBox) -> None:
        from basyx.aas import model
        from basyx.aas.model import datatypes as dt

        box = openBox(model.Property("a", dt.String, "abc"))
        for other in (dt.Integer, dt.Date, dt.GYear, dt.Base64Binary, dt.Boolean):
            self.chooseType(box, other)
        self.chooseType(box, dt.Integer)
        assert self.field(box).text() == ""
        self.chooseType(box, dt.String)
        assert self.field(box).text() == "abc"
        self.chooseType(box, dt.Integer)
        self.field(box).setText("7")  # typed since: this one counts
        self.chooseType(box, dt.String)
        assert self.field(box).text() == "7"

    def test_row_order_and_removed_value_stay(self, openBox) -> None:
        from basyx.aas import model
        from basyx.aas.model import datatypes as dt

        box = openBox(model.Property("a", dt.Integer, 5))
        row = box.findWidgetRow(box.paramWidgets["value"])
        self.chooseType(box, dt.Boolean)
        assert box.findWidgetRow(box.paramWidgets["value"]) == row
        box.paramWidgets["value"].closeBtn.click()
        self.chooseType(box, dt.Integer)
        assert "value" not in box.paramWidgets
        assert box.getObj2add().value is None

    def test_new_value_has_the_type(self, openBox) -> None:
        from basyx.aas import model
        from basyx.aas.model import datatypes as dt
        from aas_editor.widgets.buttons import CreateOptionalParamBtn

        box = openBox(model.Property("a", dt.Boolean))
        next(b for b in box.findChildren(CreateOptionalParamBtn)
             if b.paramName == "value").click()
        self.field(box).setChecked(True)
        assert box.getObj2add().value is True

    def test_value_of_an_extension_without_type(self, openBox) -> None:
        """AAS: the type is string if none is given; basyx wants it with a value."""
        from basyx.aas import model
        from basyx.aas.model import datatypes as dt
        from aas_editor.widgets.buttons import CreateOptionalParamBtn

        box = openBox(model.Extension("a"))
        next(b for b in box.findChildren(CreateOptionalParamBtn)
             if b.paramName == "value").click()
        self.field(box).setText("x")
        obj = box.getObj2add()
        assert (obj.value, obj.value_type) == ("x", dt.String)


def test_handover_classes_are_no_choice(qapp) -> None:
    """Once the handover tool was used, a property dialog offered its classes."""
    from basyx.aas import model

    import aas_editor.tools.handover_doc_llm.handover_submodel  # noqa: F401
    from aas_editor.utils.util import inheritors

    assert inheritors(model.Property) == set()
    assert model.Property in inheritors(model.SubmodelElement)
