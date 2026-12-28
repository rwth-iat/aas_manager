"""Saving from the file tree: what is written, what is refused, what is asked."""
# QtWebEngineWidgets must be imported before the QApplication exists (qapp)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
import shutil
import zipfile
from pathlib import Path

import pytest
from PyQt6.QtCore import QModelIndex
from PyQt6.QtWidgets import QFileDialog, QMessageBox

from aas_editor.settings.app_settings import OPENED_PACKS_ROLE, PACKAGE_ROLE

from aas_editor_test.conftest import TEST_FILES_DIR
from aas_editor_test.test_performance import newPackTreeView

SAMPLE = TEST_FILES_DIR / "IDTA 02002-1-0_Template_ContactInformation.json"
WITH_FILES = TEST_FILES_DIR / "IDTA 02023 _Template_CarbonFootprint.aasx"


def opened(view, *files: Path) -> list:
    from aas_editor.package import Package

    packs = [Package(file) for file in files]
    for pack in packs:
        view.add_pack_to_tree(pack)
    return packs


@pytest.fixture
def copies(tmp_path: Path) -> tuple:
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    shutil.copy(SAMPLE, a)
    shutil.copy(SAMPLE, b)
    return a, b


@pytest.fixture
def boxes(monkeypatch) -> list:
    """Records message boxes and answers Cancel."""
    shown = []

    def record(kind):
        def box(parent, title, text, *args, **kwargs):
            shown.append((kind, title, text))
            return QMessageBox.StandardButton.Cancel
        return box

    for kind in ("warning", "question", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, record(kind))
    monkeypatch.setattr(
        QMessageBox,
        "exec",
        lambda box: (
            shown.append(("exec", box.windowTitle(), box.text()))
            or QMessageBox.StandardButton.Cancel
        ),
    )
    return shown


def test_save_all_writes_only_changed_files(qapp, copies) -> None:
    a, b = copies
    view = newPackTreeView()
    packA, packB = opened(view, a, b)
    packA.changed = True
    before = b.read_bytes()
    b.write_text("changed outside")  # proves b is not written
    assert view.saveAll()
    assert b.read_text() == "changed outside"
    assert not packA.changed
    b.write_bytes(before)


def test_save_as_onto_other_open_file_is_refused(qapp, copies, boxes) -> None:
    a, b = copies
    view = newPackTreeView()
    packA, _ = opened(view, a, b)
    before = b.read_bytes()
    assert not view.savePack(packA, str(b))
    assert b.read_bytes() == before
    assert packA.file == a
    assert boxes and "Open in AAS Manager: b.json" in boxes[0][2]


def test_save_as_json_asks_before_dropping_embedded_files(qapp, tmp_path,
                                                          boxes) -> None:
    view = newPackTreeView()
    [pack] = opened(view, WITH_FILES)
    target = tmp_path / "out.json"
    assert not view.savePack(pack, str(target))
    assert not target.exists()
    assert "embedded" in boxes[0][2]


def test_save_error_is_a_plain_warning(qapp, tmp_path, boxes) -> None:
    from basyx.aas.model import File, Submodel

    from aas_editor.package import Package

    view = newPackTreeView()
    pack = Package()
    pack.add(Submodel("urn:sm", submodel_element=[
        File("doc", "application/pdf", value="/aasx/files/missing.pdf")]))
    view.add_pack_to_tree(pack)
    assert not view.savePack(pack, str(tmp_path / "out.aasx"))
    [(kind, title, text)] = boxes
    assert kind == "warning" and "missing.pdf" in text


def test_save_as_dialog_reports_success(qapp, copies, tmp_path, monkeypatch) -> None:
    a, _ = copies
    view = newPackTreeView()
    [pack] = opened(view, a)
    target = tmp_path / "c.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        lambda *args, **kwargs: (str(target), ""))
    assert view.savePackAsWithDialog(pack=pack)
    assert target.exists()


def test_recent_files_menu_follows_save(qapp, copies, tmp_path) -> None:
    from PyQt6.QtWidgets import QMenu

    a, _ = copies
    view = newPackTreeView()
    menu = QMenu()
    view.recentFilesSeparator = menu.addSeparator()
    [pack] = opened(view, a)
    target = tmp_path / "recent.json"
    assert view.savePack(pack, str(target))
    first = view.recentFileActs[0]
    assert first.isVisible() and first.text() == "recent.json"
    assert first.data() == target.as_posix()


def test_failed_add_leaves_file_unchanged(qapp, copies, boxes) -> None:
    import copy

    from PyQt6.QtCore import QModelIndex

    from aas_editor.settings.app_settings import ADD_ITEM_ROLE, NAME_ROLE

    a, _ = copies
    view = newPackTreeView()
    [pack] = opened(view, a)
    model = view.model()
    packIndex = model.index(0, 0)
    submodels = next(
        model.index(r, 0, packIndex)
        for r in range(model.rowCount(packIndex))
        if model.index(r, 0, packIndex).data(NAME_ROLE) == "submodels"
    )
    duplicate = copy.deepcopy(next(iter(pack.submodels)))
    assert not view._setItemData(submodels, duplicate, ADD_ITEM_ROLE)
    assert not pack.changed and not view.isWindowModified()


def test_opening_open_file_selects_it(qapp, copies, boxes) -> None:
    from aas_editor.settings.app_settings import PACKAGE_ROLE

    a, b = copies
    view = newPackTreeView()
    packA, packB = opened(view, a, b)
    view.setCurrentIndex(view.model().index(1, 0))
    view.openPack(str(a))
    assert boxes == []
    assert view.currentIndex().data(PACKAGE_ROLE) is packA
    assert not view.loadingFiles()


def test_unsaved_file_row_is_marked(qapp, copies) -> None:
    from PyQt6.QtCore import Qt

    a, _ = copies
    view = newPackTreeView()
    [pack] = opened(view, a)
    row = view.model().index(0, 0)
    changes = []
    view.model().dataChanged.connect(lambda *args: changes.append(args))
    assert row.data(Qt.ItemDataRole.DisplayRole) == "a.json"
    pack.changed = True
    assert changes
    assert row.data(Qt.ItemDataRole.DisplayRole) == "a.json *"
    assert view.savePack(pack)
    assert row.data(Qt.ItemDataRole.DisplayRole) == "a.json"


def test_dialogs_start_in_folder_of_last_file(
    qapp, copies, tmp_path, monkeypatch
) -> None:
    a, _ = copies
    view = newPackTreeView()
    view.updateRecentFiles(a.as_posix())
    asked = []
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda parent, caption, folder, **kwargs: asked.append(folder) or ("", ""),
    )
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda parent, caption, file, **kwargs: asked.append(file) or ("", ""),
    )
    view.openPackWithDialog()
    view.newPackWithDialog("json")
    assert asked == [str(tmp_path), str(tmp_path / "new_aas_file.json")]


def test_start_folder_without_recent_files_is_documents(qapp, monkeypatch) -> None:
    from aas_editor.treeviews import treeview_pack

    monkeypatch.setattr(treeview_pack.SETTINGS, "value", lambda *args: [])
    assert treeview_pack.PackTreeView.startFolder().is_dir()


def test_start_folder_without_documents_is_home(qapp, monkeypatch, tmp_path) -> None:
    from aas_editor.treeviews import treeview_pack

    monkeypatch.setattr(treeview_pack.SETTINGS, "value", lambda *args: [])
    monkeypatch.setattr(treeview_pack.QStandardPaths, "writableLocation",
                        lambda *args: str(tmp_path / "Documents"))  # none on CI
    assert treeview_pack.PackTreeView.startFolder() == Path.home()


def test_handover_pdf_is_added_to_package(qapp, copies, tmp_path, boxes) -> None:
    from basyx.aas import model

    from aas_editor.package import StoredFile

    a, _ = copies
    pdf = tmp_path / "manual.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    view = newPackTreeView()
    [pack] = opened(view, a)
    view.setCurrentIndex(view.model().index(0, 0))
    file = model.File("DigitalFile", "application/pdf", value="manual.pdf")
    submodel = model.Submodel("urn:handover", id_short="HandoverDocumentation",
                              submodel_element=[file])
    view.add_handover_to_file(submodel, {"manual.pdf": str(pdf)})
    assert file.value in pack.fileStore and file.value.startswith("/aasx/files/")
    assert pack.missingSupplementaryFiles() == []
    assert StoredFile(file.value, pack.fileStore).value == b"%PDF-1.4"


def test_handover_undo_removes_its_pdfs(qapp, copies, tmp_path, boxes) -> None:
    from basyx.aas import model

    from aas_editor.models.table_standard import history

    a, _ = copies
    pdf = tmp_path / "manual.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    view = newPackTreeView()
    [pack] = opened(view, a)
    view.setCurrentIndex(view.model().index(0, 0))
    files = len(pack.fileStore)
    submodels = pack.numOfSubmodels
    file = model.File("DigitalFile", "application/pdf", value="manual.pdf")
    submodel = model.Submodel("urn:handover", id_short="HandoverDocumentation",
                              submodel_element=[file])
    view.add_handover_to_file(submodel, {"manual.pdf": str(pdf)})
    assert len(pack.fileStore) == files + 1
    assert history.undo()
    assert pack.numOfSubmodels == submodels and len(pack.fileStore) == files
    assert history.redo()  # the PDF comes back with the submodel
    assert file.value in pack.fileStore
    assert pack.missingSupplementaryFiles() == []


def test_failed_handover_leaves_no_pdfs(qapp, copies, tmp_path, boxes) -> None:
    from basyx.aas import model

    from aas_editor.models.table_standard import history

    a, _ = copies
    pdf = tmp_path / "manual.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    view = newPackTreeView()
    [pack] = opened(view, a)
    view.setCurrentIndex(view.model().index(0, 0))
    files = len(pack.fileStore)
    taken = next(iter(pack.submodels)).id  # same id: the submodel is refused
    file = model.File("DigitalFile", "application/pdf", value="manual.pdf")
    submodel = model.Submodel(taken, id_short="HandoverDocumentation",
                              submodel_element=[file])
    redoSteps = list(history.redoSteps)
    view.add_handover_to_file(submodel, {"manual.pdf": str(pdf)})
    assert len(pack.fileStore) == files
    assert history.redoSteps == redoSteps and not pack.changed


def test_deleted_embedded_file_comes_back_on_undo(qapp, copies, tmp_path) -> None:
    from aas_editor.models.table_standard import history
    from aas_editor.package import StoredFile
    from aas_editor.settings import FILESTORE
    from aas_editor.settings.app_settings import ADD_ITEM_ROLE, CLEAR_ROW_ROLE, \
        NAME_ROLE, NOT_GIVEN

    a, _ = copies
    pdf = tmp_path / "manual.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    view = newPackTreeView()
    [pack] = opened(view, a)
    model = view.sourceModel()
    packIndex = model.index(0, 0)
    files = next(model.index(row, 0, packIndex)
                 for row in range(model.rowCount(packIndex))
                 if model.index(row, 0, packIndex).data(NAME_ROLE) == FILESTORE)
    assert model.setData(files, StoredFile(filePath=str(pdf)), ADD_ITEM_ROLE)
    [name] = pack.fileStore
    assert model.setData(model.index(0, 0, files), NOT_GIVEN, CLEAR_ROW_ROLE)
    assert len(pack.fileStore) == 0
    assert history.undo()
    [back] = pack.fileStore
    assert back == name and StoredFile(back, pack.fileStore).value == b"%PDF-1.4"


def test_revert_to_saved_reloads_file(qapp, copies, monkeypatch) -> None:
    from aas_editor_test.test_open_async import waitUntil
    from basyx.aas.model import Submodel

    a, _ = copies
    view = newPackTreeView()
    [pack] = opened(view, a)
    before = pack.numOfSubmodels
    pack.add(Submodel("urn:extra"))
    pack.changed = True
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs:
                        asked.append(args[1]) or QMessageBox.StandardButton.Discard)
    view.setCurrentIndex(view.model().index(0, 0))
    view.revertPackWithDialog()
    assert asked == ["Revert to saved"]
    assert waitUntil(qapp, lambda: view.model().data(QModelIndex(), OPENED_PACKS_ROLE)
                     and not view.loadingFiles())
    [reopened] = view.model().data(QModelIndex(), OPENED_PACKS_ROLE)
    assert reopened is not pack and reopened.numOfSubmodels == before
    assert not reopened.changed


def test_duplicate_id_is_a_plain_warning(qapp, copies, monkeypatch) -> None:
    import copy

    from aas_editor.settings.app_settings import ADD_ITEM_ROLE, NAME_ROLE

    shown = []
    monkeypatch.setattr(QMessageBox, "exec", lambda box: shown.append(
        (box.icon(), box.text(), [b.text() for b in box.buttons()])) or 0)
    a, _ = copies
    view = newPackTreeView()
    [pack] = opened(view, a)
    model = view.model()
    packIndex = model.index(0, 0)
    submodels = next(
        model.index(r, 0, packIndex)
        for r in range(model.rowCount(packIndex))
        if model.index(r, 0, packIndex).data(NAME_ROLE) == "submodels"
    )
    view._setItemData(
        submodels, copy.deepcopy(next(iter(pack.submodels))), ADD_ITEM_ROLE
    )
    [(icon, text, buttons)] = shown
    assert icon == QMessageBox.Icon.Warning
    assert "already" in text and "Traceback" not in text
    assert "Report Bug" not in buttons


def test_group_rows_have_readable_names(qapp) -> None:
    from PyQt6.QtCore import Qt

    from aas_editor.settings.app_settings import NAME_ROLE

    view = newPackTreeView()
    opened(view, WITH_FILES)
    model = view.model()
    pack = model.index(0, 0)
    rows = [model.index(r, 0, pack) for r in range(model.rowCount(pack))]
    shown = {row.data(NAME_ROLE): row.data(Qt.ItemDataRole.DisplayRole) for row in rows}
    types = {
        row.data(NAME_ROLE): row.siblingAtColumn(2).data(Qt.ItemDataRole.DisplayRole)
        for row in rows
    }
    assert shown["submodels"] == "Submodels (1)"
    assert shown["concept_descriptions"].startswith("Concept descriptions (")
    assert shown["fileStore"] == "Files (1)"
    assert "SetIdentifiableStore" not in types.values()


def test_any_save_error_is_reported_and_returns_false(
    qapp, copies, boxes, monkeypatch
) -> None:
    a, _ = copies
    view = newPackTreeView()
    [pack] = opened(view, a)
    pack.changed = True

    def fail(*args):
        raise KeyError("odd value")
    monkeypatch.setattr(pack, "write", fail)
    assert not view.saveAll()
    [(kind, title, text)] = boxes
    assert (
        kind == "warning" and text.startswith("Could not save") and "odd value" in text
    )


def test_revert_keeps_tolerant_reading_and_clears_undo(
    qapp, tmp_path, monkeypatch
) -> None:
    from aas_editor.package import Package
    from aas_editor_test.test_open_async import waitUntil

    broken = tmp_path / "broken.json"
    broken.write_text(
        SAMPLE.read_text().replace(
            '"valueType": "xs:string"', '"valueType": "xs:strin"', 1
        )
    )
    view = newPackTreeView()
    pack = Package(broken, failsafe=True)
    assert pack.dropped
    view.add_pack_to_tree(pack)
    from basyx.aas.model import Property, datatypes
    from aas_editor.models.table_standard import history
    from aas_editor.settings.app_settings import ADD_ITEM_ROLE
    submodelIndex = view.indexOfObjects((pack, next(iter(pack.submodels))))
    assert view._setItemData(
        submodelIndex, Property("New", datatypes.String), ADD_ITEM_ROLE
    )
    assert pack.changed and history.undoSteps
    monkeypatch.setattr(
        QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Discard
    )
    monkeypatch.setattr(
        QMessageBox, "exec", lambda box: QMessageBox.StandardButton.Cancel
    )
    view.setCurrentIndex(view.model().index(0, 0))
    view.revertPackWithDialog()
    assert waitUntil(qapp, lambda: view.model().data(QModelIndex(), OPENED_PACKS_ROLE)
                     and not view.loadingFiles())
    [reopened] = view.model().data(QModelIndex(), OPENED_PACKS_ROLE)
    assert reopened.dropped  # read tolerantly again
    assert not history.undoSteps  # undo cannot bring the discarded file back


def test_delete_closes_the_selected_files(qapp, copies, tmp_path, boxes) -> None:
    from PyQt6.QtCore import QItemSelectionModel

    c = tmp_path / "c.json"
    shutil.copy(SAMPLE, c)
    view = newPackTreeView()
    opened(view, *copies, c)
    view.setCurrentIndex(view.model().index(0, 0))
    view.selectionModel().select(view.model().index(2, 0),
                                 QItemSelectionModel.SelectionFlag.Select)
    view.onDelClear()
    [left] = view.model().data(QModelIndex(), OPENED_PACKS_ROLE)
    assert left.name == "b.json" and boxes == []


def test_file_open_under_another_path_is_the_same_file(
    qapp, copies, tmp_path, boxes
) -> None:
    a, b = copies
    link = tmp_path / "link.json"
    link.symlink_to(a)
    view = newPackTreeView()
    _, packB = opened(view, a, b)
    view.openPack(str(link))
    assert not view.loadingFiles()  # shown, not opened a second time
    assert view.currentIndex().data(PACKAGE_ROLE).file == a
    before = a.read_bytes()
    assert not view.savePack(packB, str(link))  # would overwrite the open a.json
    assert [(kind, title) for kind, title, _ in boxes] == [("warning", "Not saved")]
    assert a.read_bytes() == before


def test_save_without_file_type_says_so(qapp, tmp_path, boxes) -> None:
    view = newPackTreeView()
    [pack] = opened(view, WITH_FILES)
    assert not view.savePack(pack, str(tmp_path / "name"))
    [(kind, title, text)] = boxes  # not the question about embedded files
    assert kind == "warning" and ".aasx" in text and text.endswith(": name")


def test_revert_reopens_tolerantly_without_dropped_objects(
    qapp, tmp_path, boxes
) -> None:
    from aas_editor.package import Package
    from aas_editor_test.test_open_async import waitUntil

    # Only its embedded file is missing: opens tolerantly, nothing is dropped
    src = tmp_path / "src.aasx"
    shutil.copy(WITH_FILES, src)
    broken = tmp_path / "broken.aasx"
    with zipfile.ZipFile(src) as old, zipfile.ZipFile(broken, "w") as new:
        for info in old.infolist():
            if "/files/" not in info.filename:
                new.writestr(info, old.read(info))
    view = newPackTreeView()
    pack = Package(broken, failsafe=True)
    assert not pack.dropped
    view.add_pack_to_tree(pack)
    view.setCurrentIndex(view.model().index(0, 0))
    view.revertPackWithDialog()
    assert waitUntil(qapp, lambda: not view.loadingFiles())
    [reopened] = view.model().data(QModelIndex(), OPENED_PACKS_ROLE)
    assert reopened is not pack and boxes == []
