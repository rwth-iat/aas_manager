# QtWebEngineWidgets must be imported before the QApplication exists (qapp)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
import json
import shutil
import zipfile
from pathlib import Path

import pytest

from aas_editor_test.test_deep_search import pack  # noqa: F401  fixture
from aas_editor_test.test_item_views import pane  # noqa: F401  fixture

TEMPLATES = Path(__file__).parent.parent / "aas_editor" / "submodel_templates"
TECHNICAL_DATA = TEMPLATES / "Technical_Data" / "2" / "0" / \
    "IDTA 02003_Sample_TechnicalData.json"
HANDOVER = TEMPLATES / "Handover Documentation" / "2" / "0" / \
    "IDTA 02004-2-0_Example_HandoverDocumentation.aasx"
HANDOVER_PART = "aasx/https___demo_com_ContactInformationAAS/" \
                "https___demo_com_ContactInformationAAS.aas.xml"
ENVIRONMENT = {"submodels": [{"modelType": "Submodel", "id": "urn:sm",
                              "idShort": "1bad"}]}


@pytest.fixture
def technicalData(tmp_path) -> Path:
    return Path(shutil.copy(TECHNICAL_DATA, tmp_path))


@pytest.fixture
def handover(tmp_path) -> Path:
    return Path(shutil.copy(HANDOVER, tmp_path))


@pytest.fixture
def repair(qapp):
    from aas_editor.widgets.repair_view import RepairView

    view = RepairView()
    view.resize(800, 600)
    view.show()
    return view


def answer(monkeypatch, button) -> list:
    from PyQt6.QtWidgets import QMessageBox

    asked = []

    def exec(box) -> int:
        asked.append(box.text())
        return button

    monkeypatch.setattr(QMessageBox, "exec", exec)
    return asked


def problems(view) -> list:
    problemList = view.view.problemList
    return [problemList.item(i).text() for i in range(problemList.count())]


def test_check_xml_text(qapp) -> None:
    from aas_editor.utils.file_check import checkXmlText

    with zipfile.ZipFile(HANDOVER) as package:
        text = package.read(HANDOVER_PART).decode()
    found = checkXmlText(text)
    assert len(found) == 28
    assert all(problem.line for problem in found)
    assert checkXmlText("<a")[0].message.startswith("Invalid XML")


def test_backup_path_never_overwrites(tmp_path) -> None:
    from aas_editor.widgets.repair_view import backupPath

    file = tmp_path / "x.json"
    assert backupPath(file) == tmp_path / "x.json.bak"
    (tmp_path / "x.json.bak").write_text("old")
    assert backupPath(file) == tmp_path / "x.json.bak2"
    (tmp_path / "x.json.bak2").write_text("old")
    assert backupPath(file) == tmp_path / "x.json.bak3"


class TestJsonViewFileMode:
    @pytest.fixture
    def view(self, qapp):
        from aas_editor.utils.json_check import checkEnvironment
        from aas_editor.widgets.json_view import JsonView

        view = JsonView(checker=checkEnvironment, rootType="Environment")
        view.show()
        return view

    def test_checks_whole_file_and_fixes(self, view) -> None:
        view.showText(json.dumps(ENVIRONMENT, indent=2))
        view.runCheck()
        item = view.problemList.item(0)
        assert "idShort" in item.text() and "✎" in item.text()
        view.problemList.itemDoubleClicked.emit(item)
        assert json.loads(view.editor.text())["submodels"][0]["idShort"] != "1bad"
        assert view.isDirty()

    def test_completes_environment_fields(self, view) -> None:
        view.showText("{\n  \n}")
        view.editor.SendScintilla(view.editor.SCI_GOTOPOS, 4)
        view.showCompletions()
        assert view.editor.isListActive()
        view.editor.userListActivated.emit(1, "submodels")
        assert '"submodels": ' in view.editor.text()


class TestRepairJson:
    def test_shows_file_with_its_problems(self, repair, technicalData) -> None:
        repair.openFile(technicalData)
        assert repair.view.editor.text() == \
            technicalData.read_bytes().decode("utf-8-sig")
        assert repair.titleLabel.text() == f"Repairing {technicalData.name}"
        repair.view.runCheck()
        assert len(problems(repair)) > 30
        assert repair.view.applyBtn.isHidden() and repair.view.revertBtn.isHidden()
        assert not repair.view.isDirty()

    def test_save_keeps_backup_and_emits(self, repair, technicalData) -> None:
        original = technicalData.read_bytes()
        saved = []
        repair.saved.connect(saved.append)
        repair.openFile(technicalData)
        repair.view.editor.setText('{"submodels": []}')
        assert repair.saveAndOpen()
        assert technicalData.read_text("utf-8") == '{"submodels": []}'
        backup = technicalData.with_name(f"{technicalData.name}.bak")
        assert backup.read_bytes() == original
        assert saved == [str(technicalData)]

    def test_one_backup_of_the_original_per_file(self, repair, technicalData,
                                                  tmp_path) -> None:
        original = technicalData.read_bytes()
        repair.openFile(technicalData)
        repair.view.editor.setText("{}")
        repair.saveAndOpen()
        repair.openFile(technicalData, readerError="x")  # again after a failed open
        repair.view.editor.setText("[]")
        repair.saveAndOpen()
        backups = sorted(p.name for p in technicalData.parent.glob("*.bak*"))
        assert backups == [f"{technicalData.name}.bak"]
        assert technicalData.with_name(f"{technicalData.name}.bak").read_bytes() == \
            original
        other = Path(shutil.copy(TECHNICAL_DATA, tmp_path / "other.json"))
        repair.openFile(other)  # another file: its own backup
        repair.view.editor.setText("{}")
        repair.saveAndOpen()
        assert other.with_name("other.json.bak").read_bytes() == original

    def test_new_repair_of_same_file_backs_it_up_again(self, repair,
                                                         technicalData) -> None:
        repair.openFile(technicalData)
        repair.view.editor.setText("{}")
        repair.saveAndOpen()  # opened fine, then broken again outside
        technicalData.write_text("broken later")
        repair.openFile(technicalData)  # a new repair, not a retry
        repair.view.editor.setText("[]")
        repair.saveAndOpen()
        backup2 = technicalData.with_name(f"{technicalData.name}.bak2")
        assert backup2.read_text() == "broken later"

    def test_close_with_edits_asks(self, repair, technicalData, monkeypatch) -> None:
        from PyQt6.QtWidgets import QMessageBox

        closed = []
        repair.closed.connect(lambda: closed.append(True))
        repair.openFile(technicalData)
        repair.view.editor.setText("{}")
        asked = answer(monkeypatch, QMessageBox.StandardButton.Cancel)
        assert not repair.closeRepair()
        assert asked and not closed
        answer(monkeypatch, QMessageBox.StandardButton.Discard)
        assert repair.closeRepair()
        assert closed == [True]
        assert technicalData.read_bytes() == TECHNICAL_DATA.read_bytes()

    def test_close_without_edits_asks_nothing(self, repair, technicalData,
                                              monkeypatch) -> None:
        repair.openFile(technicalData)
        asked = answer(monkeypatch, 0)
        assert repair.closeRepair()
        assert asked == []


class TestRepairXmlInAasx:
    def test_shows_aas_part_with_problem_lines(self, repair, handover) -> None:
        from PyQt6.Qsci import QsciLexerXML

        repair.openFile(handover)
        assert isinstance(repair.view.editor.lexer, QsciLexerXML)
        assert HANDOVER_PART in repair.titleLabel.text()
        repair.view.runCheck()
        found = problems(repair)
        assert len(found) == 28 and found[0].startswith("Line ")
        line = int(found[0].split()[1].rstrip(":"))
        assert repair.view.editor.markersAtLine(line - 1)
        repair.view.problemList.itemClicked.emit(repair.view.problemList.item(0))
        assert repair.view.editor.getCursorPosition()[0] == line - 1

    def test_save_replaces_only_the_part(self, repair, handover) -> None:
        repair.openFile(handover)
        text = repair.view.editor.text().replace("</environment>",
                                                 "<!-- fixed --></environment>")
        repair.view.editor.setText(text)
        assert repair.saveAndOpen()
        with zipfile.ZipFile(HANDOVER) as old, zipfile.ZipFile(handover) as new:
            assert new.namelist() == old.namelist()
            for name in old.namelist():
                if name != HANDOVER_PART:
                    assert new.read(name) == old.read(name)
            assert new.read(HANDOVER_PART).decode() == text
        assert handover.with_name(f"{handover.name}.bak").read_bytes() == \
            HANDOVER.read_bytes()


def test_failed_part_replace_leaves_no_temp_file(handover, monkeypatch) -> None:
    from aas_editor.widgets.repair_view import _replacePart

    def full(*args, **kwargs):
        raise OSError("No space left on device")
    monkeypatch.setattr(zipfile.ZipFile, "writestr", full)
    with pytest.raises(OSError):
        _replacePart(handover, HANDOVER_PART, b"<environment/>")
    assert not handover.with_name(f"{handover.name}.tmp").exists()
    assert handover.read_bytes() == HANDOVER.read_bytes()


def test_repair_xml_file(repair, tmp_path) -> None:
    with zipfile.ZipFile(HANDOVER) as package:
        xml = tmp_path / "env.xml"
        xml.write_bytes(package.read(HANDOVER_PART))
    repair.openFile(xml)
    assert repair.titleLabel.text() == "Repairing env.xml"
    repair.view.runCheck()
    assert len(problems(repair)) == 28


def test_xml_declared_in_another_encoding(repair, tmp_path) -> None:
    """Saved as UTF-8: the declaration must say so, or umlauts are read garbled."""
    from lxml import etree

    xml = tmp_path / "env.xml"
    xml.write_text("<?xml version='1.0' encoding='ISO-8859-1'?>\n<a>x</a>")
    repair.openFile(xml)
    text = repair.view.editor.text()
    repair.view.editor.setText(text.replace("x</a>", "Prüfung</a>"))
    assert repair.saveAndOpen()
    assert etree.parse(xml).getroot().text == "Prüfung"


def test_not_repairable_file(repair, tmp_path) -> None:
    file = tmp_path / "x.aasx"
    file.write_bytes(b"no zip")
    with pytest.raises(ValueError):
        repair.openFile(file)


class TestItemPane:
    def test_repair_replaces_views_until_closed(self, pane, technicalData) -> None:
        assert pane.repairFile(technicalData)
        assert pane.paneStack.currentWidget() is pane.repairView
        assert pane.canFind()
        pane.find()
        assert not pane.repairView.view.findBar.isHidden()
        pane.repairView.closeBtn.click()
        assert pane.paneStack.currentWidget() is pane.normalPage

    def test_unreadable_file_warns(self, pane, tmp_path, monkeypatch) -> None:
        from PyQt6.QtWidgets import QMessageBox

        warned = []
        monkeypatch.setattr(QMessageBox, "warning",
                            lambda *args: warned.append(args[2]))
        file = tmp_path / "x.aasx"
        file.write_bytes(b"no zip")
        assert not pane.repairFile(file)
        assert warned
        assert pane.paneStack.currentWidget() is pane.normalPage


class TestProblemsPanel:
    def test_file_entry_offers_repair(self, qapp, pack, tmp_path) -> None:  # noqa: F811
        from aas_editor.utils.file_check import FileCheck
        from aas_editor.widgets.problems_panel import ProblemsPanel

        panel = ProblemsPanel(packs=lambda: [pack])
        file = tmp_path / "broken.json"
        panel.showFileCheck(FileCheck(file), "ValueError: bad file")
        requested = []
        panel.repairRequested.connect(requested.append)
        menu = panel.fileMenu(str(file))
        first = menu.actions()[0]
        assert first.text() == "Repair in AAS Manager"
        first.trigger()
        assert requested == [str(file)]

    def test_open_file_offers_no_repair(self, qapp, tmp_path) -> None:
        """Opened tolerantly: a repair would not reload the open file."""
        from aas_editor.utils.file_check import FileCheck
        from aas_editor.widgets.problems_panel import ProblemsPanel

        file = tmp_path / "broken.json"

        class OpenPack:
            pass

        OpenPack.file = file
        panel = ProblemsPanel(packs=lambda: [OpenPack()])
        panel.showFileCheck(FileCheck(file), "ValueError: bad file")
        texts = [action.text() for action in panel.fileMenu(str(file)).actions()]
        assert "Repair in AAS Manager" not in texts

    def test_remove_matches_relative_path(self, qapp, pack, tmp_path,  # noqa: F811
                                          monkeypatch) -> None:
        from aas_editor.utils.file_check import FileCheck
        from aas_editor.widgets.problems_panel import ProblemsPanel

        monkeypatch.chdir(tmp_path)
        panel = ProblemsPanel(packs=lambda: [pack])
        panel.showFileCheck(FileCheck(Path("broken.json")), "ValueError: bad file")
        panel.removeFileCheck(tmp_path / "broken.json")
        assert panel.resultsView.model().rowCount() == 0


class FakeWindow:
    """Only what the notice methods of EditorApp touch."""
    def __init__(self):
        self._fileChecks = {}
        self.notices = []
        self.repaired = []
        self.opened = []
        self.removed = []
        self.dismissed = []
        self._repairedFiles = set()
        self._notices = {}

    def _showNotice(self, file, text, actions) -> None:
        self.notices.append(actions)

    def _dismissNotice(self, file) -> None:
        self.dismissed.append(file)

    def repairFile(self, file) -> None:
        self.repaired.append(file)


@pytest.mark.parametrize("tolerant", [False, True])
def test_failed_open_offers_repair_first(qapp, tolerant) -> None:
    from aas_editor.editorApp import EditorApp

    window = FakeWindow()
    EditorApp.showOpenFailed(window, "/x/broken.json", tolerant, "ValueError")
    assert window.notices[0][0] == "Repair in AAS Manager"
    EditorApp._onNoticeAction(window, "/x/broken.json", "Repair in AAS Manager")
    assert window.repaired == ["/x/broken.json"]


def test_repaired_file_is_opened(qapp, tmp_path) -> None:
    from aas_editor.editorApp import EditorApp

    window = FakeWindow()
    file = str(tmp_path / "broken.json")
    window._fileChecks[file] = object()

    class Panel:
        def removeFileCheck(self, path) -> None:
            window.removed.append(path)

    class Tree:
        def openPack(self, path, onOpened=None) -> None:
            window.opened.append(path)
            assert window._repairedFiles  # a failure now returns to the editor
            onOpened(object())  # opened fine

    window.problemsPanel = Panel()
    window.mainTreeView = Tree()
    EditorApp.openRepaired(window, file)
    assert window.dismissed and window.removed == [Path(file)]
    assert window.opened == [file] and not window._fileChecks
    assert not window._repairedFiles  # a later failure shows the notice again


class TestReopenAfterFailedOpen:
    def test_reader_error_shown_and_backup_kept(self, repair, technicalData) -> None:
        repair.openFile(technicalData)
        repair.view.editor.setText(repair.view.editor.text().replace(
            '"assetType": ""', '"assetType": "x"', 1))
        assert repair.saveAndOpen()
        # Opening failed again: back to the editor, with the reason
        repair.openFile(technicalData, readerError="Constraint AASd-109")
        assert not repair.errorLabel.isHidden()
        assert "AASd-109" in repair.errorLabel.text()
        assert '"assetType": "x"' in repair.view.editor.text()  # what was saved
        repair.view.editor.setText(repair.view.editor.text() + " ")
        assert repair.saveAndOpen()
        assert sorted(p.name for p in technicalData.parent.glob("*.bak*")) == \
            [f"{technicalData.name}.bak"]  # still the one original

    def test_no_error_line_for_a_new_repair(self, repair, technicalData) -> None:
        repair.openFile(technicalData)
        assert repair.errorLabel.isHidden()


def test_failed_open_after_repair_returns_to_the_editor(qapp, tmp_path) -> None:
    from aas_editor.editorApp import EditorApp

    window = FakeWindow()
    file = str(tmp_path / "broken.json")
    window._repairedFiles.add(str(Path(file).absolute()))
    reopened = []

    class Pane:
        def repairFile(self, path, readerError=None) -> None:
            reopened.append((path, readerError))

    window.itemPane = Pane()
    EditorApp.showOpenFailed(window, file, False, "Constraint AASd-109")
    assert reopened == [(Path(file), "Constraint AASd-109")]
    assert window.notices == []  # the editor says why, no notice
    assert not window._repairedFiles


def test_new_open_drops_failures_of_files_not_open(qapp, tmp_path) -> None:
    from aas_editor.editorApp import EditorApp

    window = FakeWindow()
    failed, opened = str(tmp_path / "failed.json"), str(tmp_path / "open.json")
    window._notices = {failed: object(), opened: object()}
    window._fileChecks = {failed: object()}
    calls = []

    class Panel:
        def removeUnopened(self, openFiles) -> None:
            calls.append(openFiles)

    class Model:
        def openedFiles(self):
            return {Path(opened)}

    window.problemsPanel, window.packTreeModel = Panel(), Model()
    EditorApp._onUserOpen(window)
    assert window.dismissed == [failed]
    assert calls == [{Path(opened)}] and window._fileChecks == {}


def test_broken_rels_cannot_be_repaired(repair, tmp_path) -> None:
    import zipfile

    file = tmp_path / "broken.aasx"
    with zipfile.ZipFile(file, "w") as package:
        package.writestr("_rels/.rels", "<not xml")
    with pytest.raises(ValueError, match="No AAS part"):
        repair.openFile(file)  # a message for the user, not a crash


def test_long_file_name_leaves_room_for_the_buttons(repair, tmp_path) -> None:
    file = tmp_path / f"{'long_name_' * 15}.json"
    file.write_text(json.dumps(ENVIRONMENT))
    repair.openFile(file)
    repair.resize(500, 400)
    repair.grab()  # lays out
    for button in (repair.saveBtn, repair.closeBtn):
        assert button.width() >= button.sizeHint().width()
    assert repair.width() == 500


def damagePart(file: Path, part: str) -> None:
    """Overwrite the start of a part's compressed data."""
    with zipfile.ZipFile(file) as package:
        start = package.getinfo(part).header_offset + 30 + len(part.encode())
    data = bytearray(file.read_bytes())
    data[start:start + 60] = b"\xff" * 60
    file.write_bytes(data)


def test_damaged_package_is_a_plain_message(repair, handover, monkeypatch) -> None:
    from PyQt6.QtWidgets import QMessageBox

    from aas_editor.utils.file_check import checkFile

    damagePart(handover, "aasx/files/datasheet_en.pdf")
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warned.append(args[2]))
    repair.openFile(handover)
    before = handover.read_bytes()
    assert not repair.saveAndOpen()  # another part cannot be copied
    assert "could not be saved" in warned[0] and handover.read_bytes() == before
    damagePart(handover, HANDOVER_PART)
    with pytest.raises(ValueError, match="could not be read"):
        repair.openFile(handover)
    assert checkFile(handover).error.startswith("The file could not be read")


def test_save_part_keeps_link_and_mode(repair, handover) -> None:
    handover.chmod(0o640)
    link = handover.with_name("link.aasx")
    link.symlink_to(handover)
    repair.openFile(link)
    repair.view.editor.setText(repair.view.editor.text() + " ")
    assert repair.saveAndOpen()
    assert link.is_symlink()
    assert handover.stat().st_mode & 0o777 == 0o640
    with zipfile.ZipFile(handover) as package:
        assert package.read(HANDOVER_PART).endswith(b" ")


def test_read_only_package_is_not_overwritten(repair, handover, monkeypatch) -> None:
    from PyQt6.QtWidgets import QMessageBox

    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warned.append(args[2]))
    repair.openFile(handover)
    handover.chmod(0o440)
    before = handover.read_bytes()
    assert not repair.saveAndOpen()
    assert "read-only" in warned[0] and handover.read_bytes() == before


def test_opens_the_part_with_problems(repair, tmp_path) -> None:
    rels = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/' \
           'relationships">{}</Relationships>'
    specs = "".join(f'<Relationship Id="r{i}" Target="/aasx/{i}.json" Type='
                    f'"http://admin-shell.io/aasx/relationships/aas-spec"/>'
                    for i in range(2))
    file = tmp_path / "two.aasx"
    with zipfile.ZipFile(file, "w") as package:
        package.writestr("aasx/_rels/aasx-origin.rels", rels.format(specs))
        package.writestr("aasx/0.json", "{}")
        package.writestr("aasx/1.json", json.dumps(ENVIRONMENT))
    repair.openFile(file)
    assert repair.part == "aasx/1.json"


def test_many_problems_are_located_fast(qapp, monkeypatch) -> None:
    from aas_editor.utils import file_check
    from aas_editor.widgets.repair_view import xmlProblems

    # Counted, not timed: it asked for the name of every sibling for each problem
    names = []
    qName = file_check.etree.QName
    monkeypatch.setattr(file_check.etree, "QName",
                        lambda element: names.append(1) or qName(element))

    lines = [f"<submodel><idShort>1bad{i}</idShort><id>u{i}</id></submodel>"
             for i in range(500)]
    text = "\n".join(['<environment xmlns="https://admin-shell.io/aas/3/1"><submodels>',
                      *lines, "</submodels></environment>"])
    found = xmlProblems(text)
    assert len(names) < 10 * len(found)
    assert len(found) == 500
    assert text[found[-1].start:found[-1].end] == lines[-1]
    assert "submodel '1bad499' › idShort" in found[-1].message


def test_line_numbers_of_long_files_are_not_cut(qapp) -> None:
    from PyQt6.Qsci import QsciScintilla

    from aas_editor.widgets.jsonEditor import JSONEditor

    editor = JSONEditor()
    editor.setText("\n" * 123_456)
    needed = editor.SendScintilla(
        QsciScintilla.SCI_TEXTWIDTH, QsciScintilla.STYLE_LINENUMBER, b"123456"
    )
    assert editor.marginWidth(0) >= needed
