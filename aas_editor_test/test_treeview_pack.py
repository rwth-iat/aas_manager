from pathlib import Path

import pytest
from types import SimpleNamespace

# QtWebEngineWidgets must be imported before the QApplication exists (qapp fixture)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
from basyx.aas.model import Submodel


def writeTemplate(folder: Path, *names: str) -> None:
    from aas_editor.package import Package

    pkg = Package()
    pkg.add(Submodel("urn:sm1", id_short="sm1"))
    for name in names:
        pkg.write(folder / name)


class TestScanSubmodelTemplates:
    def test_template_in_two_formats_is_listed_once(self, qapp: object, tmp_path: Path, monkeypatch) -> None:
        from aas_editor.treeviews.treeview_pack import PackTreeView

        writeTemplate(tmp_path, "a.json", "a.aasx")
        monkeypatch.setattr("aas_editor.treeviews.treeview_pack.SUBMODEL_TEMPLATES_FOLDER", tmp_path)
        probe = SimpleNamespace()

        PackTreeView.scanFolderForExistFiles(probe)

        assert probe.templateFiles == [Path("a.json")]

    def test_scan_does_not_parse_templates(self, qapp: object, tmp_path: Path, monkeypatch) -> None:
        from aas_editor.treeviews.treeview_pack import PackTreeView

        (tmp_path / "broken.json").write_text("not json")
        monkeypatch.setattr("aas_editor.treeviews.treeview_pack.SUBMODEL_TEMPLATES_FOLDER", tmp_path)
        monkeypatch.setattr("aas_editor.treeviews.treeview_pack.read_aas_json_file",
                            lambda *a: (_ for _ in ()).throw(AssertionError("parsed at scan")))
        probe = SimpleNamespace()

        PackTreeView.scanFolderForExistFiles(probe)

        assert probe.templateFiles == [Path("broken.json")]


def writeTwoSubmodels(folder: Path, name: str) -> None:
    from aas_editor.package import Package

    pkg = Package()
    pkg.add(Submodel("urn:sm1", id_short="sm1"))
    pkg.add(Submodel("urn:sm2", id_short="sm2"))
    pkg.write(folder / name)


class TestOnTemplateFileChosen:
    @pytest.fixture
    def chosen(self, qapp: object, tmp_path: Path, monkeypatch):
        from aas_editor.treeviews.treeview_pack import PackTreeView

        monkeypatch.setattr("aas_editor.treeviews.treeview_pack.SUBMODEL_TEMPLATES_FOLDER", tmp_path)
        shown, pasted = [], []
        answer = {"ok": True}
        monkeypatch.setattr("aas_editor.treeviews.treeview_pack.QInputDialog.getItem",
                            lambda parent, title, label, items, current, editable:
                            (shown.extend(items) or items[-1], answer["ok"]))
        probe = SimpleNamespace(
            pasteSubmodel=lambda submodel, files: pasted.append(submodel))
        return (
            (lambda name: PackTreeView.onTemplateFileChosen(probe, Path(name))),
            tmp_path,
            shown,
            pasted,
            answer,
        )

    def test_single_submodel_is_added_as_new_instance(self, chosen) -> None:
        from basyx.aas.model import ModellingKind

        choose, folder, shown, pasted, _ = chosen
        writeTemplate(folder, "a.json")
        choose("a.json")
        assert shown == []  # nothing to choose from
        [sm] = pasted
        assert sm.id != "urn:sm1" and sm.id.startswith("urn:uuid:")
        assert sm.kind == ModellingKind.INSTANCE

    def test_chosen_submodel_is_pasted(self, chosen) -> None:
        choose, folder, shown, pasted, _ = chosen
        writeTwoSubmodels(folder, "a.json")
        choose("a.json")
        assert shown == ["sm1 (urn:sm1)", "sm2 (urn:sm2)"]
        assert [sm.id_short for sm in pasted] == ["sm2"]

    def test_cancel_pastes_nothing(self, chosen) -> None:
        choose, folder, shown, pasted, answer = chosen
        writeTwoSubmodels(folder, "a.json")
        answer["ok"] = False
        choose("a.json")
        assert pasted == []

    def test_unreadable_file_falls_back_to_other_format(self, chosen) -> None:
        choose, folder, shown, pasted, _ = chosen
        (folder / "a.json").write_text("not json")
        writeTemplate(folder, "a.aasx")
        choose("a.json")
        assert [sm.id_short for sm in pasted] == ["sm1"]


class TestTemplateWithFiles:
    @pytest.fixture
    def view(self, qapp: object, tmp_path: Path, monkeypatch):
        """An open package, and a template with a file and a link in itself."""
        import io

        from basyx.aas.model import File, Key, KeyTypes, ModelReference, \
            ReferenceElement

        from aas_editor.package import Package
        from aas_editor.settings.app_settings import NAME_ROLE
        from aas_editor.treeviews import treeview_pack
        from aas_editor_test.test_performance import newPackTreeView

        monkeypatch.setattr(treeview_pack, "SUBMODEL_TEMPLATES_FOLDER", tmp_path)
        template = Package()
        template.fileStore.add_file("/logo.png", io.BytesIO(b"new"), "image/png")
        keys = (Key(KeyTypes.SUBMODEL, "urn:sm1"), Key(KeyTypes.FILE, "Logo"))
        template.add(Submodel("urn:sm1", id_short="sm1", submodel_element=[
            File("Logo", "image/png", "/logo.png"),
            ReferenceElement("Link", ModelReference(keys, File))]))
        for name in ("t.json", "t.aasx"):
            template.write(tmp_path / name)
        pack = Package()
        pack.file = tmp_path / "open.aasx"
        pack.fileStore.add_file("/logo.png", io.BytesIO(b"old"), "image/png")
        view = newPackTreeView()
        view.add_pack_to_tree(pack)
        view.setCurrentIndex(next(
            view.model().index(row, 0, view.model().index(0, 0)) for row in range(4)
            if view.model().index(row, 0, view.model().index(0, 0)).data(NAME_ROLE)
            == "submodels"))
        return view, pack

    def test_files_and_links_come_along(self, view, monkeypatch) -> None:
        from PyQt6.QtWidgets import QDialog

        from aas_editor.models.table_standard import history

        view, pack = view
        monkeypatch.setattr(QDialog, "exec", lambda dialog: dialog.accept()
                            or QDialog.DialogCode.Accepted)
        view.onTemplateFileChosen(Path("t.json"))  # its files are in t.aasx
        [submodel] = pack.submodels
        logo, link = (submodel.get_referable(name) for name in ("Logo", "Link"))
        assert logo.value != "/logo.png" and pack.missingSupplementaryFiles() == []
        assert link.value.resolve(pack.objStore) is logo
        assert history.undo()  # one step
        assert not list(pack.submodels) and list(pack.fileStore) == ["/logo.png"]

    def test_cancel_leaves_no_files(self, view, monkeypatch) -> None:
        from PyQt6.QtWidgets import QDialog

        view, pack = view
        monkeypatch.setattr(QDialog, "exec", lambda _: QDialog.DialogCode.Rejected)
        view.onTemplateFileChosen(Path("t.aasx"))
        assert not list(pack.submodels) and list(pack.fileStore) == ["/logo.png"]
        assert not pack.changed

    def test_added_twice_undo_keeps_the_files_of_the_first(
            self, view, monkeypatch) -> None:
        from PyQt6.QtWidgets import QDialog

        from aas_editor.models.table_standard import history

        view, pack = view
        monkeypatch.setattr(QDialog, "exec", lambda dialog: dialog.accept()
                            or QDialog.DialogCode.Accepted)
        submodels = view.currentIndex()
        view.onTemplateFileChosen(Path("t.aasx"))
        files = list(pack.fileStore)
        view.setCurrentIndex(submodels)
        view.onTemplateFileChosen(Path("t.aasx"))
        assert pack.numOfSubmodels == 2
        assert history.undo()
        assert list(pack.fileStore) == files and not pack.missingSupplementaryFiles()

    def test_files_are_added_while_the_filter_hides_them(
            self, view, monkeypatch) -> None:
        from PyQt6.QtWidgets import QDialog

        view, pack = view
        monkeypatch.setattr(QDialog, "exec", lambda dialog: dialog.accept()
                            or QDialog.DialogCode.Accepted)
        view.model().search("submodels", [0], filter=True)
        view.onTemplateFileChosen(Path("t.aasx"))
        assert pack.numOfSubmodels == 1 and not pack.missingSupplementaryFiles()

    def test_renamed_file_is_not_taken_for_another(self, view, monkeypatch) -> None:
        import io

        from PyQt6.QtWidgets import QDialog
        from basyx.aas.model import File

        from aas_editor.package import StoredFile

        view, pack = view
        monkeypatch.setattr(QDialog, "exec", lambda dialog: dialog.accept()
                            or QDialog.DialogCode.Accepted)
        names = ["/logo.png", "/logo_0001.png"]  # the first becomes the second
        store = type(pack.fileStore)()
        for name in names:
            store.add_file(name, io.BytesIO(name.encode()), "image/png")
        submodel = Submodel("urn:sm2", [
            File(f"F{i}", "image/png", name) for i, name in enumerate(names)])
        view.pasteSubmodel(submodel, {name: StoredFile(name, store) for name in names})
        [submodel] = pack.submodels
        assert [StoredFile(e.value, pack.fileStore).value.decode()
                for e in submodel.submodel_element] == names


def test_only_files_are_pasted_on_the_files_group(
        qapp: object, aasx_file: Path) -> None:
    """Anything else would replace the package's file store."""
    import io

    from basyx.aas.model import SubmodelElementCollection

    from aas_editor.package import Package, StoredFile
    from aas_editor.settings.app_settings import NAME_ROLE
    from aas_editor_test.test_performance import newPackTreeView

    pack = Package(aasx_file)
    files = pack.fileStore
    name = files.add_file("/a.png", io.BytesIO(b"a"), "image/png")
    view = newPackTreeView()
    view.add_pack_to_tree(pack)
    pack_ = view.model().index(0, 0)
    group = next(index for row in range(view.model().rowCount(pack_))
                 if (index := view.model().index(row, 0, pack_)).data(NAME_ROLE)
                 == "fileStore")
    empty = SubmodelElementCollection("Empty")  # iterable, as a list of files is
    for copied in ([*pack.submodels], next(iter(pack.submodels)), "text", empty,
                   StoredFile(name, files)):
        view.treeClipboard.clear()
        view.treeClipboard.append(copied, objRepr="copied")
        view.setCurrentIndex(group)
        assert view.isPasteOk(group) == isinstance(copied, StoredFile)
        view.onPaste()
        assert pack.fileStore is files
    assert list(files) == ["/a.png", "/a_0001.png"]


def test_clearing_a_required_column_is_refused(
        qapp: object, aasx_file: Path, monkeypatch) -> None:
    from PyQt6.QtCore import QModelIndex
    from PyQt6.QtWidgets import QMessageBox

    from aas_editor.models import PacksTable, PackTreeViewItem
    from aas_editor.package import Package
    from aas_editor.settings.app_settings import OBJECT_ROLE
    from aas_editor.treeviews.treeview_pack import PackTreeView

    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: shown.append(args[-1]))
    pack = Package(aasx_file)
    view = PackTreeView()
    columns = ["object", "object value", "type", "typehint", "id_short"]
    view.setModelWithProxy(PacksTable(columns, PackTreeViewItem(None, None)))
    view.add_pack_to_tree(pack)
    element = next(iter(next(iter(pack.submodels)).submodel_element))
    [index] = view.model().match(QModelIndex(), OBJECT_ROLE, element, hits=1)
    idShort = element.id_short
    view.onOneItemDelClear(index.siblingAtColumn(4))
    assert shown == ["id_short is required"] and element.id_short == idShort


def test_template_label_names_version() -> None:
    from aas_editor.treeviews.treeview_pack import templateMenuPath

    path = Path("Contact Information/1/0/1/IDTA 02002_Template.json")
    assert templateMenuPath(path) == [
        "Contact Information",
        "IDTA 02002_Template.json (v1.0.1)",
    ]
    assert templateMenuPath(Path("X/t.json")) == ["X", "t.json"]


class TestReadTemplateSubmodels:
    def test_returns_submodels_of_file(self, qapp: object, tmp_path: Path) -> None:
        from aas_editor.treeviews.treeview_pack import readTemplateSubmodels

        writeTemplate(tmp_path, "a.aasx")

        submodels = readTemplateSubmodels(tmp_path / "a.aasx")

        assert [sm.id for sm in submodels] == ["urn:sm1"]

    def test_broken_file_gives_no_submodels(self, qapp: object, tmp_path: Path) -> None:
        from aas_editor.treeviews.treeview_pack import readTemplateSubmodels

        (tmp_path / "broken.json").write_text("not json")

        assert readTemplateSubmodels(tmp_path / "broken.json") == []


class TestDragAndDrop:
    def test_only_local_aas_files_are_taken(self, qapp: object) -> None:
        from PyQt6.QtCore import QMimeData, QUrl

        from aas_editor.treeviews.treeview_pack import PackTreeView

        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile("/a/b.AASX"), QUrl.fromLocalFile("/a/c.pdf"),
                      QUrl("https://example.com/d.json")])
        assert PackTreeView.droppedAasFiles(data) == ["/a/b.AASX"]
        text = QMimeData()
        text.setText("just text")
        assert PackTreeView.droppedAasFiles(text) == []


def test_collapse_recursively_collapses_children(qapp: object) -> None:
    from aas_editor_test.test_performance import newPackTreeView
    from aas_editor.package import Package
    from aas_editor_test.conftest import TEST_FILES_DIR

    view = newPackTreeView()
    view.add_pack_to_tree(
        Package(TEST_FILES_DIR / "IDTA 02002-1-0_Template_ContactInformation.json")
    )
    view.expandAll()
    pack = view.model().index(0, 0)
    child = view.model().index(0, 0, pack)
    view.collapseRecursively(pack)
    assert not view.isExpanded(pack) and not view.isExpanded(child)


def test_paste_on_a_group_takes_its_type_only(qapp: object, tmp_path: Path) -> None:
    """A submodel pasted on "Files" took the place of all embedded files."""
    import io

    from aas_editor.models.table_standard import history
    from aas_editor.package import Package
    from aas_editor.settings.app_settings import NAME_ROLE
    from aas_editor_test.test_performance import newPackTreeView

    view = newPackTreeView()
    for name in ("a", "b"):
        pack = Package()
        pack.file = tmp_path / f"{name}.aasx"
        pack.add(Submodel(f"urn:{name}", id_short=name))
        pack.fileStore.add_file(f"/{name}.txt", io.BytesIO(b"x"), "text/plain")
        view.add_pack_to_tree(pack)
    model = view.model()
    source, target = (
        {index.data(NAME_ROLE): index for row in range(model.rowCount(top))
         if (index := model.index(row, 0, top)).isValid()}
        for top in (model.index(0, 0), model.index(1, 0)))

    view.onOneItemCopy(model.index(0, 0, source["submodels"]))
    for group in ("fileStore", "shells", "concept_descriptions"):
        view.setCurrentIndex(target[group])
        assert not view.isPasteOk(target[group])
        view.onPaste()
    assert list(pack.fileStore) == ["/b.txt"] and pack.numOfSubmodels == 1

    view.onOneItemCopy(model.index(0, 0, source["fileStore"]))
    view.setCurrentIndex(target["fileStore"])
    view.onPaste()
    assert sorted(pack.fileStore) == ["/a.txt", "/b.txt"]
    assert history.undo() and list(pack.fileStore) == ["/b.txt"]
