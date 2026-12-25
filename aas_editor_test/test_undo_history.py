# QtWebEngineWidgets must be imported before the QApplication exists (qapp)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
import gc

import pytest

from PyQt6.QtCore import QModelIndex, Qt

from aas_editor_test.test_deep_search import objectsOf, pack  # noqa: F401  fixture
from aas_editor_test.test_item_views import (  # noqa: F401  fixture
    emailIndex, indexOf, pane, phoneIndex)

PHONE = "+49 241 80 phone"


def valueIndex(pane) -> QModelIndex:  # noqa: F811
    from aas_editor.settings.app_settings import NAME_ROLE, VALUE_COLUMN

    model = pane.attrsTreeView.sourceModel()
    rows = (model.index(row, VALUE_COLUMN) for row in range(model.rowCount()))
    return next(index for index in rows if index.data(NAME_ROLE) == "value")


def editPhone(pane, pack, value: str) -> None:  # noqa: F811
    pane.openItem(phoneIndex(pane, pack))
    assert pane.attrsTreeView.sourceModel().setData(
        valueIndex(pane), value, Qt.ItemDataRole.EditRole)


def test_file_tree_undoes_item_pane_edit(pane, pack) -> None:  # noqa: F811
    phone = objectsOf(pack)["phone"]
    tree = pane.keep
    editPhone(pane, pack, "edited")
    assert tree.undoAct.isEnabled()  # one history for all views
    tree.undoAct.trigger()
    assert phone.value == PHONE
    assert tree.redoAct.isEnabled() and pane.attrsTreeView.redoAct.isEnabled()
    pane.attrsTreeView.redoAct.trigger()
    assert phone.value == "edited"


def test_undo_after_leaving_the_item(pane, pack) -> None:  # noqa: F811
    phone = objectsOf(pack)["phone"]
    editPhone(pane, pack, "edited")
    pane.openItem(emailIndex(pane, pack))  # drops the model of the edit
    gc.collect()
    pane.attrsTreeView.undoAct.trigger()
    assert phone.value == PHONE


def test_undo_refreshes_item_shown_again(pane, pack) -> None:  # noqa: F811
    editPhone(pane, pack, "edited")
    pane.openItem(emailIndex(pane, pack))
    pane.openItem(phoneIndex(pane, pack))  # a new model of the same item
    pane.attrsTreeView.undoAct.trigger()
    assert valueIndex(pane).data(Qt.ItemDataRole.DisplayRole) == PHONE


def test_deleting_rows_is_one_step(pane, pack) -> None:  # noqa: F811
    o = objectsOf(pack)
    tree = pane.keep
    tree.expandAll()
    submodel = indexOf(pane, (pack, o["submodel"]))
    tree.onMultipleDelClear([tree.model().index(row, 0, submodel) for row in range(2)])
    assert not o["submodel"].submodel_element
    tree.undoAct.trigger()
    assert [e.id_short for e in o["submodel"].submodel_element] == ["Info", "Email"]


def test_open_is_not_undoable_and_close_forgets_file(qapp, pack) -> None:  # noqa: F811
    from basyx.aas.model import Property, datatypes

    from aas_editor.models.table_standard import history
    from aas_editor.settings.app_settings import ADD_ITEM_ROLE
    from aas_editor_test.test_performance import newPackTreeView

    tree = newPackTreeView()
    tree.add_pack_to_tree(pack)
    assert not history.undoSteps
    o = objectsOf(pack)
    info = tree.indexOfObjects((pack, o["submodel"], o["info"]))
    assert tree.model().setData(info, Property("New", datatypes.String), ADD_ITEM_ROLE)
    assert history.undoSteps
    tree.closeFile(tree.model().index(0, 0))
    assert not history.undoSteps
    assert not tree.undoAct.isEnabled()


def test_undo_marks_file_changed(pane, pack) -> None:  # noqa: F811
    editPhone(pane, pack, "edited")
    pack.changed = False  # saved
    pane.keep.undoAct.trigger()
    assert pack.changed


def test_undo_in_left_item_with_rows(pane, pack, monkeypatch) -> None:  # noqa: F811
    """The dropped model rebuilds rows: the pane's view must not take them."""
    import sys

    from basyx.aas import model

    from aas_editor.settings.app_settings import NAME_ROLE, VALUE_COLUMN

    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *e: errors.append(e[1]))
    pane.openItem(phoneIndex(pane, pack))
    view = pane.attrsTreeView
    view.expandAll()
    rows = (
        view.model().index(row, VALUE_COLUMN) for row in range(view.model().rowCount())
    )
    semanticId = next(i for i in rows if i.data(NAME_ROLE) == "semantic_id")
    new = model.ExternalReference(
        (model.Key(model.KeyTypes.GLOBAL_REFERENCE, "urn:x"),)
    )
    assert view._setItemData(semanticId, new, Qt.ItemDataRole.EditRole)
    pane.openItem(emailIndex(pane, pack))
    view.expandAll()
    view.undoAct.trigger()
    view.redoAct.trigger()
    assert not errors
    assert objectsOf(pack)["phone"].semantic_id is new


def test_undo_after_rows_were_rebuilt(pane, pack, monkeypatch) -> None:  # noqa: F811
    """Replacing the parent rebuilds the rows an older step points to."""
    import copy

    from basyx.aas import model
    from PyQt6.QtWidgets import QMessageBox

    def fail(*args, **kwargs):
        raise AssertionError(args)
    monkeypatch.setattr(QMessageBox, "exec", fail)  # an error box would hang
    monkeypatch.setattr(QMessageBox, "warning", fail)
    o = objectsOf(pack)
    tree = pane.keep
    tree.expandAll()
    phone = indexOf(pane, (pack, o["submodel"], o["info"], o["phone"]))
    edited = model.Property("Phone", model.datatypes.String, "edited")
    assert tree._setItemData(phone, edited, Qt.ItemDataRole.EditRole)
    info = indexOf(pane, (pack, o["submodel"], o["info"]))
    newInfo = copy.deepcopy(o["info"])
    newInfo.parent = None
    assert tree._setItemData(info, newInfo, Qt.ItemDataRole.EditRole)
    tree.undoAct.trigger()
    tree.undoAct.trigger()
    [restored] = o["submodel"].get_referable("Info").value
    assert restored is o["phone"]
    tree.redoAct.trigger()
    assert o["submodel"].get_referable("Info").get_referable("Phone").value == "edited"


def test_undo_after_rebuild_and_closing_a_file_above(
        qapp, pack, monkeypatch) -> None:  # noqa: F811
    """Closing a file above moves the rows the older step was recorded at."""
    import copy

    from basyx.aas import model
    from PyQt6.QtWidgets import QMessageBox

    from aas_editor.package import Package
    from aas_editor_test.test_performance import newPackTreeView

    def fail(*args, **kwargs):
        raise AssertionError(args)
    monkeypatch.setattr(QMessageBox, "exec", fail)
    monkeypatch.setattr(QMessageBox, "warning", fail)
    tree = newPackTreeView()
    above = Package()
    above.objStore.add(model.Submodel("urn:example:above", id_short="Above"))
    tree.add_pack_to_tree(above)
    tree.add_pack_to_tree(pack)
    o = objectsOf(pack)
    tree.expandAll()
    phone = tree.indexOfObjects((pack, o["submodel"], o["info"], o["phone"]))
    edited = model.Property("Phone", model.datatypes.String, "edited")
    assert tree._setItemData(phone, edited, Qt.ItemDataRole.EditRole)
    info = tree.indexOfObjects((pack, o["submodel"], o["info"]))
    newInfo = copy.deepcopy(o["info"])
    newInfo.parent = None
    assert tree._setItemData(info, newInfo, Qt.ItemDataRole.EditRole)
    tree.closeFile(tree.model().index(0, 0))
    tree.undoAct.trigger()
    tree.undoAct.trigger()
    [restored] = o["submodel"].get_referable("Info").value
    assert restored is o["phone"]


def test_undo_that_changes_nothing_tells_the_user(
        qapp, pack, monkeypatch) -> None:  # noqa: F811
    from PyQt6.QtCore import QPersistentModelIndex
    from PyQt6.QtWidgets import QMessageBox

    from aas_editor.models.table_standard import SetDataItem, history
    from aas_editor_test.test_performance import newPackTreeView

    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: warnings.append(a))
    tree = newPackTreeView()
    tree.add_pack_to_tree(pack)
    o = objectsOf(pack)
    tree.expandAll()
    email = tree.model().mapToSource(
        tree.indexOfObjects((pack, o["submodel"], o["email"])))
    history.record(tree.sourceModel(), SetDataItem(
        QPersistentModelIndex(email), "x", Qt.ItemDataRole.EditRole))
    submodel = email.parent()
    tree.sourceModel().removeRows(0, 2, submodel)  # its row cannot be found now
    tree.undoAct.trigger()
    assert len(warnings) == 1
    assert not history.undoSteps and not history.redoSteps


def test_dialog_adds_and_delete_removes_languages(
        pane, pack, monkeypatch) -> None:  # noqa: F811
    """"Add description element" hands over a whole set of language strings."""
    from basyx.aas import model

    from aas_editor.settings.app_settings import (
        ADD_ITEM_ROLE, DATA_CHANGE_FAILED_ROLE, NAME_ROLE, VALUE_COLUMN)

    phone = objectsOf(pack)["phone"]
    phone.description = model.MultiLanguageTextType({"en": "Phone"})
    pane.openItem(phoneIndex(pane, pack))
    view = pane.attrsTreeView
    failed = []  # the error box is modal: it would block offscreen
    monkeypatch.setattr(view, "itemDataChangeFailed", lambda topLeft, _, roles: (
        DATA_CHANGE_FAILED_ROLE in roles
        and failed.append(topLeft.data(DATA_CHANGE_FAILED_ROLE))))
    rows = (
        view.model().index(row, VALUE_COLUMN) for row in range(view.model().rowCount())
    )
    description = next(i for i in rows if i.data(NAME_ROLE) == "description")
    added = model.MultiLanguageTextType({"de": "Telefon", "fr": "Téléphone"})
    assert view._setItemData(description, added, ADD_ITEM_ROLE)
    assert not failed
    assert dict(phone.description) == {
        "en": "Phone", "de": "Telefon", "fr": "Téléphone"}
    view.undoAct.trigger()
    assert dict(phone.description) == {"en": "Phone"}
    view.redoAct.trigger()
    view.onOneItemDelClear(view.model().index(1, 0, description.siblingAtColumn(0)))
    assert not failed
    assert dict(phone.description) == {"en": "Phone", "fr": "Téléphone"}


def test_selected_row_takes_its_selected_grandchild(qapp, pack) -> None:  # noqa: F811
    """Delete of Phone, then its grandparent Contact: Contact goes, with Phone."""
    from aas_editor_test.test_performance import newPackTreeView

    tree = newPackTreeView()
    tree.add_pack_to_tree(pack)
    o = objectsOf(pack)
    contact = tree.indexOfObjects((pack, o["submodel"]))
    phone = tree.indexOfObjects((pack, o["submodel"], o["info"], o["phone"]))
    assert tree.getTopLevelSameLevelIndexes([phone, contact]) == [contact]


def test_delete_of_last_row_marks_file_changed(pane, pack) -> None:  # noqa: F811
    from basyx.aas import model

    phone = objectsOf(pack)["phone"]
    phone.description = model.MultiLanguageTextType({"en": "A", "de": "B"})
    pane.openItem(phoneIndex(pane, pack))
    view = pane.attrsTreeView
    description = rowOf(view, "description")
    view.onOneItemDelClear(view.model().index(1, 0, description))
    assert dict(phone.description) == {"en": "A"}
    assert pack.changed  # was asked of the row that is gone


def rowOf(view, name: str) -> QModelIndex:
    from aas_editor.settings.app_settings import NAME_ROLE

    rows = (view.model().index(row, 0) for row in range(view.model().rowCount()))
    return next(index for index in rows if index.data(NAME_ROLE) == name)


def test_clear_that_changes_nothing(pane, pack, monkeypatch) -> None:  # noqa: F811
    """Refused, or already empty: no step, no save question."""
    from basyx.aas import model
    from PyQt6.QtWidgets import QMessageBox

    from aas_editor.models.table_standard import history

    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
    phone = objectsOf(pack)["phone"]
    ref = model.ExternalReference(
        (model.Key(model.KeyTypes.GLOBAL_REFERENCE, "urn:x"),))
    phone.semantic_id = ref
    phone.supplemental_semantic_id.append(ref)
    pane.openItem(phoneIndex(pane, pack))
    view = pane.attrsTreeView
    for name in ("semantic_id", "category", "qualifier"):
        view.onOneItemDelClear(rowOf(view, name))
        assert not pack.changed, name
        assert not history.undoSteps, name
    assert phone.semantic_id is ref


def test_multiple_clear_in_sorted_view(pane, pack) -> None:  # noqa: F811
    """Each cleared value sorts the rows anew: the next index was another row."""
    from basyx.aas import model

    from aas_editor.settings.app_settings import VALUE_COLUMN

    phone = objectsOf(pack)["phone"]
    phone.category = "CONSTANT"
    phone.display_name = model.MultiLanguageNameType({"en": "n"})
    phone.description = model.MultiLanguageTextType({"en": "e"})
    phone.qualifier.add(model.Qualifier("q", model.datatypes.Int, 1))
    phone.extension.add(model.Extension("x"))
    names = ("category", "display_name", "description")
    pane.openItem(phoneIndex(pane, pack))
    view = pane.attrsTreeView
    for order in Qt.SortOrder:
        view.sortByColumn(VALUE_COLUMN, order)
        view.onMultipleDelClear([rowOf(view, name) for name in names])
        assert [getattr(phone, name) for name in names] == [None] * 3
        assert phone.value == PHONE and phone.qualifier and phone.extension
        view.undoAct.trigger()
        assert None not in [getattr(phone, name) for name in names]


def test_copy_of_an_empty_list(pane, pack) -> None:  # noqa: F811
    pane.openItem(phoneIndex(pane, pack))
    view = pane.attrsTreeView
    view.onOneItemCopy(rowOf(view, "embedded_data_specifications"))  # IndexError
    view.isPasteOk(rowOf(view, "category"))
    assert [] not in view.treeClipboard.objects


def test_each_paste_is_an_own_object(pane, pack) -> None:  # noqa: F811
    """Editing one of them must not change the other."""
    from basyx.aas import model

    o = objectsOf(pack)
    eds = model.EmbeddedDataSpecification(
        model.ExternalReference(
            (model.Key(model.KeyTypes.GLOBAL_REFERENCE, "urn:ds"),)),
        model.DataSpecificationIEC61360(model.PreferredNameTypeIEC61360({"en": "x"})),
    )
    o["phone"].embedded_data_specifications.append(eds)
    view = pane.attrsTreeView
    pane.openItem(phoneIndex(pane, pack))
    specs = "embedded_data_specifications"
    view.onOneItemCopy(rowOf(view, specs))
    for _ in range(2):
        view.setCurrentIndex(rowOf(view, specs))
        view.onPaste()
    assert len({id(e) for e in o["phone"].embedded_data_specifications}) == 3
    assert len({id(e.data_specification_content)
                for e in o["phone"].embedded_data_specifications}) == 3


def test_fold_recursively_from_the_value_column(pane, pack) -> None:  # noqa: F811
    from basyx.aas import model

    phone = objectsOf(pack)["phone"]
    phone.semantic_id = model.ExternalReference(
        (model.Key(model.KeyTypes.GLOBAL_REFERENCE, "urn:x"),))
    pane.openItem(phoneIndex(pane, pack))
    view = pane.attrsTreeView
    row = rowOf(view, "semantic_id")
    view.setCurrentIndex(row)  # current is always its value cell
    child = view.model().index(0, 0, row)
    view.expandRecAct.trigger()
    assert view.isExpanded(row) and view.isExpanded(child)
    view.collapseRecAct.trigger()
    view.expand(row)
    assert not view.isExpanded(child)


def test_paste_on_an_element_that_takes_no_children(
        pane, pack, monkeypatch) -> None:  # noqa: F811
    """An operation holds variables only: a copy of it goes beside it."""
    from basyx.aas import model

    submodel = objectsOf(pack)["submodel"]
    operation = model.Operation("Op")
    submodel.submodel_element.add(operation)
    tree = pane.keep
    added = []
    monkeypatch.setattr(tree, "addItemWithDialog",
                        lambda parent, objVal, **kwargs: added.append((parent, objVal)))
    index = indexOf(pane, (pack, submodel, operation))
    tree.onOneItemCopy(index)
    tree.setCurrentIndex(index)
    tree.onPaste()  # raised TypeError
    [(parent, copied)] = added
    assert parent == index.parent() and copied.id_short == "Op"


def test_link_to_an_item_the_filter_hides(
        pane, pack, monkeypatch) -> None:  # noqa: F811
    """The item pane went blank."""
    from basyx.aas import model
    from PyQt6.QtWidgets import QMessageBox

    from aas_editor.settings.app_settings import VALUE_COLUMN

    told = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: told.append(args))
    o = objectsOf(pack)
    link = model.ReferenceElement("Link", model.ModelReference.from_referable(o["email"]))
    o["submodel"].submodel_element.add(link)
    pane.openItem(indexOf(pane, (pack, o["submodel"], link)))
    pane.keep.model().search("Link", [0], filter=True)
    pane.attrsTreeView.openRef(
        rowOf(pane.attrsTreeView, "value").siblingAtColumn(VALUE_COLUMN))
    assert pane.packItemObj is link
    assert len(told) == 1
    pane.keep.model().search("", [0])
    pane.attrsTreeView.openRef(
        rowOf(pane.attrsTreeView, "value").siblingAtColumn(VALUE_COLUMN))
    assert pane.packItemObj is o["email"]


@pytest.fixture
def paste(pane, pack, monkeypatch):  # noqa: F811
    """Copy an attribute of the phone and paste it on another one of the email."""
    from basyx.aas import model
    from PyQt6.QtWidgets import QMessageBox

    from aas_editor.widgets import messsageBoxes

    errors = []  # an error box is modal: it would block
    for box in (QMessageBox, messsageBoxes.ErrorMessageBox):
        monkeypatch.setattr(box, "exec", lambda self: errors.append(self.text()))
    ref = model.ExternalReference(
        (model.Key(model.KeyTypes.GLOBAL_REFERENCE, "urn:x"),))
    phone, email = objectsOf(pack)["phone"], objectsOf(pack)["email"]
    phone.semantic_id = email.semantic_id = ref
    phone.supplemental_semantic_id.append(ref)
    phone.qualifier.add(model.Qualifier("q", model.datatypes.Int, 1))
    phone.description = model.MultiLanguageTextType({"en": "Text"})

    def paste(copied: str, target: str):
        view = pane.attrsTreeView
        pane.openItem(phoneIndex(pane, pack))
        view.onOneItemCopy(rowOf(view, copied))
        pane.openItem(emailIndex(pane, pack))
        view.setCurrentIndex(rowOf(view, target))
        view.onPaste()
        assert not errors
        return email
    return paste


def test_paste_of_qualifiers_and_semantic_ids(paste, pack) -> None:  # noqa: F811
    email = paste("qualifier", "qualifier")
    [qualifier] = email.qualifier
    assert qualifier.type == "q" and qualifier.parent is email
    assert qualifier not in objectsOf(pack)["phone"].qualifier
    assert len(paste("supplemental_semantic_id",
                     "supplemental_semantic_id").supplemental_semantic_id) == 1


def test_paste_puts_no_object_where_text_goes(paste) -> None:
    """A reference as value of a property could not be saved."""
    email = paste("semantic_id", "value")
    assert (email.value, email.value_type) == ("semantic_id", str)  # the copied text


def test_paste_checks_the_items(paste, pane) -> None:  # noqa: F811
    email = paste("description", "embedded_data_specifications")
    assert email.embedded_data_specifications == []  # had the language codes
    view = pane.attrsTreeView
    view.onOneItemCopy(rowOf(view, "category"))
    assert not view._textFits(str)  # an empty attribute is not the text "None"


def test_adding_no_items_changes_nothing(pane, pack) -> None:  # noqa: F811
    """The dialog of an iterable attribute can be accepted while empty."""
    from aas_editor.settings.app_settings import ADD_ITEM_ROLE

    pane.openItem(phoneIndex(pane, pack))
    view = pane.attrsTreeView
    assert not view._setItemData(rowOf(view, "qualifier"), [], ADD_ITEM_ROLE)
    assert not pack.changed


def test_paste_of_qualifiers_in_a_file_tree_column(qapp, pack) -> None:  # noqa: F811
    from basyx.aas import model

    from aas_editor.models import PacksTable, PackTreeViewItem
    from aas_editor.settings.app_settings import DEFAULT_COLUMNS_IN_PACKS_TABLE
    from aas_editor.treeviews.treeview_pack import PackTreeView

    columns = [*DEFAULT_COLUMNS_IN_PACKS_TABLE, "qualifier", "description"]
    tree = PackTreeView()
    tree.setModelWithProxy(PacksTable(columns, PackTreeViewItem(None, None)))
    tree.add_pack_to_tree(pack)
    o = objectsOf(pack)
    o["submodel"].qualifier.add(model.Qualifier("q", model.datatypes.Int, 1))
    source = tree.indexOfObjects((pack, o["submodel"]))
    target = tree.indexOfObjects((pack, o["submodel"], o["info"]))
    tree.onOneItemCopy(source.siblingAtColumn(columns.index("qualifier")))
    tree.setCurrentIndex(target.siblingAtColumn(columns.index("description")))
    assert not tree.isPasteOk(tree.currentIndex())
    tree.setCurrentIndex(target.siblingAtColumn(columns.index("qualifier")))
    assert tree.isPasteOk(tree.currentIndex())
    tree.onPaste()
    [qualifier] = o["info"].qualifier
    assert qualifier.type == "q" and qualifier.parent is o["info"]
    tree.onUndo()
    assert not o["info"].qualifier


def test_file_renamed_and_deleted_comes_back(qapp) -> None:
    """The row brought back must show what the undone rename renames."""
    import io

    from aas_editor.models import DetailedInfoTable
    from aas_editor.models.table_standard import history
    from aas_editor.package import Package
    from aas_editor.settings import NOT_GIVEN
    from aas_editor.settings.app_settings import CLEAR_ROW_ROLE, NAME_ROLE
    from aas_editor_test.test_performance import newPackTreeView

    pack = Package()
    pack.fileStore.add_file("/a.txt", io.BytesIO(b"a"), "text/plain")
    tree = newPackTreeView()
    tree.add_pack_to_tree(pack)
    model = tree.sourceModel()
    pack_ = model.index(0, 0)
    group = next(index for row in range(model.rowCount(pack_))
                 if (index := model.index(row, 0, pack_)).data(NAME_ROLE) == "fileStore")
    detail = DetailedInfoTable(model.index(0, 0, group))
    name = next(index for row in range(detail.rowCount())
                if (index := detail.index(row, 1)).data(NAME_ROLE) == "name")
    assert detail.setData(name, "/b.txt", Qt.ItemDataRole.EditRole)
    assert model.setData(model.index(0, 0, group), NOT_GIVEN, CLEAR_ROW_ROLE)
    assert history.undo() and history.undo()
    assert list(pack.fileStore) == ["/a.txt"]
    assert model.index(0, 0, group).data(NAME_ROLE) == "/a.txt"


@pytest.fixture
def pasteOnValue(pane, pack, monkeypatch):  # noqa: F811
    """Paste on the value of the email made a property of the given type.

    Returns the email and the texts of the questions asked."""
    from PyQt6.QtWidgets import QMessageBox

    def paste(valueType: type, value, pasted, answer: str = "No"):
        asked = []

        def question(parent, title, text, *args):
            asked.append(text)
            return QMessageBox.StandardButton[answer]

        monkeypatch.setattr(QMessageBox, "question", question)
        email = objectsOf(pack)["email"]
        email.value = None
        email.value_type = valueType
        email.value = value
        pane.openItem(emailIndex(pane, pack))
        view = pane.attrsTreeView
        view.treeClipboard.clear()
        view.treeClipboard.append(pasted)
        view.setCurrentIndex(rowOf(view, "value"))
        view.onPaste()
        return email, asked
    return paste


def test_paste_of_text_on_a_number_can_be_cancelled(pasteOnValue, pack) -> None:  # noqa: F811,E501
    from basyx.aas.model import datatypes

    email, [text] = pasteOnValue(datatypes.Integer, 5, "abc", "No")
    assert "Integer" in text and "abc" in text and "String" in text
    assert (email.value, email.value_type) == (5, datatypes.Integer)
    assert not pack.changed


def test_paste_of_text_on_a_number_changes_the_type_if_wanted(
        pasteOnValue, pane) -> None:  # noqa: F811
    from basyx.aas.model import datatypes

    email, asked = pasteOnValue(datatypes.Integer, 5, "abc", "Yes")
    assert len(asked) == 1
    assert (email.value, email.value_type) == ("abc", datatypes.String)
    pane.attrsTreeView.onUndo()  # value and type: one step
    assert (email.value, email.value_type) == (5, datatypes.Integer)


@pytest.mark.parametrize("typeName, old, pasted, new", [
    ("Integer", 5, "42", 42),
    ("Integer", None, "42", 42),
    ("Double", 1.5, "2.5", 2.5),
    ("String", "a", 42, "42"),
])
def test_paste_that_fits_the_type_keeps_it(
        pasteOnValue, typeName, old, pasted, new) -> None:
    from basyx.aas.model import datatypes

    valueType = getattr(datatypes, typeName)
    email, asked = pasteOnValue(valueType, old, pasted)
    assert not asked
    assert (email.value, email.value_type) == (new, valueType)


def test_paste_of_plain_text_is_no_binary_value(pasteOnValue) -> None:
    """Python reads "not base64!!" as base64: it skips what does not belong."""
    from basyx.aas.model import datatypes

    old = datatypes.Base64Binary(b"old")
    email, asked = pasteOnValue(datatypes.Base64Binary, old, "not base64!!")
    assert len(asked) == 1 and email.value == old


@pytest.mark.parametrize("valueType, value, shown", [
    ("Integer", 5, "5"),
    ("Integer", None, ""),
    ("String", 5, "5"),  # the type was changed on its row: the number stayed
])
def test_edit_of_a_value_row_offers_no_type(
        pane, pack, monkeypatch, valueType, value, shown) -> None:  # noqa: F811
    from basyx.aas.model import datatypes

    from aas_editor.dialogs import EditObjDialog

    dialogs = []

    def accept(self):
        dialogs.append((type(self.inputWidget).__name__,
                        self.inputWidget.widget.text()))
        self.inputWidget.widget.setText("7")
        self.accept()
        return self.DialogCode.Accepted

    monkeypatch.setattr(EditObjDialog, "exec", accept)
    email = objectsOf(pack)["email"]
    email.value = None
    email.value_type = datatypes.Integer
    email.value = value
    email.value_type = getattr(datatypes, valueType)
    pane.openItem(emailIndex(pane, pack))
    pane.attrsTreeView.onEditCreate(None, rowOf(pane.attrsTreeView, "value"))
    assert dialogs == [("StandardInputWidget", shown)]
    assert email.value == email.value_type("7")
    assert email.value_type is getattr(datatypes, valueType)


def test_type_base64_is_refused_for_plain_text() -> None:
    from basyx.aas import model

    from aas_editor.models.table_standard import RefusedEdit, checkValueType

    prop = model.Property("p", model.datatypes.String, "not base64!!")
    with pytest.raises(RefusedEdit):
        checkValueType(prop, model.datatypes.Base64Binary)
