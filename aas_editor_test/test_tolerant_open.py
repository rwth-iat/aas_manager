"""Tolerant mode reports what it dropped; saving over the file warns."""
# QtWebEngineWidgets must be imported before the QApplication exists (qapp)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
from pathlib import Path

import pytest
from PyQt6.QtWidgets import QMessageBox

from aas_editor_test.conftest import TEST_FILES_DIR
from aas_editor_test.test_open_async import openedFiles, waitUntil
from aas_editor_test.test_performance import newPackTreeView

SAMPLE = TEST_FILES_DIR / "IDTA 02002-1-0_Template_ContactInformation.json"


@pytest.fixture
def brokenJson(tmp_path) -> Path:
    """One wrong qualifier value: tolerant mode drops its whole collection."""
    file = tmp_path / "broken.json"
    file.write_text(SAMPLE.read_text().replace('"valueType": "xs:string"',
                                               '"valueType": "xs:strin"', 1))
    return file


@pytest.fixture
def brokenXml(qapp, tmp_path) -> Path:
    import io

    from basyx.aas.adapter.xml import write_aas_xml_file

    from aas_editor.package import Package

    out = io.BytesIO()
    write_aas_xml_file(out, Package(SAMPLE).objStore)
    text = out.getvalue().decode().replace("><", ">\n<")  # one element per line
    file = tmp_path / "broken.xml"
    file.write_text(text.replace("<aas:valueType>xs:string</aas:valueType>", "", 1))
    return file


class TestDroppedObjects:
    def test_strict_reading_fails(self, qapp, brokenJson) -> None:
        from aas_editor.package import Package

        with pytest.raises(Exception):
            Package(brokenJson)

    def test_json_drop_names_the_object_and_reason(self, qapp, brokenJson) -> None:
        from aas_editor.package import Package

        pack = Package(brokenJson, failsafe=True)
        [dropped] = pack.dropped  # the follow-up "expected a SubmodelElement" too
        assert dropped.type == "SubmodelElementCollection"
        assert dropped.idShort == "ContactInformation"
        assert "xs:strin" in dropped.reason
        assert dropped.text() == \
            f"SubmodelElementCollection 'ContactInformation': {dropped.reason}"

    def test_xml_drop_has_line(self, qapp, brokenXml) -> None:
        from aas_editor.package import Package

        pack = Package(brokenXml, failsafe=True)
        assert pack.dropped
        first = pack.dropped[0]
        assert first.line is not None and first.text().startswith(f"Line {first.line}:")

    def test_strict_reading_drops_nothing(self, qapp) -> None:
        from aas_editor.package import Package

        assert Package(SAMPLE).dropped == []
        assert Package(SAMPLE, failsafe=True).dropped == []


class TestOpenAndSave:
    def test_tolerant_open_reports_dropped(self, qapp, brokenJson, monkeypatch) -> None:
        monkeypatch.setattr(QMessageBox, "exec",
                            lambda box: QMessageBox.StandardButton.Yes)
        view = newPackTreeView()
        reported = []
        view.packOpenedTolerantly.connect(reported.append)
        view.openPack(str(brokenJson))
        assert waitUntil(qapp, lambda: openedFiles(view) == {brokenJson.absolute()})
        [pack] = reported
        assert len(pack.dropped) == 1

    def openTolerantly(self, qapp, file: Path):
        from aas_editor.package import Package

        view = newPackTreeView()
        pack = Package(file, failsafe=True)
        view.add_pack_to_tree(pack)
        return view, pack

    def answer(self, monkeypatch, button) -> list:
        asked = []

        def exec(box):
            asked.append(box.text())
            return button

        monkeypatch.setattr(QMessageBox, "exec", exec)
        return asked

    def test_saving_over_the_file_warns_and_can_cancel(
            self, qapp, brokenJson, monkeypatch) -> None:
        view, pack = self.openTolerantly(qapp, brokenJson)
        before = brokenJson.read_text()
        asked = self.answer(monkeypatch, QMessageBox.StandardButton.Cancel)
        assert not view.savePack(pack)
        assert "1 object" in asked[0] and "lost" in asked[0]
        assert brokenJson.read_text() == before

    def test_save_anyway_saves_and_forgets_the_drops(
            self, qapp, brokenJson, monkeypatch) -> None:
        view, pack = self.openTolerantly(qapp, brokenJson)
        cleared = []
        view.droppedObjectsSaved.connect(cleared.append)
        self.answer(monkeypatch, QMessageBox.StandardButton.Save)
        assert view.savePack(pack)
        assert pack.dropped == [] and cleared == [str(brokenJson.absolute())]

    def test_saving_as_other_file_does_not_warn(
            self, qapp, brokenJson, tmp_path, monkeypatch) -> None:
        view, pack = self.openTolerantly(qapp, brokenJson)
        asked = self.answer(monkeypatch, QMessageBox.StandardButton.Cancel)
        assert view.savePack(pack, str(tmp_path / "copy.json"))
        assert asked == []

    def test_saving_as_other_file_forgets_the_original(
            self, qapp, brokenJson, tmp_path, monkeypatch) -> None:
        """The original is no longer open: its notice and problems are stale."""
        view, pack = self.openTolerantly(qapp, brokenJson)
        cleared = []
        view.droppedObjectsSaved.connect(cleared.append)
        assert view.savePack(pack, str(tmp_path / "copy.json"))
        assert cleared == [str(brokenJson.absolute())]

    def test_saving_back_over_the_original_still_warns(
            self, qapp, brokenJson, tmp_path, monkeypatch) -> None:
        view, pack = self.openTolerantly(qapp, brokenJson)
        assert view.savePack(pack, str(tmp_path / "copy.json"))
        assert view.savePack(pack)  # over the copy: nothing of it is lost
        before = brokenJson.read_text()
        asked = self.answer(monkeypatch, QMessageBox.StandardButton.Cancel)
        assert not view.savePack(pack, str(brokenJson))
        assert "broken" in asked[0] and "lost" in asked[0]
        assert brokenJson.read_text() == before

    def test_symlink_to_the_original_warns(
            self, qapp, brokenJson, tmp_path, monkeypatch) -> None:
        view, pack = self.openTolerantly(qapp, brokenJson)
        link = tmp_path / "link.json"
        link.symlink_to(brokenJson)
        assert view.savePack(pack, str(tmp_path / "copy.json"))
        asked = self.answer(monkeypatch, QMessageBox.StandardButton.Cancel)
        assert not view.savePack(pack, str(link))
        assert asked


def test_missing_embedded_file_is_not_a_dropped_object(qapp, tmp_path) -> None:
    """The File element stays; saving names the file, nothing would be lost."""
    from basyx.aas import model
    from basyx.aas.adapter.aasx import AASXWriter, DictSupplementaryFileContainer

    from aas_editor.package import Package

    submodel = model.Submodel("urn:sm", id_short="SM", submodel_element=[
        model.File("Manual", "application/pdf", "/aasx/files/manual.pdf")])
    file = tmp_path / "missing.aasx"
    with AASXWriter(file.as_posix()) as writer:  # skips the missing file
        writer.write_all_aas_objects("/aasx/data.json",
                                     model.DictIdentifiableStore([submodel]),
                                     DictSupplementaryFileContainer(), True)
    pack = Package(file, failsafe=True)
    assert pack.dropped == []
    assert pack.missingSupplementaryFiles() == ["/aasx/files/manual.pdf"]
    with pytest.raises(ValueError, match="/aasx/files/manual.pdf"):
        pack.write()
