"""Edits through the tree models reach the real objects, in the right place."""
# QtWebEngineWidgets must be imported before the QApplication exists (qapp)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
import pytest
from PyQt6.QtCore import QModelIndex, Qt
from basyx.aas import model


def ref(value: str) -> model.ExternalReference:
    return model.ExternalReference((model.Key(model.KeyTypes.GLOBAL_REFERENCE, value),))


@pytest.fixture
def submodel(qapp) -> model.Submodel:
    props = [
        model.Property(f"p{i}", model.datatypes.String, value=f"v{i}") for i in range(4)
    ]
    return model.Submodel("urn:sm1", id_short="sm1", submodel_element=props)


@pytest.fixture
def packModel(submodel):
    from aas_editor.models import PacksTable, PackTreeViewItem
    from aas_editor.package import Package
    from aas_editor.settings import EXTENDED_COLUMNS_IN_PACK_TABLE
    from aas_editor.settings.app_settings import (
        ADD_ITEM_ROLE,
        DEFAULT_COLUMNS_IN_PACKS_TABLE,
    )

    pack = Package()
    pack.add(submodel)
    m = PacksTable(
        list(DEFAULT_COLUMNS_IN_PACKS_TABLE) + list(EXTENDED_COLUMNS_IN_PACK_TABLE),
        PackTreeViewItem(None, None),
    )
    m.setData(QModelIndex(), pack, ADD_ITEM_ROLE)
    return m


def find(m, obj) -> QModelIndex:
    from aas_editor.settings.app_settings import OBJECT_ROLE

    [index] = m.match(QModelIndex(), OBJECT_ROLE, obj, hits=1)
    return index


def attr(m, name: str) -> QModelIndex:
    from aas_editor.settings.app_settings import NAME_ROLE

    [index] = [
        m.index(r, 0)
        for r in range(m.rowCount())
        if m.index(r, 0).data(NAME_ROLE) == name
    ]
    return index


@pytest.fixture
def detail(packModel, submodel):
    from aas_editor.models import DetailedInfoTable

    return DetailedInfoTable(find(packModel, submodel))


def test_add_to_list_attribute_reaches_object(detail, submodel) -> None:
    from aas_editor.settings.app_settings import ADD_ITEM_ROLE

    eds = model.EmbeddedDataSpecification(
        ref("urn:ds"),
        model.DataSpecificationIEC61360(model.PreferredNameTypeIEC61360({"en": "x"})),
    )
    assert detail.setData(
        attr(detail, "embedded_data_specifications"), eds, ADD_ITEM_ROLE
    )
    assert submodel.embedded_data_specifications == [eds]


def test_constrained_list_add_edit_delete(packModel, submodel) -> None:
    from aas_editor.models import DetailedInfoTable
    from aas_editor.settings.app_settings import (
        ADD_ITEM_ROLE,
        CLEAR_ROW_ROLE,
        NOT_GIVEN,
    )

    submodel.semantic_id = ref("urn:sem")
    submodel.supplemental_semantic_id.extend([ref("urn:a"), ref("urn:b")])
    detail = DetailedInfoTable(find(packModel, submodel))
    values = lambda: [r.key[0].value for r in submodel.supplemental_semantic_id]
    listIndex = attr(detail, "supplemental_semantic_id")
    assert detail.setData(listIndex, ref("urn:c"), ADD_ITEM_ROLE), detail.lastErrorMsg
    assert values() == ["urn:a", "urn:b", "urn:c"]
    listIndex = attr(detail, "supplemental_semantic_id")
    assert detail.setData(
        detail.index(0, 0, listIndex), ref("urn:A"), Qt.ItemDataRole.EditRole
    )
    assert values() == ["urn:A", "urn:b", "urn:c"]
    assert detail.setData(detail.index(1, 0, listIndex), NOT_GIVEN, CLEAR_ROW_ROLE)
    assert values() == ["urn:A", "urn:c"]


def test_edit_of_equal_list_entry_changes_its_own_row(packModel, submodel) -> None:
    from aas_editor.models import DetailedInfoTable

    submodel.semantic_id = ref("urn:sem")
    submodel.supplemental_semantic_id.extend([ref("urn:a"), ref("urn:a")])
    detail = DetailedInfoTable(find(packModel, submodel))
    listIndex = attr(detail, "supplemental_semantic_id")
    assert detail.setData(
        detail.index(1, 0, listIndex), ref("urn:b"), Qt.ItemDataRole.EditRole
    )
    assert [r.key[0].value for r in submodel.supplemental_semantic_id] == [
        "urn:a",
        "urn:b",
    ]


def test_language_renamed_onto_existing_one_is_refused(packModel, submodel) -> None:
    from aas_editor.additional.classes import DictItem
    from aas_editor.models import DetailedInfoTable
    from aas_editor.settings.app_settings import OBJECT_ROLE

    submodel.description = model.MultiLanguageTextType({"en": "A", "de": "B"})
    detail = DetailedInfoTable(find(packModel, submodel))
    description = attr(detail, "description")
    [en] = [
        detail.index(r, 0, description)
        for r in range(detail.rowCount(description))
        if detail.index(r, 0, description).data(OBJECT_ROLE).key == "en"
    ]
    assert not detail.setData(en, DictItem("de", "C"), Qt.ItemDataRole.EditRole)
    assert "Key already exists: de" in detail.lastErrorMsg
    assert dict(submodel.description) == {"en": "A", "de": "B"}
    assert en.data(OBJECT_ROLE) == ("en", "A")


def test_language_rows_add_delete_and_undo(packModel, submodel) -> None:
    from aas_editor.additional.classes import DictItem
    from aas_editor.models import DetailedInfoTable
    from aas_editor.models.table_standard import history
    from aas_editor.settings.app_settings import (
        ADD_ITEM_ROLE,
        CLEAR_ROW_ROLE,
        NOT_GIVEN,
    )

    texts = model.MultiLanguageTextType({"en": "ACME", "de": "ACME GmbH"})
    mlp = model.MultiLanguageProperty("Manufacturer", value=texts)
    submodel.submodel_element.add(mlp)
    detail = DetailedInfoTable(find(packModel, mlp))
    value = attr(detail, "value")
    assert detail.setData(value, DictItem("fr", "ACME SA"), ADD_ITEM_ROLE), (
        detail.lastErrorMsg
    )
    assert dict(mlp.value) == {"en": "ACME", "de": "ACME GmbH", "fr": "ACME SA"}
    assert detail.setData(detail.index(1, 0, value), NOT_GIVEN, CLEAR_ROW_ROLE), (
        detail.lastErrorMsg
    )
    assert dict(mlp.value) == {"en": "ACME", "fr": "ACME SA"}
    assert history.undo()
    assert list(mlp.value.items()) == [
        ("en", "ACME"), ("de", "ACME GmbH"), ("fr", "ACME SA")
    ]
    assert history.undo()
    assert dict(mlp.value) == {"en": "ACME", "de": "ACME GmbH"}


def test_language_added_twice_is_refused(packModel, submodel) -> None:
    from aas_editor.additional.classes import DictItem
    from aas_editor.models import DetailedInfoTable
    from aas_editor.settings.app_settings import ADD_ITEM_ROLE

    submodel.description = model.MultiLanguageTextType({"en": "A", "de": "B"})
    detail = DetailedInfoTable(find(packModel, submodel))
    description = attr(detail, "description")
    assert not detail.setData(description, DictItem("de", "C"), ADD_ITEM_ROLE)
    assert "Key already exists: de" in detail.lastErrorMsg
    assert dict(submodel.description) == {"en": "A", "de": "B"}
    assert detail.rowCount(description) == 2


def test_typed_none_text_is_kept_in_item_pane(packModel, submodel) -> None:
    from aas_editor.models import DetailedInfoTable
    from aas_editor.settings.app_settings import VALUE_COLUMN

    p0 = next(iter(submodel.submodel_element))
    detail = DetailedInfoTable(find(packModel, p0))
    value = attr(detail, "value").siblingAtColumn(VALUE_COLUMN)
    assert detail.setData(value, "None", Qt.ItemDataRole.EditRole)
    assert p0.value == "None"


def test_typed_none_text_is_kept_in_file_tree(packModel, submodel) -> None:
    p0 = next(iter(submodel.submodel_element))
    column = packModel._columns.index("value")
    assert packModel.setData(
        find(packModel, p0).siblingAtColumn(column), "None", Qt.ItemDataRole.EditRole
    )
    assert p0.value == "None"


def test_failed_replace_keeps_original(packModel, submodel) -> None:
    index = find(packModel, submodel.get_referable("p1"))
    duplicate = model.Property("p2", model.datatypes.String, value="dup")
    assert not packModel.setData(index, duplicate, Qt.ItemDataRole.EditRole)
    assert [e.id_short for e in submodel.submodel_element] == ["p0", "p1", "p2", "p3"]


def test_replace_keeps_position(packModel, submodel) -> None:
    index = find(packModel, submodel.get_referable("p1"))
    new = model.Property("p1new", model.datatypes.String, value="x")
    assert packModel.setData(index, new, Qt.ItemDataRole.EditRole)
    assert [e.id_short for e in submodel.submodel_element] == [
        "p0",
        "p1new",
        "p2",
        "p3",
    ]


def test_replace_in_submodel_element_list_keeps_order(qapp) -> None:
    from aas_editor.models.table_standard import StandardTable  # noqa: F401
    from aas_editor.package import Package  # noqa: F401

    items = [
        model.Property(None, model.datatypes.String, value=f"e{i}") for i in range(3)
    ]
    sml = model.SubmodelElementList(
        "list",
        model.Property,
        value_type_list_element=model.datatypes.String,
        value=items,
    )
    sm = model.Submodel("urn:sm2", submodel_element=[sml])
    from aas_editor.models import PacksTable, PackTreeViewItem
    from aas_editor.settings import EXTENDED_COLUMNS_IN_PACK_TABLE
    from aas_editor.settings.app_settings import (
        ADD_ITEM_ROLE,
        DEFAULT_COLUMNS_IN_PACKS_TABLE,
    )

    pack = Package()
    pack.add(sm)
    m = PacksTable(
        list(DEFAULT_COLUMNS_IN_PACKS_TABLE) + list(EXTENDED_COLUMNS_IN_PACK_TABLE),
        PackTreeViewItem(None, None),
    )
    m.setData(QModelIndex(), pack, ADD_ITEM_ROLE)
    new = model.Property(None, model.datatypes.String, value="E1")
    assert m.setData(find(m, items[1]), new, Qt.ItemDataRole.EditRole), m.lastErrorMsg
    assert [e.value for e in sml.value] == ["e0", "E1", "e2"]


class TestWholeRowSelection:
    """The Detail tab selects whole rows: one row is several selected cells."""

    @pytest.fixture
    def view(self, detail, submodel):
        from PyQt6.QtCore import QItemSelectionModel

        from aas_editor.treeviews.base import TreeView

        view = TreeView()
        view.setModel(detail)
        row = attr(detail, "id_short")
        view.selectionModel().select(
            row,
            QItemSelectionModel.SelectionFlag.Select
            | QItemSelectionModel.SelectionFlag.Rows,
        )
        assert len(view.selectedIndexes()) > 1
        return view

    def test_delete_acts_once(self, view, monkeypatch) -> None:
        done = []
        monkeypatch.setattr(view, "onOneItemDelClear", done.append)
        monkeypatch.setattr(
            view, "onMultipleDelClear", lambda indexes: done.extend(indexes)
        )
        view.onDelClear()
        assert len(done) == 1 and done[0].column() == 0

    def test_copy_acts_once(self, view, monkeypatch) -> None:
        done = []
        monkeypatch.setattr(view, "onOneItemCopy", done.append)
        monkeypatch.setattr(
            view, "onMultipleItemsCopy", lambda indexes: done.extend(indexes)
        )
        view.onCopy()
        assert len(done) == 1 and done[0].column() == 0


def test_copy_of_rows_without_value_copies_only_text(detail) -> None:
    from aas_editor.treeviews.base import TreeView

    view = TreeView()
    view.setModel(detail)
    view.onMultipleItemsCopy([attr(detail, "category"), attr(detail, "administration")])
    view.isPasteOk(attr(detail, "id_short"))  # an empty list raised IndexError
    assert [] not in view.treeClipboard.objects


def test_language_row_opens_in_dialog(packModel, submodel) -> None:
    from aas_editor.dialogs import EditObjDialog
    from aas_editor.models import DetailedInfoTable
    from aas_editor.settings.app_settings import OBJECT_ROLE

    submodel.description = model.MultiLanguageTextType({"en": "hello"})
    detail = DetailedInfoTable(find(packModel, submodel))
    row = detail.index(0, 0, attr(detail, "description"))
    dialog = EditObjDialog(
        type(row.data(OBJECT_ROLE)), None, objVal=row.data(OBJECT_ROLE)
    )
    assert dialog.inputWidget.getObj2add() == ("en", "hello")


class TestUserError:
    """A broken AAS rule gets a plain warning, a bug the error box to report it."""

    @staticmethod
    def message(raise_in: str, error: str) -> str:
        return (
            "Error occurred while setting X: boom\n\n"
            "Traceback (most recent call last):\n"
            '  File "/app/aas_editor/models/table_standard.py", line 1, in setData\n'
            "    self.setChangedData(index, value)\n"
            f'  File "{raise_in}", line 2, in f\n'
            "    raise\n"
            f"{error}: boom\n"
        )

    def test_rule_broken_in_basyx(self) -> None:
        from aas_editor.treeviews.base import isUserError

        basyx = "/venv/site-packages/basyx/aas/model/provider.py"
        assert isUserError(self.message(basyx, "KeyError"))
        assert isUserError(self.message(basyx, "ValueError"))
        assert isUserError(self.message(
            "/app/x.py", "basyx.aas.model.base.AASConstraintViolation"))

    def test_value_of_wrong_type(self, packModel, submodel) -> None:
        from aas_editor.treeviews.base import isUserError

        prop = model.Property("n", model.datatypes.Int, 1)
        submodel.submodel_element.add(prop)
        cell = find(packModel, prop).siblingAtColumn(packModel._columns.index("value"))
        assert not packModel.setData(cell, "text", Qt.ItemDataRole.EditRole)
        assert prop.value == 1
        assert isUserError(packModel.lastErrorMsg)

    def test_bug_in_app(self) -> None:
        from aas_editor.treeviews.base import isUserError

        assert not isUserError(self.message("/app/aas_editor/x.py", "KeyError"))
        assert not isUserError(self.message(
            "/venv/site-packages/basyx/aas/model/base.py", "AttributeError"))


class TestCommitData:
    """An edit in a cell marks the file changed only if it changed something."""

    @pytest.fixture
    def commit(self, detail, monkeypatch):
        from PyQt6.QtWidgets import QMessageBox

        from aas_editor.settings.app_settings import VALUE_COLUMN
        from aas_editor.treeviews.base import TreeView

        monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
        view = TreeView()
        view.setModel(detail)
        index = attr(detail, "id_short").siblingAtColumn(VALUE_COLUMN)
        view.setCurrentIndex(index)
        view.openPersistentEditor(index)
        editor = view.indexWidget(index)

        def commit(text: str) -> None:
            editor.setText(text)
            view.commitData(editor)

        return commit

    def test_refused_value_leaves_file_unchanged(self, commit, detail) -> None:
        commit("1 not an idShort")
        assert not detail.package.changed

    def test_unchanged_value_leaves_file_unchanged(self, commit, detail,
                                                   submodel) -> None:
        from aas_editor.models.table_standard import history

        steps = list(history.undoSteps)
        commit(submodel.id_short)
        assert not detail.package.changed
        assert list(history.undoSteps) == steps

    def test_accepted_value_marks_file_changed(self, commit, detail, submodel) -> None:
        commit("renamed")
        assert submodel.id_short == "renamed"
        assert detail.package.changed


def test_dialog_edit_replaces_rows_in_view(packModel, submodel) -> None:
    """Edits come from the value column: rows hang below column 0 only."""
    from PyQt6.QtCore import QPersistentModelIndex

    from aas_editor.models import DetailedInfoTable
    from aas_editor.models.search_proxy_model import SearchProxyModel
    from aas_editor.settings.app_settings import VALUE_COLUMN

    submodel.description = model.MultiLanguageTextType({"en": "A", "de": "B"})
    detail = DetailedInfoTable(find(packModel, submodel))
    proxy = SearchProxyModel(detail)
    description = proxy.mapFromSource(attr(detail, "description"))
    assert proxy.rowCount(description) == 2
    oldRow = QPersistentModelIndex(detail.index(0, 0, attr(detail, "description")))
    assert proxy.setData(
        description.siblingAtColumn(VALUE_COLUMN),
        model.MultiLanguageTextType({"en": "C"}), Qt.ItemDataRole.EditRole
    )
    assert proxy.rowCount(description) == 1
    assert not oldRow.isValid()  # its item is deleted: used again, it may crash


def test_edit_of_row_never_shown_adds_no_empty_rows(packModel, submodel) -> None:
    from aas_editor.models import DetailedInfoTable
    from aas_editor.models.search_proxy_model import SearchProxyModel

    submodel.description = model.MultiLanguageTextType({"en": "A"})
    detail = DetailedInfoTable(find(packModel, submodel))
    proxy = SearchProxyModel(detail)
    proxy.rowCount()  # the proxy knows the top rows, not those of description
    index = attr(detail, "description")
    value = model.MultiLanguageTextType({"en": "A", "de": "B"})
    assert detail.setData(index, value, Qt.ItemDataRole.EditRole)
    assert proxy.rowCount(proxy.mapFromSource(index)) == 2


@pytest.fixture
def languages(packModel, submodel):
    """(model, index of the description) of a submodel with two languages."""
    from aas_editor.models import DetailedInfoTable

    submodel.description = model.MultiLanguageTextType({"en": "A", "de": "B"})
    detail = DetailedInfoTable(find(packModel, submodel))
    return detail, attr(detail, "description")


def test_undo_delete_of_first_of_two_languages(languages, submodel) -> None:
    """The set must never be empty, not even while the row is put back."""
    from aas_editor.models.table_standard import history
    from aas_editor.settings.app_settings import CLEAR_ROW_ROLE, NOT_GIVEN

    detail, description = languages
    assert detail.setData(detail.index(0, 0, description), NOT_GIVEN, CLEAR_ROW_ROLE)
    assert dict(submodel.description) == {"de": "B"}
    assert history.undo()
    assert list(submodel.description.items()) == [("en", "A"), ("de", "B")]


def test_renamed_language_keeps_its_place(languages, submodel) -> None:
    from aas_editor.additional.classes import DictItem

    detail, description = languages
    row = detail.index(0, 0, description)
    assert detail.setData(row, DictItem("fr", "A"), Qt.ItemDataRole.EditRole)
    assert list(submodel.description.items()) == [("fr", "A"), ("de", "B")]


def test_only_language_can_be_renamed(languages, submodel) -> None:
    from aas_editor.additional.classes import DictItem

    detail, description = languages
    del submodel.description["de"]
    row = detail.index(0, 0, description)
    assert detail.setData(row, DictItem("fr", "A"), Qt.ItemDataRole.EditRole), (
        detail.lastErrorMsg)
    assert dict(submodel.description) == {"fr": "A"}


def test_refused_language_keeps_the_old_text(languages, submodel) -> None:
    from aas_editor.additional.classes import DictItem
    from aas_editor.settings.app_settings import OBJECT_ROLE

    detail, description = languages
    row = detail.index(0, 0, description)
    for refused in (DictItem("not a tag", "A"), DictItem("en", "")):
        assert not detail.setData(row, refused, Qt.ItemDataRole.EditRole)
        assert dict(submodel.description) == {"en": "A", "de": "B"}
        assert row.data(OBJECT_ROLE) == ("en", "A")


def values(refs) -> list:
    return [r.key[0].value for r in refs]


@pytest.mark.parametrize("column", ["file tree", "item pane"])
def test_undo_of_cleared_supplemental_semantic_ids(packModel, submodel,
                                                   column: str) -> None:
    """basyx keeps the list object and changes its content."""
    from aas_editor.models import DetailedInfoTable
    from aas_editor.models.table_standard import history

    submodel.semantic_id = ref("urn:sem")
    submodel.supplemental_semantic_id.extend([ref("urn:a"), ref("urn:b")])
    if column == "file tree":
        m = packModel
        index = find(m, submodel).siblingAtColumn(
            m._columns.index("supplemental_semantic_id"))
    else:
        m = DetailedInfoTable(find(packModel, submodel))
        index = attr(m, "supplemental_semantic_id")
    assert m.setData(index, (), Qt.ItemDataRole.EditRole), m.lastErrorMsg
    assert values(submodel.supplemental_semantic_id) == []
    assert history.undo()
    assert values(submodel.supplemental_semantic_id) == ["urn:a", "urn:b"]
    assert history.redo()
    assert values(submodel.supplemental_semantic_id) == []


def test_cleared_containers_can_be_filled_again(packModel, submodel) -> None:
    from aas_editor.models import DetailedInfoTable
    from aas_editor.models.table_standard import history
    from aas_editor.settings.app_settings import ADD_ITEM_ROLE, CLEAR_ROW_ROLE

    def qualifier(type_: str) -> model.Qualifier:
        return model.Qualifier(type_, model.datatypes.String, "x")

    old = [qualifier("a"), qualifier("b")]
    for q in old:
        submodel.qualifier.add(q)
    eds = model.EmbeddedDataSpecification(
        ref("urn:ds"),
        model.DataSpecificationIEC61360(model.PreferredNameTypeIEC61360({"en": "x"})),
    )
    submodel.embedded_data_specifications.append(eds)
    detail = DetailedInfoTable(find(packModel, submodel))
    for name, new in (("qualifier", qualifier("a")),
                      ("embedded_data_specifications", eds)):
        assert detail.setData(attr(detail, name), (), CLEAR_ROW_ROLE)
        assert len(getattr(submodel, name)) == 0
        assert detail.setData(attr(detail, name), new, ADD_ITEM_ROLE), (
            detail.lastErrorMsg)
        assert list(getattr(submodel, name)) == [new]
    assert submodel.qualifier in submodel.namespace_element_sets
    while history.undo():
        pass
    assert list(submodel.qualifier) == old
    assert submodel.embedded_data_specifications == [eds]


@pytest.mark.parametrize("name, obj", [
    ("submodel", lambda: model.AssetAdministrationShell(
        model.AssetInformation(global_asset_id="urn:asset"), "urn:shell",
        submodel={model.ModelReference(
            (model.Key(model.KeyTypes.SUBMODEL, "urn:sm1"),), model.Submodel)})),
    ("is_case_of", lambda: model.ConceptDescription(
        "urn:cd", is_case_of={ref("urn:case")})),
])
def test_cleared_references_can_be_filled_again(packModel, submodel, name, obj) -> None:
    from aas_editor.models import DetailedInfoTable
    from aas_editor.models.table_standard import history
    from aas_editor.settings.app_settings import ADD_ITEM_ROLE, CLEAR_ROW_ROLE
    from aas_editor.utils.util import getDefaultVal

    obj = obj()
    group = "shells" if name == "submodel" else "concept_descriptions"
    assert packModel.setData(groupOf(packModel, group), obj, ADD_ITEM_ROLE)
    [reference] = getattr(obj, name)
    detail = DetailedInfoTable(find(packModel, obj))
    default = getDefaultVal(type(obj), name)
    assert detail.setData(attr(detail, name), default, CLEAR_ROW_ROLE)
    assert getattr(obj, name) == set()  # was None: Add stayed disabled
    assert detail.setData(attr(detail, name), reference, ADD_ITEM_ROLE)
    assert getattr(obj, name) == {reference}
    assert history.undo() and history.undo()
    assert getattr(obj, name) == {reference}


def test_rows_of_a_list_are_numbered_by_place(packModel, submodel) -> None:
    from aas_editor.models import DetailedInfoTable
    from aas_editor.models.table_standard import history
    from aas_editor.settings.app_settings import ADD_ITEM_ROLE, CLEAR_ROW_ROLE, \
        NAME_ROLE, NOT_GIVEN

    submodel.semantic_id = ref("urn:main")
    submodel.supplemental_semantic_id.extend(ref(f"urn:{i}") for i in range(3))
    detail = DetailedInfoTable(find(packModel, submodel))
    parent = attr(detail, "supplemental_semantic_id")

    def names() -> list:
        return [detail.index(row, 0, parent).data(NAME_ROLE)
                for row in range(detail.rowCount(parent))]

    numbered = [f"ExternalReference {i}" for i in range(4)]
    assert names() == numbered[:3]
    assert detail.setData(detail.index(0, 0, parent), NOT_GIVEN, CLEAR_ROW_ROLE)
    assert names() == numbered[:2]
    assert history.undo() and names() == numbered[:3]
    assert detail.setData(parent, ref("urn:3"), ADD_ITEM_ROLE)
    assert names() == numbered


def test_refused_set_content_keeps_the_old(packModel, submodel) -> None:
    from aas_editor.models import DetailedInfoTable

    old = model.Qualifier("a", model.datatypes.String, "x")
    submodel.qualifier.add(old)
    detail = DetailedInfoTable(find(packModel, submodel))
    twice = [model.Qualifier("b", model.datatypes.String, v) for v in "xy"]
    assert not detail.setData(
        attr(detail, "qualifier"), twice, Qt.ItemDataRole.EditRole)
    assert list(submodel.qualifier) == [old]


@pytest.fixture
def elementList(packModel, submodel) -> model.SubmodelElementList:
    sml = model.SubmodelElementList(
        "list", model.Property, value_type_list_element=model.datatypes.String,
        value=[model.Property(None, model.datatypes.String, v,
                              semantic_id=ref("urn:sem")) for v in "abc"])
    submodel.submodel_element.add(sml)
    return sml


@pytest.mark.parametrize("semanticId", [None, "urn:other"])
def test_semantic_id_edit_keeps_list_order(packModel, elementList,
                                           semanticId: str) -> None:
    """basyx takes the element out and adds it at the end, or, if a rule refuses
    the new semantic id (all in a list have the same), not at all."""
    from aas_editor.models import DetailedInfoTable
    from aas_editor.models.table_standard import history

    first = elementList.value[0]
    detail = DetailedInfoTable(find(packModel, first))
    done = detail.setData(attr(detail, "semantic_id"),
                          semanticId and ref(semanticId), Qt.ItemDataRole.EditRole)
    assert done == (semanticId is None)
    assert [e.value for e in elementList.value] == ["a", "b", "c"]
    assert first.parent is elementList
    if done:
        assert history.undo()
        assert [e.value for e in elementList.value] == ["a", "b", "c"]
    assert first.semantic_id == ref("urn:sem")


@pytest.mark.parametrize("view", ["file tree", "item pane"])
def test_renamed_element_keeps_its_place(packModel, submodel, view: str) -> None:
    from aas_editor.models import DetailedInfoTable

    p0 = submodel.get_referable("p0")
    if view == "file tree":
        m = packModel
        index = find(m, p0).siblingAtColumn(m._columns.index("id_short"))
    else:
        m = DetailedInfoTable(find(packModel, p0))
        index = attr(m, "id_short")
    assert m.setData(index, "renamed", Qt.ItemDataRole.EditRole), m.lastErrorMsg
    assert [e.id_short for e in submodel.submodel_element] == [
        "renamed", "p1", "p2", "p3"]


def test_value_of_other_type_changes_its_own_value_type(packModel, submodel) -> None:
    """Not that of the element which has the qualifier."""
    from aas_editor.models import DetailedInfoTable
    from aas_editor.settings.app_settings import NAME_ROLE

    p0 = model.Property("num", model.datatypes.Int, 5, qualifier=[
        model.Qualifier("q", model.datatypes.Int, 1)])
    submodel.submodel_element.add(p0)
    detail = DetailedInfoTable(find(packModel, p0))
    qualifier = detail.index(0, 0, attr(detail, "qualifier"))
    [value] = [detail.index(r, 0, qualifier) for r in range(detail.rowCount(qualifier))
               if detail.index(r, 0, qualifier).data(NAME_ROLE) == "value"]
    assert detail.setData(value, "text", Qt.ItemDataRole.EditRole), detail.lastErrorMsg
    [q] = p0.qualifier
    assert (q.value, q.value_type) == ("text", str)
    assert (p0.value, p0.value_type) == (5, model.datatypes.Int)


def test_equal_entry_of_a_set_is_refused(packModel) -> None:
    """The set would not change, but undo would take out the only entry."""
    from aas_editor.models import DetailedInfoTable
    from aas_editor.settings.app_settings import ADD_ITEM_ROLE, OBJECT_ROLE
    from aas_editor.treeviews.base import isUserError

    cd = model.ConceptDescription("urn:cd", {ref("urn:a"), ref("urn:b")})
    packModel.addItem(cd, groupOf(packModel, "concept_descriptions"))
    detail = DetailedInfoTable(find(packModel, cd))
    cases = attr(detail, "is_case_of")
    assert not detail.setData(cases, ref("urn:a"), ADD_ITEM_ROLE)
    assert isUserError(detail.lastErrorMsg)
    first = detail.index(0, 0, cases)
    second = detail.index(1, 0, cases)
    same = ref(second.data(OBJECT_ROLE).key[0].value)
    assert not detail.setData(first, same, Qt.ItemDataRole.EditRole)
    assert detail.rowCount(cases) == 2
    assert cd.is_case_of == {ref("urn:a"), ref("urn:b")}


def groupOf(packModel, name: str) -> QModelIndex:
    from aas_editor.settings.app_settings import NAME_ROLE

    pack = packModel.index(0, 0)
    return next(packModel.index(row, 0, pack) for row in range(packModel.rowCount(pack))
                if packModel.index(row, 0, pack).data(NAME_ROLE) == name)


def test_delete_of_required_attribute_is_no_bug_report(detail, submodel) -> None:
    from aas_editor.settings.app_settings import CLEAR_ROW_ROLE, NOT_GIVEN
    from aas_editor.treeviews.base import isUserError

    assert not detail.setData(attr(detail, "id"), NOT_GIVEN, CLEAR_ROW_ROLE)
    assert submodel.id == "urn:sm1"
    assert "id is required" in detail.lastErrorMsg
    assert isUserError(detail.lastErrorMsg)


def test_edit_of_immutable_object_is_no_bug_report(packModel, submodel) -> None:
    from aas_editor.models import DetailedInfoTable
    from aas_editor.settings.app_settings import ADD_ITEM_ROLE
    from aas_editor.treeviews.base import isUserError

    submodel.semantic_id = ref("urn:sem")
    detail = DetailedInfoTable(find(packModel, submodel))
    keys = detail.index(0, 0, attr(detail, "semantic_id"))
    value = detail.index(1, 0, detail.index(0, 0, keys))
    assert not detail.setData(value, "urn:x", Qt.ItemDataRole.EditRole)
    assert isUserError(detail.lastErrorMsg), detail.lastErrorMsg
    key = model.Key(model.KeyTypes.GLOBAL_REFERENCE, "urn:y")
    assert not detail.setData(keys, key, ADD_ITEM_ROLE)
    assert isUserError(detail.lastErrorMsg), detail.lastErrorMsg


def test_reload_of_a_group_lists_only_its_type(packModel, submodel) -> None:
    from aas_editor.settings.app_settings import NOT_GIVEN, OBJECT_ROLE, UPDATE_ROLE

    packModel.addItem(model.ConceptDescription("urn:cd"),
                      groupOf(packModel, "concept_descriptions"))
    group = groupOf(packModel, "submodels")
    packModel.setData(group, NOT_GIVEN, UPDATE_ROLE)
    assert [packModel.index(row, 0, group).data(OBJECT_ROLE)
            for row in range(packModel.rowCount(group))] == [submodel]


def test_undo_after_reload_changes_the_same_submodel(packModel) -> None:
    """A set may list its objects in another order than they were added."""
    from aas_editor.models.table_standard import history
    from aas_editor.settings.app_settings import NOT_GIVEN, UPDATE_ROLE

    added = [model.Submodel(f"urn:n{i}", id_short=f"N{i}") for i in range(8)]
    for sm in added:
        packModel.addItem(sm, groupOf(packModel, "submodels"))
    column = packModel._columns.index("id_short")
    for sm in added:
        assert packModel.setData(
            find(packModel, sm).siblingAtColumn(column), f"{sm.id_short}x",
            Qt.ItemDataRole.EditRole)
    packModel.setData(packModel.index(0, 0), NOT_GIVEN, UPDATE_ROLE)
    for sm in added:
        assert history.undo()
    assert [sm.id_short for sm in added] == [f"N{i}" for i in range(8)]


class TestCellEditor:
    """Opening a cell's editor and leaving it changes nothing."""

    @pytest.fixture
    def cell(self, packModel, submodel):
        from PyQt6.QtWidgets import QStyleOptionViewItem

        from aas_editor.settings.app_settings import VALUE_COLUMN
        from aas_editor.treeviews import AttrsTreeView

        self.view = AttrsTreeView()
        self.packModel = packModel
        self.submodel = submodel

        def cell(element, *names: str):
            if element.parent is None:
                submodel.submodel_element.add(element)
            self.view.newPackItem(find(packModel, element))
            m = self.view.model()
            index = QModelIndex()
            for name in names:
                index = next(m.index(row, 0, index) for row in range(m.rowCount(index))
                             if m.index(row, 0, index).data() == name)
            index = index.siblingAtColumn(VALUE_COLUMN)
            delegate = self.view.itemDelegate()
            editor = delegate.createEditor(
                self.view.viewport(), QStyleOptionViewItem(), index)
            delegate.setEditorData(editor, index)
            return editor, lambda: delegate.setModelData(editor, m, index)
        return cell

    @pytest.fixture
    def content(self):
        types = model.DataTypeIEC61360
        content = model.DataSpecificationIEC61360(
            model.PreferredNameTypeIEC61360({"en": "x"}), data_type=types.STRING)
        return content, model.Property(
            "typed", model.datatypes.String, embedded_data_specifications=[
                model.EmbeddedDataSpecification(ref("urn:ds"), content)])

    PATH = ("embedded_data_specifications", "EmbeddedDataSpecification 0",
            "data_specification_content", "data_type")

    def test_enum_with_many_members(self, cell, content) -> None:
        from aas_editor.models.table_standard import history

        content, element = content
        editor, commit = cell(element, *self.PATH)
        commit()
        assert content.data_type is model.DataTypeIEC61360.STRING
        assert not history.undoSteps
        editor.setEditText("no such type")
        commit()
        assert content.data_type is model.DataTypeIEC61360.STRING
        editor.setEditText("boolean")
        commit()
        assert content.data_type is model.DataTypeIEC61360.BOOLEAN

    @pytest.mark.parametrize("type_, value", [
        (model.datatypes.Byte, 5), (model.datatypes.Int, 5),
        (model.datatypes.AnyURI, "urn:x")])
    def test_value_of_a_datatype_class(self, cell, type_: type, value) -> None:
        from aas_editor.models.table_standard import history

        _, commit = cell(model.Property("typed", type_, type_(value)), "value")
        commit()
        assert not history.undoSteps


def test_set_stays_a_set(packModel, submodel) -> None:
    """The dialog hands over a list for an Iterable attribute."""
    from aas_editor.models import DetailedInfoTable

    target = model.ModelReference(
        (model.Key(model.KeyTypes.SUBMODEL, "urn:x"),), model.Submodel)
    extension = model.Extension("e")
    submodel.extension.add(extension)
    detail = DetailedInfoTable(find(packModel, submodel))
    row = detail.index(0, 0, attr(detail, "extension"))
    [refersTo] = [detail.index(r, 0, row) for r in range(detail.rowCount(row))
                  if detail.index(r, 0, row).data() == "refers_to"]
    extension.refers_to = set()
    assert detail.setData(refersTo, [target, target], Qt.ItemDataRole.EditRole)
    assert extension.refers_to == {target}
    assert detail.rowCount(refersTo) == 1


def test_unchanged_name_is_accepted(packModel, submodel) -> None:
    """OK in the dialog without a change is no name conflict with itself."""
    from aas_editor.models import DetailedInfoTable

    submodel.qualifier.add(model.Qualifier(
        "q", model.datatypes.Int, 1, semantic_id=ref("urn:q")))
    detail = DetailedInfoTable(find(packModel, submodel))
    row = detail.index(0, 0, attr(detail, "qualifier"))
    for r in range(detail.rowCount(row)):
        index = detail.index(r, 0, row)
        same = {"type": "q", "semantic_id": ref("urn:q")}.get(index.data())
        if same is not None:
            assert detail.setData(index, same, Qt.ItemDataRole.EditRole), (
                detail.lastErrorMsg)


def test_element_named_like_an_attribute_has_an_element_type(
        packModel, submodel) -> None:
    from aas_editor.settings.app_settings import TYPE_CHECK_ROLE, TYPE_HINT_ROLE

    element = model.Property("description", model.datatypes.String)
    submodel.submodel_element.add(element)
    index = find(packModel, element)
    assert index.data(TYPE_HINT_ROLE) is model.SubmodelElement
    assert index.data(TYPE_CHECK_ROLE)


def test_version_is_kept_while_there_is_a_revision(qapp) -> None:
    """basyx takes a revision without a version, but cannot read it back."""
    from basyx.aas.model import AdministrativeInformation

    from aas_editor.models.table_standard import RefusedEdit, replaceAttr

    info = AdministrativeInformation("1", "0")
    with pytest.raises(RefusedEdit):
        replaceAttr(info, "version", None)
    assert info.version == "1"
    replaceAttr(info, "revision", None)
    replaceAttr(info, "version", None)
    assert info.version is None


def test_text_is_not_pasted_as_part_of_a_duration(packModel, submodel) -> None:
    """Its fields have no annotation: a text there made every save fail."""
    from aas_editor.models import DetailedInfoTable
    from aas_editor.settings.app_settings import VALUE_COLUMN
    from aas_editor.treeviews.base import TreeView

    duration = model.datatypes.Duration(days=1)
    prop = model.Property("dur", model.datatypes.Duration, duration)
    submodel.submodel_element.add(prop)
    detail = DetailedInfoTable(find(packModel, prop))
    view = TreeView()
    view.setModel(detail)
    value = attr(detail, "value")
    [years] = [index for row in range(detail.rowCount(value))
               if (index := detail.index(row, 0, value)).data() == "years"]
    view.setCurrentIndex(years.siblingAtColumn(VALUE_COLUMN))
    view.treeClipboard.append("text")
    assert not view.isPasteOk(view.currentIndex())
    view.onPaste()
    assert prop.value.years == 0


def test_edit_that_hides_its_row_marks_the_file_changed(packModel, submodel) -> None:
    """Else closing the file would not offer to save the edit."""
    from aas_editor.settings.app_settings import NAME_ROLE, PACKAGE_ROLE
    from aas_editor.treeviews.treeview_pack import PackTreeView

    view = PackTreeView()
    view.setModelWithProxy(packModel)
    pack = packModel.index(0, 0).data(PACKAGE_ROLE)
    column = packModel._columns.index("id_short")
    view.model().search("sm1", [0], filter=True)
    cell = view.model().mapFromSource(find(packModel, submodel)).siblingAtColumn(column)
    view.setCurrentIndex(cell)
    view.openPersistentEditor(cell)
    editor = view.indexWidget(cell)
    editor.setText("other")
    pack.changed = False
    view.commitData(editor)
    assert submodel.id_short == "other"
    assert view.currentIndex().data(NAME_ROLE) != "other"
    assert pack.changed


class TestUnreadableEdits:
    """basyx accepts these edits, but cannot open the saved file again."""

    @staticmethod
    def refused(m, obj, name: str, value: object) -> bool:
        from aas_editor.models import DetailedInfoTable
        from aas_editor.treeviews.base import isUserError

        inTree = m.setData(find(m, obj).siblingAtColumn(m._columns.index(name)),
                           value, Qt.ItemDataRole.EditRole)
        detail = DetailedInfoTable(find(m, obj))
        inPane = detail.setData(attr(detail, name), value, Qt.ItemDataRole.EditRole)
        assert inTree == inPane
        assert inTree or isUserError(m.lastErrorMsg) and isUserError(detail.lastErrorMsg)
        return not inTree

    def test_id_of_another_object(self, packModel, submodel) -> None:
        from aas_editor.settings.app_settings import PACKAGE_ROLE

        packModel.index(0, 0).data(PACKAGE_ROLE).add(model.ConceptDescription("urn:cd"))
        assert self.refused(packModel, submodel, "id", "urn:cd")
        assert submodel.id == "urn:sm1"
        assert not self.refused(packModel, submodel, "id", "urn:new")

    def test_supplemental_semantic_id_alone(self, packModel, submodel) -> None:
        assert self.refused(
            packModel, submodel, "supplemental_semantic_id", [ref("urn:a")])
        submodel.semantic_id = ref("urn:s")
        assert not self.refused(
            packModel, submodel, "supplemental_semantic_id", [ref("urn:a")])

    def test_value_type_the_value_does_not_fit(self, packModel, submodel) -> None:
        prop = submodel.get_referable("p0")
        assert self.refused(packModel, prop, "value_type", model.datatypes.Date)
        assert prop.value_type is model.datatypes.String
        prop.value = "5"
        assert not self.refused(packModel, prop, "value_type", model.datatypes.Int)

    def test_value_of_other_type_beside_the_other_limit(self, packModel, submodel
                                                        ) -> None:
        from aas_editor.models import DetailedInfoTable

        limits = model.Range("r", model.datatypes.Int, 1, 2)
        submodel.submodel_element.add(limits)
        detail = DetailedInfoTable(find(packModel, limits))
        assert not detail.setData(attr(detail, "min"), model.datatypes.Date(2026, 1, 1),
                                  Qt.ItemDataRole.EditRole)
        assert (limits.min, limits.value_type) == (1, model.datatypes.Int)


def test_value_of_other_type_is_undone_and_redone(packModel, submodel) -> None:
    from aas_editor.models import DetailedInfoTable
    from aas_editor.models.table_standard import history

    prop = submodel.get_referable("p0")
    detail = DetailedInfoTable(find(packModel, prop))
    date = model.datatypes.Date(2026, 1, 1)
    with history.group():
        assert detail.setData(attr(detail, "value"), date, Qt.ItemDataRole.EditRole)
    for _ in range(2):
        assert (prop.value, prop.value_type) == (date, model.datatypes.Date)
        assert history.undo()
        assert (prop.value, prop.value_type) == ("v0", model.datatypes.String)
        assert history.redo()


def test_empty_element_does_not_clear_a_list(packModel, submodel) -> None:
    """It is iterable, but no list of qualifiers."""
    from aas_editor.models import DetailedInfoTable
    from aas_editor.treeviews.base import TreeView

    prop = submodel.get_referable("p0")
    prop.qualifier.add(model.Qualifier("q", model.datatypes.String, "1"))
    view = TreeView()
    view.setModel(DetailedInfoTable(find(packModel, prop)))
    view.setCurrentIndex(attr(view.model(), "qualifier"))
    view.treeClipboard.append(model.SubmodelElementCollection("Empty"), objRepr="Empty")
    assert not view.isPasteOk(view.currentIndex())
    view.onPaste()
    assert len(prop.qualifier) == 1
