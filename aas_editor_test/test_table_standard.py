# QtWebEngineWidgets must be imported before the QApplication exists (qapp fixture)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
import pytest
from PyQt6.QtCore import QModelIndex


class TestUndoLimit:
    def test_forget_keeps_undo_limit(self, qapp: object) -> None:
        from aas_editor.models.table_standard import history
        from aas_editor.settings.app_settings import MAX_UNDOS

        history.forget(object())
        for i in range(MAX_UNDOS + 5):
            history.undoSteps.append([])

        assert len(history.undoSteps) == MAX_UNDOS


def newItems(count: int):
    from aas_editor.models import StandardItem

    root = StandardItem([], "root")
    children = [StandardItem(i, f"c{i}", parent=root) for i in range(count)]
    return root, children


class TestChildCache:
    def test_children_cached_until_change(self, qapp: object) -> None:
        root, children = newItems(3)
        assert root.children() is root.children()
        assert list(root.children()) == children

    def test_added_child_is_listed_with_its_row(self, qapp: object) -> None:
        from aas_editor.models import StandardItem

        root, children = newItems(3)
        root.children()  # fill the cache first
        added = StandardItem(3, "c3", parent=root)
        assert list(root.children()) == children + [added]
        assert added.row() == 3

    def test_removed_child_shifts_rows(self, qapp: object) -> None:
        root, children = newItems(3)
        assert children[2].row() == 2
        children[0].setParent(None)
        assert list(root.children()) == children[1:]
        assert children[2].row() == 1

    def test_model_parent_row_in_wide_node(self, qapp: object) -> None:
        from aas_editor.models import StandardItem, StandardTable

        root, children = newItems(500)
        grandChild = StandardItem(0, "g", parent=children[300])
        model = StandardTable(rootItem=root)
        child = model.index(0, 0, model.index(300, 0))
        assert model.objByIndex(child) is grandChild
        assert model.parent(child).row() == 300


class TestPackageAttrsReadOnly:
    def test_package_attributes_are_not_editable(self, qapp: object, aasx_file) -> None:
        from PyQt6.QtCore import Qt
        from aas_editor.models import DetailedInfoTable
        from aas_editor.package import Package
        from aas_editor.settings.app_settings import NAME_ROLE, VALUE_COLUMN
        from aas_editor_test.test_performance import newPackTreeView

        view = newPackTreeView()
        view.add_pack_to_tree(Package(aasx_file))
        detailed = DetailedInfoTable(view.sourceModel().index(0, 0))
        names = []
        for row in range(detailed.rowCount()):
            index = detailed.index(row, VALUE_COLUMN)
            names.append(index.data(NAME_ROLE))
            assert not index.flags() & Qt.ItemFlag.ItemIsEditable, names[-1]
        # Internals (store objects, save options, change flag) are not shown
        assert sorted(names) == ["file", "name", "numOfConceptDescriptions",
                                 "numOfShells", "numOfSubmodels"]


class TestInsertAt:
    def test_list(self, qapp: object) -> None:
        from aas_editor.models.table_standard import insertAt

        items = ["a", "c"]
        insertAt(items, "b", 1)
        insertAt(items, "d", None)
        assert items == ["a", "b", "c", "d"]

    def test_namespace_set_keeps_order_and_parent(self, qapp: object) -> None:
        from basyx.aas import model
        from aas_editor.models.table_standard import insertAt

        submodel = model.Submodel("urn:sm", submodel_element=[
            model.Property(name, model.datatypes.String) for name in ("a", "c")])
        b = model.Property("b", model.datatypes.String)
        insertAt(submodel.submodel_element, b, 1)
        assert [e.id_short for e in submodel.submodel_element] == ["a", "b", "c"]
        assert all(e.parent is submodel for e in submodel.submodel_element)

    def test_dict(self, qapp: object) -> None:
        from aas_editor.additional.classes import DictItem
        from aas_editor.models.table_standard import insertAt

        items = {"a": 1, "c": 3}
        insertAt(items, DictItem("b", 2), 1)
        assert list(items.items()) == [("a", 1), ("b", 2), ("c", 3)]


class TestUpdateSignalsRow:
    def test_replacing_leaf_object_emits_valid_data_changed(
            self, qapp, json_file) -> None:
        from PyQt6.QtCore import Qt
        from basyx.aas import model

        from aas_editor.package import Package
        from aas_editor.settings.app_settings import OBJECT_ROLE
        from aas_editor_test.test_performance import newPackTreeView

        view = newPackTreeView()
        view.add_pack_to_tree(Package(json_file))
        source = view.sourceModel()
        prop = next(i for i in source.iterItems()
                    if isinstance(i.data(OBJECT_ROLE), model.Property))
        changes = []
        row = view.model().mapFromSource(prop).row()
        view.model().dataChanged.connect(lambda tl, br, roles=None: changes.append(
            (tl.isValid(), br.isValid(), tl.row() == row)))
        idShort = prop.data(OBJECT_ROLE).id_short
        new = model.Property(idShort, model.datatypes.String, "x")
        assert source.setData(prop, new, Qt.ItemDataRole.EditRole)
        assert (True, True, True) in changes  # the proxy passes it on to views


class TestRefreshKeepsSelection:
    def test_replacing_object_with_children_keeps_it_current(
            self, qapp, json_file) -> None:
        import copy

        from basyx.aas import model
        from PyQt6.QtCore import Qt

        from aas_editor.package import Package
        from aas_editor.settings.app_settings import OBJECT_ROLE
        from aas_editor_test.test_performance import newPackTreeView

        view = newPackTreeView()
        pack = Package(json_file)
        view.add_pack_to_tree(pack)
        submodel = next(iter(pack.submodels))
        index = view.indexOfObjects((pack, submodel))
        view.setCurrentIndex(index)
        new = copy.deepcopy(submodel)
        new.category = "PARAMETER"
        assert len(list(new.submodel_element)) > 0  # the rows get rebuilt
        assert view.model().setData(index, new, Qt.ItemDataRole.EditRole)
        assert view.currentIndex().data(OBJECT_ROLE) is new  # not one of its children


class TestRefreshRebuildsRowsOnce:
    @pytest.mark.parametrize("expanded", [True, False])
    def test_no_empty_rows_after_replacing_object_with_children(
            self, qapp, json_file, expanded) -> None:
        import copy

        from PyQt6.QtCore import Qt

        from aas_editor.package import Package
        from aas_editor.settings.app_settings import OBJECT_ROLE
        from aas_editor_test.test_performance import newPackTreeView

        view = newPackTreeView()
        pack = Package(json_file)
        view.add_pack_to_tree(pack)
        submodel = next(iter(pack.submodels))
        index = view.indexOfObjects((pack, submodel))
        if expanded:  # rows built; else they are built on first expand
            view.expandAll()
            assert view.model().rowCount(index) == len(list(submodel.submodel_element))
        children = len(list(submodel.submodel_element))
        new = copy.deepcopy(submodel)
        assert view.model().setData(index, new, Qt.ItemDataRole.EditRole)
        index = view.indexOfObjects((pack, new))
        proxy = view.model()
        assert proxy.rowCount(index) == children
        assert all(proxy.index(row, 0, index).data(OBJECT_ROLE) is not None
                   for row in range(children))


class TestTooltipOfMissingColumn:
    def test_no_error_for_column_the_object_lacks(self, qapp, caplog) -> None:
        import logging

        from basyx.aas import model
        from PyQt6.QtCore import Qt

        from aas_editor.models import StandardItem

        item = StandardItem(model.Property("P", model.datatypes.String), parent=None)
        with caplog.at_level(logging.ERROR):
            tooltip = item.data(Qt.ItemDataRole.ToolTipRole, column=5,
                                column_name="no_such_attribute")
        assert not tooltip.isValid()  # no tooltip
        assert caplog.records == []


class TestDialogFieldCheck:
    @pytest.fixture
    def dialog(self, qapp):
        from basyx.aas import model

        from aas_editor.dialogs import EditObjDialog

        # As when editing: all fields, filled from the object
        prop = model.Property("Phone", model.datatypes.String, category="PARAMETER")
        dialog = EditObjDialog(model.Property, None, rmDefParams=False, objVal=prop)
        dialog.show()
        qapp.processEvents()  # its queued adjustSize must run while it exists
        yield dialog
        dialog.reject()
        qapp.processEvents()

    def field(self, dialog, param: str):
        """The field's line edit; the form may sit in a type chooser."""
        from aas_editor.widgets.groupBoxes import ObjGroupBox

        form = next(box for box in dialog.findChildren(ObjGroupBox)
                    if param in box.paramWidgets)
        return form.paramWidgets[param].widget

    def test_invalid_text_blocks_ok(self, dialog) -> None:
        idShort = self.field(dialog, "id_short")
        idShort.setText("1bad")
        assert not dialog.buttonOk.isEnabled()
        assert "letter" in idShort.toolTip()
        idShort.setText("Good")
        assert dialog.buttonOk.isEnabled()
        assert "letter" in idShort.toolTip()  # the rule stays as help

    def test_removing_invalid_field_enables_ok(self, dialog) -> None:
        from aas_editor.widgets.groupBoxes import ObjGroupBox

        form = next(box for box in dialog.findChildren(ObjGroupBox)
                    if "category" in box.paramWidgets)
        category = form.paramWidgets["category"]
        category.widget.setText("")
        assert not dialog.buttonOk.isEnabled()
        category.closeClicked.emit()  # its X button
        assert "category" not in form.paramWidgets
        assert dialog.buttonOk.isEnabled()


def test_package_files_have_the_icon_of_their_type(qapp) -> None:
    import io

    from aas_editor.models import StandardItem
    from aas_editor.package import Package, StoredFile
    from aas_editor.settings.icons import (
        FILE_ICON, MIME_IMAGE_ICON, MIME_PDF_ICON, MIME_TEXT_ICON,
        initialize_all_icons)

    initialize_all_icons()
    pack = Package()
    for name, contentType, icon in (("/a.pdf", "application/pdf", MIME_PDF_ICON),
                                    ("/a.png", "image/png", MIME_IMAGE_ICON),
                                    ("/a.txt", "text/plain", MIME_TEXT_ICON),
                                    ("/a.zip", "application/zip", FILE_ICON)):
        pack.fileStore.add_file(name, io.BytesIO(b"x"), contentType)
        item = StandardItem(StoredFile(name, pack.fileStore))
        assert item.icon.cacheKey() == icon.cacheKey(), name
