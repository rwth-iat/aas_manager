# QtWebEngineWidgets must be imported before the QApplication exists (qapp)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
import json

import pytest
from PyQt6.QtCore import Qt

from aas_editor_test.test_deep_search import objectsOf, pack  # noqa: F401  fixture
from aas_editor_test.test_item_views import (  # noqa: F401  fixture
    emailIndex, indexOf, pane, phoneIndex)


def openJson(pane, index):  # noqa: F811
    pane.openItem(index)
    pane.viewTabs.setCurrentWidget(pane.jsonPage)
    return pane.jsonView


def edited(view, change) -> None:
    data = json.loads(view.editor.text())
    change(data)
    view.editor.setText(json.dumps(data, indent=2))


def test_tabs_detail_json_specific(pane, pack) -> None:  # noqa: F811
    pane.openItem(phoneIndex(pane, pack))
    tabs = pane.viewTabs
    assert [tabs.tabText(i) for i in range(tabs.count())] == \
        ["Detail", "JSON", "Specific"]


def test_shows_object_as_aas_json(pane, pack) -> None:  # noqa: F811
    view = openJson(pane, phoneIndex(pane, pack))
    data = json.loads(view.editor.text())
    assert data["idShort"] == "Phone"
    assert data["modelType"] == "Property"
    assert data["value"] == "+49 241 80 phone"
    assert not view.applyBtn.isEnabled()


def test_json_tab_disabled_for_package(pane, pack) -> None:  # noqa: F811
    pane.openItem(indexOf(pane, (pack,)))
    tabs = pane.viewTabs
    assert not tabs.isTabEnabled(tabs.indexOf(pane.jsonPage))


def test_apply_replaces_object_and_undo_restores(pane, pack) -> None:  # noqa: F811
    from PyQt6.QtCore import QModelIndex

    from aas_editor.settings.app_settings import NOT_GIVEN, UNDO_ROLE

    view = openJson(pane, phoneIndex(pane, pack))
    edited(view, lambda d: d.update(value="+49 000"))
    assert view.applyBtn.isEnabled()
    view.applyBtn.click()
    submodel = objectsOf(pack)["submodel"]
    phone = submodel.get_referable("Info").get_referable("Phone")
    assert phone.value == "+49 000"
    assert pack.changed
    assert not view.applyBtn.isEnabled()  # shows the applied object
    assert json.loads(view.editor.text())["value"] == "+49 000"
    model = pane.keep.sourceModel()
    assert model.setData(QModelIndex(), NOT_GIVEN, UNDO_ROLE)
    phone = submodel.get_referable("Info").get_referable("Phone")
    assert phone.value == "+49 241 80 phone"


def test_invalid_json_shows_line_and_keeps_object(pane, pack) -> None:  # noqa: F811
    view = openJson(pane, phoneIndex(pane, pack))
    view.editor.setText('{\n  "idShort": "Phone",\n  oops\n}')
    view.applyBtn.click()
    assert "line 3" in view.errorLabel.text().lower()
    assert objectsOf(pack)["phone"].value == "+49 241 80 phone"


@pytest.mark.parametrize("changes", [
    {"valueType": "xs:date", "value": "10000-01-01"},  # beyond Python's dates
    {"value": json.loads("[" * 900 + "]" * 900)},
])
def test_unreadable_value_shows_error(pane, pack, changes) -> None:  # noqa: F811
    view = openJson(pane, phoneIndex(pane, pack))
    data = json.loads(view.editor.text()) | changes
    view.editor.setText(json.dumps(data))
    assert not view.apply()
    assert view.errorLabel.text()


def test_other_object_type_is_rejected(pane, pack) -> None:  # noqa: F811
    view = openJson(pane, phoneIndex(pane, pack))
    edited(view, lambda d: (d.update(modelType="Range", min="1", max="2"),
                            d.pop("value")))
    view.applyBtn.click()
    assert "Property" in view.errorLabel.text()
    assert objectsOf(pack)["phone"].value == "+49 241 80 phone"


def test_revert_restores_text(pane, pack) -> None:  # noqa: F811
    view = openJson(pane, phoneIndex(pane, pack))
    original = view.editor.text()
    view.editor.setText("{}")
    view.revertBtn.click()
    assert view.editor.text() == original
    assert not view.applyBtn.isEnabled()


@pytest.mark.parametrize("answer, value", [("Apply", "+49 000"),
                                           ("Discard", "+49 241 80 phone")])
def test_leaving_object_with_changes_asks(pane, pack, monkeypatch,  # noqa: F811
                                          answer, value) -> None:
    from PyQt6.QtWidgets import QMessageBox

    asked = []

    def question(*args, **kwargs):
        asked.append(args)
        return getattr(QMessageBox.StandardButton, answer)

    monkeypatch.setattr(QMessageBox, "question", question)
    view = openJson(pane, phoneIndex(pane, pack))
    edited(view, lambda d: d.update(value="+49 000"))
    pane.openItem(emailIndex(pane, pack))
    assert len(asked) == 1
    phone = objectsOf(pack)["submodel"].get_referable("Info").get_referable("Phone")
    assert phone.value == value
    assert json.loads(view.editor.text())["idShort"] == "Email"


def test_json_follows_edits_elsewhere(pane, pack) -> None:  # noqa: F811
    from PyQt6.QtCore import Qt
    from basyx.aas import model

    view = openJson(pane, phoneIndex(pane, pack))
    newPhone = model.Property("Phone", model.datatypes.String, value="changed")
    pane.keep.model().setData(phoneIndex(pane, pack), newPhone,
                              Qt.ItemDataRole.EditRole)
    assert json.loads(view.editor.text())["value"] == "changed"


def test_json_shows_element_added_elsewhere(pane, pack) -> None:  # noqa: F811
    from basyx.aas import model

    from aas_editor.settings.app_settings import ADD_ITEM_ROLE

    submodel = indexOf(pane, (pack, objectsOf(pack)["submodel"]))
    view = openJson(pane, submodel)
    fax = model.Property("Fax", model.datatypes.String)
    assert pane.keep.model().setData(submodel, fax, ADD_ITEM_ROLE)
    edited(view, lambda d: d.update(category="PARAMETER"))
    assert view.apply()
    elements = pane.packItem.data(OBJECT_ROLE()).submodel_element
    assert "Fax" in [e.id_short for e in elements]


def test_apply_keeps_the_cursor(pane, pack) -> None:  # noqa: F811
    view = openJson(pane, phoneIndex(pane, pack))
    edited(view, lambda d: d.update(value="+49 000"))
    view.editor.setCursorPosition(3, 5)
    assert view.apply()
    assert view.editor.getCursorPosition() == (3, 5)


@pytest.mark.parametrize("answer, value", [("Yes", "+49 000"), ("No", "detail")])
def test_apply_over_edits_made_elsewhere_asks(pane, pack, monkeypatch,  # noqa: F811
                                              answer, value) -> None:
    from PyQt6.QtWidgets import QMessageBox

    from aas_editor.settings.app_settings import NAME_ROLE, VALUE_COLUMN

    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a)
                        or getattr(QMessageBox.StandardButton, answer))
    view = openJson(pane, phoneIndex(pane, pack))
    edited(view, lambda d: d.update(value="+49 000"))
    attrs = pane.attrsTreeView.model()
    [row] = [r for r in range(attrs.rowCount())
             if attrs.index(r, 0).data(NAME_ROLE) == "value"]
    assert attrs.setData(attrs.index(row, VALUE_COLUMN), "detail",
                         Qt.ItemDataRole.EditRole)
    assert view.apply() is (answer == "Yes")
    assert len(asked) == 1
    assert pane.packItem.data(OBJECT_ROLE()).value == value
    assert view.isDirty() is (answer == "No")  # the typed JSON is still there


@pytest.mark.parametrize("replaced", ["phone", "info"])
def test_typed_json_survives_a_replaced_object(pane, pack, monkeypatch,  # noqa: F811
                                               replaced) -> None:
    """The object or its parent is replaced, e.g. from another window."""
    import copy

    from PyQt6.QtWidgets import QMessageBox

    from aas_editor.models.table_standard import history
    from aas_editor_test.test_item_views import indexOf, phoneIndex

    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a: asked.append(a[1])
                        or QMessageBox.StandardButton.Discard)
    o = objectsOf(pack)
    view = openJson(pane, phoneIndex(pane, pack))
    edited(view, lambda data: data.update(value="typed"))
    typed = view.editor.text()
    path = [pack, o["submodel"], o["info"]] + [o["phone"]] * (replaced == "phone")
    new = copy.deepcopy(o[replaced], {id(o[replaced].parent): None})
    assert pane.keep.model().setData(indexOf(pane, path), new,
                                     Qt.ItemDataRole.EditRole)
    assert asked == []
    assert view.isDirty() and view.editor.text() == typed
    assert len(history.undoSteps) == 1
    shown = pane.packItemObj
    assert shown is not o["phone"] and shown.id_short == o["phone"].id_short
    assert view.apply()
    assert pane.packItem.data(OBJECT_ROLE()).value == "typed"


@pytest.mark.parametrize("hidden", [False, True])
def test_apply_that_moves_or_hides_the_row(pane, pack, hidden: bool) -> None:  # noqa: F811
    """The new name moves the row in a sorted tree, or the filter hides it."""
    from aas_editor.settings.app_settings import NAME_ROLE

    view = openJson(pane, emailIndex(pane, pack))
    if hidden:
        pane.keep.model().search("Email", [0], filter=True)
    else:
        pane.keep.sortByColumn(0, Qt.SortOrder.AscendingOrder)
    edited(view, lambda d: d.update(idShort="Zmail"))
    pack.changed = False
    assert view.apply()
    assert objectsOf(pack)["submodel"].get_referable("Zmail")
    assert pack.changed and not view.isDirty()
    assert pane.packItem.isValid() is not hidden
    assert hidden or pane.packItem.data(NAME_ROLE) == "Zmail"


def test_apply_on_object_with_children_asks_nothing(pane, pack,  # noqa: F811
                                                    monkeypatch) -> None:
    from PyQt6.QtWidgets import QMessageBox

    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a)
                        or QMessageBox.StandardButton.Apply)
    tree = pane.keep  # wired like the main window: the tree selection opens items
    tree.selectionModel().currentChanged.connect(
        lambda current, _: pane.openItem(current))
    submodel = objectsOf(pack)["submodel"]
    tree.setCurrentIndex(indexOf(pane, (pack, submodel)))
    view = openJson(pane, indexOf(pane, (pack, submodel)))
    edited(view, lambda d: d.update(category="PARAMETER"))
    view.applyBtn.click()
    assert asked == []
    assert pane.packItem.data(OBJECT_ROLE()).category == "PARAMETER"
    assert not view.isDirty()


def OBJECT_ROLE():
    from aas_editor.settings.app_settings import OBJECT_ROLE

    return OBJECT_ROLE


def test_failed_replace_keeps_changes_unapplied(pane, pack) -> None:  # noqa: F811
    view = openJson(pane, phoneIndex(pane, pack))
    edited(view, lambda d: d.update(value="+49 000"))
    view.applyRequested.disconnect()
    view.applyRequested.connect(lambda obj: view.showError("Could not replace"))
    assert not view.apply()
    assert view.isDirty() and view.applyBtn.isEnabled()
    assert view.errorLabel.text() == "Could not replace"


def test_json_the_model_refuses_stays_in_the_editor(
        pane, pack, monkeypatch) -> None:  # noqa: F811
    from PyQt6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "exec", lambda box: None)
    view = openJson(pane, emailIndex(pane, pack))
    edited(view, lambda d: d.update(idShort="Info"))  # taken by its neighbour
    typed = view.editor.text()
    assert not view.apply()
    assert view.editor.text() == typed
    assert view.isDirty() and view.errorLabel.text()


class TestFindReplace:
    @pytest.fixture
    def view(self, qapp):
        from aas_editor.widgets.json_view import JsonView

        view = JsonView()
        view.editor.setText('{\n  "idShort": "Phone",\n  "value": "+49 241",\n'
                            '  "note": "phone number"\n}')
        view.showFind()
        return view

    def find(self, view, pattern: str) -> None:
        view.findLine.setText(pattern)

    def test_counts_and_selects_matches(self, view) -> None:
        self.find(view, "phone")
        assert view.findCount.text() == "1 of 2"
        assert view.editor.selectedText() == "Phone"
        view.findNext()
        assert view.findCount.text() == "2 of 2"
        assert view.editor.selectedText() == "phone"
        view.findNext()  # wraps around
        assert view.findCount.text() == "1 of 2"
        view.findPrevious()
        assert view.findCount.text() == "2 of 2"

    def test_match_case_and_no_results(self, view) -> None:
        view.caseBtn.setChecked(True)
        self.find(view, "phone")
        assert view.findCount.text() == "1 of 1"
        self.find(view, "fax")
        assert view.findCount.text() == "No results"

    def test_replace_current_then_next(self, view) -> None:
        self.find(view, "phone")
        view.replaceLine.setText("Tel")
        view.replaceCurrent()
        assert '"idShort": "Tel"' in view.editor.text()
        assert '"phone number"' in view.editor.text()
        assert view.findCount.text() == "1 of 1"
        assert view.editor.selectedText() == "phone"
        assert view.applyBtn.isEnabled()  # replaced text still needs Apply

    def test_replace_all_is_one_undo_step(self, view) -> None:
        original = view.editor.text()
        self.find(view, "phone")
        view.replaceLine.setText("Tel")
        view.replaceAll()
        assert view.editor.text().count("Tel") == 2
        assert view.findCount.text() == "No results"
        view.editor.undo()
        assert view.editor.text() == original

    def test_regex_with_groups(self, view) -> None:
        view.regexBtn.setChecked(True)
        self.find(view, r'"\+(\d+) (\d+)"')
        view.replaceLine.setText(r'"00\1-\2"')
        view.replaceAll()
        assert '"value": "0049-241"' in view.editor.text()

    def test_replace_all_skips_empty_matches(self, view) -> None:
        """Only what the count shows is replaced, not every gap between letters."""
        view.regexBtn.setChecked(True)
        view.caseBtn.setChecked(True)
        self.find(view, "P*")
        view.replaceLine.setText("X")
        view.replaceAll()
        assert '"idShort": "Xhone"' in view.editor.text()
        assert view.editor.text().count("X") == 1

    def test_invalid_regex_shows_error(self, view) -> None:
        view.regexBtn.setChecked(True)
        self.find(view, "(")
        assert view.findCount.text() == "Invalid regex"

    def test_invalid_replacement_shows_error(self, view) -> None:
        original = view.editor.text()
        view.regexBtn.setChecked(True)
        self.find(view, "phone")
        view.replaceLine.setText(r"C:\path")
        view.replaceCurrent()
        view.replaceAll()
        assert view.findCount.text() == "Invalid replacement"
        assert view.editor.text() == original

    def test_unknown_group_name_shows_error(self, view) -> None:
        view.regexBtn.setChecked(True)
        self.find(view, "(24)1")
        view.replaceLine.setText(r"\g<year>")
        for replace in (view.replaceCurrent, view.replaceAll):
            view.findCount.clear()
            replace()
            assert view.findCount.text() == "Invalid replacement"

    def test_escape_closes(self, qapp, view) -> None:
        from PyQt6.QtCore import Qt
        from PyQt6.QtTest import QTest

        QTest.keyClick(view.findLine, Qt.Key.Key_Escape)
        assert view.findBar.isHidden()

    def test_enter_next_and_shift_enter_previous(self, qapp, view) -> None:
        from PyQt6.QtCore import Qt
        from PyQt6.QtTest import QTest

        self.find(view, "phone")
        QTest.keyClick(view.findLine, Qt.Key.Key_Return)
        assert view.findCount.text() == "2 of 2"
        QTest.keyClick(view.findLine, Qt.Key.Key_Return,
                       Qt.KeyboardModifier.ShiftModifier)
        assert view.findCount.text() == "1 of 2"


def test_non_ascii_text_shown_as_is_and_found(qapp) -> None:
    from basyx.aas import model

    from aas_editor.widgets.json_view import JsonView

    view = JsonView()
    view.showObject(model.Property("Temp", model.datatypes.String,
                                   value="„Größe“ 5 °C"))
    assert "„Größe“ 5 °C" in view.editor.text()
    view.showFind()
    view.findLine.setText("°C")
    assert view.editor.selectedText() == "°C"  # selection counts bytes, not characters


class TestSchemaCheck:
    @pytest.fixture
    def view(self, qapp):
        from aas_editor.widgets.json_view import JsonView

        view = JsonView()
        view.resize(600, 400)
        view.show()
        return view

    def setText(self, view, data) -> str:
        text = json.dumps(data, indent=2)
        view.editor.setText(text)
        view.runCheck()
        return text

    PROPERTY = {"idShort": "Phone", "modelType": "Property", "valueType": "xs:string"}

    def test_valid_object_shows_no_problems(self, view) -> None:
        self.setText(view, self.PROPERTY)
        assert view.problemList.isHidden()
        assert view.problemList.count() == 0

    @pytest.mark.parametrize("text", ["[" * 2000 + "]" * 2000,
                                      f'{{"value": {"1" * 5000}}}'])
    def test_text_too_deep_or_long_to_check_says_so(self, view, text) -> None:
        view.editor.setText(text)
        view.runCheck()
        assert "Could not be checked" in view.problemList.item(0).text()

    def test_problems_listed_and_marked_in_margin(self, view) -> None:
        text = self.setText(view, dict(self.PROPERTY, idShort="1bad", category=""))
        assert not view.problemList.isHidden()
        items = [view.problemList.item(i).text()
                 for i in range(view.problemList.count())]
        assert len(items) == 2
        idShortLine = text[:text.index('"1bad"')].count("\n") + 1
        assert any(item.startswith(f"Line {idShortLine}: idShort") for item in items)
        assert view.editor.markersAtLine(idShortLine - 1)

    def test_problem_after_non_ascii_text_marked_at_its_bytes(self, view) -> None:
        from PyQt6.QtCore import Qt

        text = json.dumps(dict(self.PROPERTY, category="„Größe“", idShort="1bad"),
                          indent=2, ensure_ascii=False)
        view.editor.setText(text)
        view.runCheck()
        [item] = [view.problemList.item(i) for i in range(view.problemList.count())
                  if "idShort" in view.problemList.item(i).text()]
        position = item.data(Qt.ItemDataRole.UserRole)
        assert text.encode()[position:].startswith(b'"1bad"')

    def test_unsorted_problems_between_non_ascii_text_marked(self, view) -> None:
        from aas_editor.utils.json_check import Problem

        text = '["ü", "x", "€", "y"]'
        starts = [text.index('"y"'), text.index('"x"')]
        view.checker = lambda _: [Problem((), "bad", s, s + 3, 1) for s in starts]
        view.editor.setText(text)
        view.runCheck()
        editor = view.editor
        marked = [editor.SendScintilla(editor.SCI_INDICATORVALUEAT,
                                       view.PROBLEM_INDICATOR, i)
                  for i in range(len(text.encode()))]
        found = bytes(b for b, m in zip(text.encode(), marked) if m)
        assert found == b'"x""y"'

    def test_clicking_problem_jumps_to_its_line(self, view) -> None:
        text = self.setText(view, dict(self.PROPERTY, idShort="1bad"))
        view.problemList.itemClicked.emit(view.problemList.item(0))
        line, _ = view.editor.getCursorPosition()
        assert line + 1 == text[:text.index('"1bad"')].count("\n") + 1

    def test_breadcrumb_follows_cursor(self, qapp, view) -> None:
        submodel = {"id": "urn:sm", "modelType": "Submodel",
                    "submodelElements": [self.PROPERTY,
                                         dict(self.PROPERTY, idShort="Fax")]}
        text = self.setText(view, submodel)
        position = len(text[:text.index('"Fax"') + 2].encode())
        view.editor.SendScintilla(view.editor.SCI_GOTOPOS, position)
        qapp.processEvents()  # QScintilla reports cursor moves when it repaints
        assert view.breadcrumb.text() == "submodelElements[1] › idShort"

    def test_hover_shows_problem_or_field_help(self, view) -> None:
        text = self.setText(view, dict(self.PROPERTY, idShort="1bad"))
        problemAt = len(text[:text.index('"1bad"') + 2].encode())
        assert "letter" in view.hoverText(problemAt)
        keyAt = len(text[:text.index('"valueType"') + 2].encode())
        assert "required" in view.hoverText(keyAt)
        assert view.hoverText(0) == ""  # nothing to say at the opening brace

    def test_check_runs_after_typing_pause(self, qapp, view) -> None:
        from aas_editor_test.test_open_async import waitUntil

        view.editor.setText(json.dumps(dict(self.PROPERTY, idShort="1bad")))
        assert waitUntil(qapp, lambda: view.problemList.count() == 1, timeout=3)

    def test_large_object_is_checked_on_request(self, view, monkeypatch) -> None:
        from aas_editor.utils.json_check import locate
        from aas_editor.widgets import json_view

        monkeypatch.setattr(json_view, "LIVE_CHECK_LIMIT", 10)
        view._located = locate('{"old": 1}')
        view.breadcrumb.setText("old")
        self.setText(view, dict(self.PROPERTY, idShort="1bad"))
        assert view.breadcrumb.text() == ""
        view.editor.SendScintilla(view.editor.SCI_GOTOPOS, 4)
        assert view.breadcrumb.text() == ""  # not the path in the old text
        [offer] = [view.problemList.item(i) for i in range(view.problemList.count())]
        assert "click" in offer.text().lower()
        assert view.editor.markersAtLine(1) == 0
        view.problemList.itemClicked.emit(offer)
        assert "idShort" in view.problemList.item(0).text()


class TestCompleteAndFix:
    @pytest.fixture
    def view(self, qapp):
        from aas_editor.widgets.json_view import JsonView

        view = JsonView()
        view.resize(600, 400)
        view.show()
        return view

    def cursorAt(self, view, text: str) -> None:
        """Set text with '|' marking the cursor."""
        view.editor.setText(text.replace("|", ""))
        position = len(text[:text.index("|")].encode())
        view.editor.SendScintilla(view.editor.SCI_GOTOPOS, position)

    def test_ctrl_space_lists_fields_and_inserts_choice(self, view) -> None:
        self.cursorAt(view, '{\n  "modelType": "Property",\n  "idShort": "x",\n  |\n}')
        view.showCompletions()
        assert view.editor.isListActive()
        view.editor.userListActivated.emit(1, "valueType")
        assert '  "valueType": \n}' in view.editor.text()

    def test_completion_replaces_typed_part_and_closing_quote(self, view) -> None:
        self.cursorAt(view, '{"modelType": "Property", "idShort": "x", '
                            '"valueType": "xs:st|"}')
        view.showCompletions()
        view.editor.userListActivated.emit(1, "xs:string")
        assert json.loads(view.editor.text())["valueType"] == "xs:string"

    @pytest.mark.parametrize("text, choice, expected", [
        ('{"idShor|": "x"}', "idShort", '{"idShort": "x"}'),
        ('{"id|Shor" : "x"}', "idShort", '{"idShort" : "x"}'),
        ('{"valueType": "xs|:strin"}', "xs:string", '{"valueType": "xs:string"}'),
    ])
    def test_completion_replaces_existing_name(self, view, text, choice,
                                               expected) -> None:
        view.rootType = "Property"
        self.cursorAt(view, text)
        view.showCompletions()
        view.editor.userListActivated.emit(1, choice)
        assert view.editor.text() == expected

    def test_typing_a_quote_opens_the_list(self, view) -> None:
        self.cursorAt(view, '{"modelType": "Property", "idShort": "x", "valueType": "|')
        view.editor.SCN_CHARADDED.emit(ord('"'))
        assert view.editor.isListActive()

    def test_quote_in_large_text_opens_no_list(self, view, monkeypatch) -> None:
        from aas_editor.widgets import json_view

        self.cursorAt(view, '{"modelType": "Property", "idShort": "x", "valueType": "|')
        monkeypatch.setattr(json_view, "LIVE_CHECK_LIMIT", 10)
        view.editor.SCN_CHARADDED.emit(ord('"'))
        assert not view.editor.isListActive()
        view.showCompletions()  # the shortcut still does
        assert view.editor.isListActive()

    def test_typing_on_keeps_the_list_and_selects(self, view) -> None:
        from PyQt6.QtTest import QTest

        self.cursorAt(view, '{"modelType": "Property", "|"}')
        view.showCompletions()
        QTest.keyClicks(view.editor, "Se")
        assert view.editor.isListActive()
        QTest.keyClick(view.editor, Qt.Key.Key_Return)
        assert '"semanticId": ' in view.editor.text()

    def test_double_click_applies_fix(self, view) -> None:
        view.editor.setText(json.dumps({"modelType": "Property", "idShort": "x"},
                                       indent=2))
        view.runCheck()
        item = view.problemList.item(0)
        assert "valueType" in item.text() and "Add 'valueType'" in item.toolTip()
        view.problemList.itemDoubleClicked.emit(item)
        assert json.loads(view.editor.text())["valueType"] == "xs:string"
        assert view.problemList.count() == 0
        view.editor.undo()  # a normal edit
        assert "valueType" not in view.editor.text()


@pytest.mark.parametrize("closeName", ["closeFileWithDialog",
                                       "closeAllFilesWithDialog"])
def test_closing_file_asks_about_unapplied_json(pane, pack, monkeypatch,  # noqa: F811
                                                closeName) -> None:
    from PyQt6.QtWidgets import QMessageBox

    from aas_editor.widgets.tab import ItemPane

    monkeypatch.setattr(ItemPane, "openedWindows", [pane])
    answers = ["Cancel", "Discard"]
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k:
                        getattr(QMessageBox.StandardButton, answers.pop(0)))
    tree, phone = pane.keep, phoneIndex(pane, pack)
    tree.setCurrentIndex(phone)
    pack.changed = False
    view = openJson(pane, phone)
    edited(view, lambda d: d.update(value="+49 000"))
    getattr(tree, closeName)()
    assert view.isDirty() and pane.packItem.isValid()  # cancelled: still open
    getattr(tree, closeName)()
    assert answers == [] and not pane.packItem.isValid()


def test_question_and_tooltip_show_markup_as_text(pane, pack,  # noqa: F811
                                                  monkeypatch) -> None:
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QTextDocument
    from PyQt6.QtWidgets import QMessageBox

    from aas_editor_test.test_item_views import emailIndex, phoneIndex

    def shown(html: str) -> str:
        document = QTextDocument()
        document.setHtml(html)
        return document.toPlainText()

    index = phoneIndex(pane, pack)
    objectsOf(pack)["phone"]._id_short = "a<b>c"
    assert shown(index.data(Qt.ItemDataRole.ToolTipRole)) == "a<b>c"
    assert index.data(Qt.ItemDataRole.StatusTipRole) == "a<b>c"
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a: asked.append(a[2])
                        or QMessageBox.StandardButton.Discard)
    view = openJson(pane, index)
    view.editor.setText("{}")
    pane.openItem(emailIndex(pane, pack))
    assert [shown(text) for text in asked] == ["Apply the JSON changes to a<b>c?"]


def test_error_shows_markup_in_values_as_text(qapp) -> None:
    from aas_editor.widgets.json_view import JsonView

    view = JsonView()
    view.showError("Not valid: <b>x</b>")
    assert view.errorLabel.textFormat() == Qt.TextFormat.PlainText


def test_go_to_field_path(qapp) -> None:
    from aas_editor.widgets.json_view import JsonView

    view = JsonView()
    text = json.dumps({"modelType": "Property", "idShort": "x",
                       "qualifiers": [{"type": "a"}, {"type": "b"}]}, indent=2)
    view.editor.setText(text)
    view.goToPath(("qualifiers", 1, "type"))
    position = view.editor.SendScintilla(view.editor.SCI_GETCURRENTPOS)
    assert text.encode()[position:].startswith(b'"type": "b"')
    view.goToPath(())
    assert view.editor.SendScintilla(view.editor.SCI_GETCURRENTPOS) == 0


def test_item_pane_shows_json_at_field(pane, pack) -> None:  # noqa: F811
    pane.openItem(phoneIndex(pane, pack))
    pane.showJsonAt(("value",))
    assert pane.viewTabs.currentWidget() is pane.jsonPage
    editor = pane.jsonView.editor
    position = editor.SendScintilla(editor.SCI_GETCURRENTPOS)
    assert editor.text().encode()[position:].startswith(b'"value"')


def test_apply_refuses_child_that_cannot_be_read(qapp) -> None:
    """The tolerant decoder would leave the child out."""
    from basyx.aas import model

    from aas_editor.widgets.json_view import JsonView

    view = JsonView()
    view.showObject(model.SubmodelElementCollection(
        "c", [model.Property("a", model.datatypes.Int)]))
    applied = []
    view.applyRequested.connect(applied.append)
    view.editor.setText(view.editor.text().replace("xs:int", "xs:foo"))
    assert not view.apply()
    assert applied == []
    assert "xs:foo" in view.errorLabel.text()
    assert len(view.errorLabel.text()) < 200
