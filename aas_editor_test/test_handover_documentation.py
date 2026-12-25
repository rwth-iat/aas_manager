import json
from pathlib import Path
from types import SimpleNamespace

import pytest

# QtWebEngineWidgets must be imported before the QApplication exists (qapp fixture)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
from basyx.aas.adapter.json import AASToJsonEncoder

TITLE = 'Betriebsanleitung für "XYZ"'
DESCRIPTION = "Zeile 1\nZeile 2"


def _strings(node):
    if isinstance(node, dict):
        for value in node.values():
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)
    elif isinstance(node, str):
        yield node


class TestFinishHandoverDocumentation:
    def test_text_survives_round_trip(self, qapp: object, tmp_path: Path, monkeypatch) -> None:
        from aas_editor.tools.handover_doc_llm.documentation_generator import json2document
        from aas_editor.tools.handover_doc_llm.handover_documentation_tool import HandoverDocumentationToolDialog

        monkeypatch.chdir(tmp_path)
        answer = json.dumps({"document": {
            "documentId": {"documentDomainId": "example", "documentIdentifier": "222-101"},
            "documentClassification": {"classId": "03-02"},
            "documentVersion": {"title": {"de": TITLE}, "description": {"de": DESCRIPTION},
                                "keyWords": {"de": "Handbuch"}, "language": ["de"], "version": "1"},
        }})
        emitted = []
        dialog = SimpleNamespace(
            documents=[json2document(answer, "manual.pdf")],
            idLineEdit=SimpleNamespace(text=lambda: "urn:handover"),
            handoverExtracted=SimpleNamespace(emit=emitted.append),
            accept=lambda: None,
        )

        HandoverDocumentationToolDialog.finish_handover_documentation(dialog)

        texts = set(_strings(json.loads(json.dumps(emitted[0], cls=AASToJsonEncoder))))
        assert TITLE in texts
        assert DESCRIPTION in texts
        assert not (tmp_path / "handover_sm.json").exists()


@pytest.fixture
def handover_dialog(qapp: object):
    from PyQt6 import sip
    from aas_editor.tools.handover_doc_llm.handover_documentation_tool import HandoverDocumentationToolDialog

    dialog = HandoverDocumentationToolDialog()
    yield dialog
    # A QWebEngineView left for interpreter shutdown can segfault Chromium's teardown
    sip.delete(dialog)


class TestProcessPdf:
    def test_second_pdf_is_refused_while_processing(self, handover_dialog, monkeypatch) -> None:
        from PyQt6.QtWidgets import QMessageBox
        from aas_editor.tools.handover_doc_llm import handover_documentation_tool as tool

        monkeypatch.setattr(tool.PdfProcessingThread, "start", lambda self: None)
        boxes = []
        monkeypatch.setattr(QMessageBox, "information", lambda parent, title, text: boxes.append(title))
        dialog = handover_dialog

        dialog.processPdf("a.pdf")
        dialog.processPdf("b.pdf")

        assert dialog.current_file == "a.pdf"
        assert boxes == ["Processing"]
        assert not dialog.chooseButton.isEnabled()
        dialog.cleanup_thread()
        assert dialog.chooseButton.isEnabled()

    @pytest.mark.parametrize("urls, expected", [
        (["https://example.com/manual.pdf"], []),  # a link from a browser
        (["file:///tmp/notes.txt"], []),
        (["file:///tmp/a.pdf", "file:///tmp/b.pdf"], ["/tmp/a.pdf"]),
    ])
    def test_drop_takes_one_local_pdf(self, handover_dialog, urls, expected) -> None:
        from PyQt6.QtCore import QMimeData, QPointF, Qt, QUrl
        from PyQt6.QtGui import QDragEnterEvent, QDropEvent

        view = handover_dialog.html_renderer
        dropped = []
        view.fileDropped.disconnect()
        view.fileDropped.connect(dropped.append)
        mime = QMimeData()
        mime.setUrls([QUrl(url) for url in urls])
        enter = QDragEnterEvent(QPointF(1, 1).toPoint(), Qt.DropAction.CopyAction, mime,
                                Qt.MouseButton.LeftButton,
                                Qt.KeyboardModifier.NoModifier)
        enter.ignore()
        view.dragEnterEvent(enter)
        view.dropEvent(QDropEvent(QPointF(1, 1), Qt.DropAction.CopyAction, mime,
                                  Qt.MouseButton.LeftButton,
                                  Qt.KeyboardModifier.NoModifier))

        assert enter.isAccepted() == bool(expected)
        assert dropped == expected

    def test_error_text_is_escaped(self, handover_dialog, monkeypatch) -> None:
        dialog = handover_dialog
        pages = []
        monkeypatch.setattr(dialog.html_renderer, "setHtml", pages.append)

        dialog.on_processing_error('File "x.py", line 1, in <module>\n<script>alert(1)</script>')

        assert "&lt;module&gt;" in pages[0]
        assert "&lt;script&gt;" in pages[0]
        assert "<script>" not in pages[0]
        assert "\n" in pages[0]


class TestLimitContext:
    def test_pages_cut_at_cap_in_order(self, qapp: object) -> None:
        from langchain_core.documents import Document
        from aas_editor.tools.handover_doc_llm.handover_documentation_tool import limit_context

        pages = [Document(page_content=text) for text in ("aaaa", "bbbb", "cccc")]

        assert limit_context(pages, 100) == pages
        limited = limit_context(pages, 6)
        assert [page.page_content for page in limited] == ["aaaa", "bb"]


class TestSelectPages:
    @pytest.mark.parametrize("count, front, end, expected", [
        (20, "5", "0", [0, 1, 2, 3, 4]),
        (20, "", "", [0, 1, 2, 17, 18, 19]),
        (20, "-1", "", list(range(20))),
        (4, "", "", [0, 1, 2, 3]),
    ])
    def test_selected_pages(self, qapp: object, count: int, front: str, end: str, expected: list) -> None:
        from langchain_core.documents import Document
        from aas_editor.tools.handover_doc_llm.handover_documentation_tool import select_pages

        pages = [Document(page_content=str(i)) for i in range(count)]

        assert [int(page.page_content) for page in select_pages(pages, front, end)] == expected


class TestJson2Document:
    def test_invalid_json_raises(self, qapp: object) -> None:
        from aas_editor.tools.handover_doc_llm.documentation_generator import json2document

        with pytest.raises(json.JSONDecodeError):
            json2document('{"document": {,}}', "x.pdf")

    def test_fields_left_empty_as_prompted_are_accepted(self, qapp: object) -> None:
        # The prompt asks for empty entries when nothing is found: the schema
        # must not push the LLM to invent them
        from jsonschema import validate

        from aas_editor.tools.handover_doc_llm.config import RESPONSE_SCHEMA
        from aas_editor.tools.handover_doc_llm.documentation_generator import (
            documents2handover_documentation,
            json2document,
        )

        answer = {"document": {
            "documentId": {"documentDomainId": "", "documentIdentifier": ""},
            "documentClassification": {"classId": "03-02"},
            "documentVersion": {
                "title": {"en": "Manual"}, "subTitle": {},
                "description": {"en": "How to operate"}, "keyWords": {"en": "manual"},
                "version": "", "language": ["en"], "statusSetDate": "",
                "statusValue": "Released", "organizationShortName": "",
                "organizationOfficialName": "",
            },
        }}
        validate(instance=answer, schema=json.loads(RESPONSE_SCHEMA))
        document = json2document(json.dumps(answer), "x.pdf")
        json.dumps(documents2handover_documentation([document], id_="urn:x"),
                   cls=AASToJsonEncoder)


def _encrypted_pdf(path: Path) -> Path:
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 12 Tf 72 712 Td (Encrypted hello) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(content)
    # Owner password only, like manufacturer datasheets: opens without a password
    writer.encrypt(user_password="", owner_password="owner", algorithm="AES-128")
    writer.write(path)
    return path


class TestEncryptedPdf:
    def test_encrypted_pdf_text_is_read(self, qapp: object, tmp_path: Path) -> None:
        from aas_editor.tools.handover_doc_llm.handover_documentation_tool import load_pages

        docs = load_pages(str(_encrypted_pdf(tmp_path / "encrypted.pdf")))

        assert "Encrypted hello" in docs[0].page_content


class TestPdfProcessingThread:
    def test_pdf_text_reaches_llm_and_answer_is_emitted(self, qapp: object, tmp_path: Path, monkeypatch) -> None:
        from langchain_core.messages import AIMessage
        from langchain_core.runnables import RunnableLambda
        from aas_editor.tools.handover_doc_llm import handover_documentation_tool as tool

        answer = json.dumps({"document": {
            "documentId": {"documentDomainId": "example", "documentIdentifier": "222-101"},
            "documentClassification": {"classId": "03-02"},
            "documentVersion": {"title": {"en": "Manual"}, "subTitle": {}, "description": {"en": "Manual"},
                                "keyWords": {"en": "manual"}, "version": "1", "language": ["en"],
                                "statusSetDate": "2025-01-01", "statusValue": "Released",
                                "organizationShortName": "Example", "organizationOfficialName": "Example GmbH"},
        }})
        prompts = []
        fake_llm = RunnableLambda(lambda prompt: prompts.append(prompt.to_string()) or AIMessage(content=answer))
        monkeypatch.setattr(tool.PdfProcessingThread, "init_llm", lambda self, *args, **kwargs: fake_llm)
        thread = tool.PdfProcessingThread(str(_encrypted_pdf(tmp_path / "encrypted.pdf")), "Anthropic", "model",
                                          "key", pages_front="", pages_end="")
        emitted, errors = [], []
        thread.show_answer_dialog.connect(emitted.append)
        thread.processing_error.connect(errors.append)

        thread.run()

        assert errors == []
        assert "Encrypted hello" in prompts[0]
        assert json.loads(emitted[0]) == json.loads(answer)


def test_api_key_is_not_shown_when_switching_to_ollama(handover_dialog) -> None:
    dialog = handover_dialog
    providers = dialog.providerLineEdit
    providers.setCurrentIndex(
        next(i for i in range(providers.count()) if providers.itemText(i) != "Ollama")
    )
    dialog.apiKeyLineEdit.setText("sk-secret")
    providers.setCurrentText("Ollama")
    assert dialog.apiKeyLineEdit.text() == ""


def test_same_pdf_name_from_two_folders_stays_apart(handover_dialog) -> None:
    from PyQt6.QtWidgets import QListWidgetItem

    dialog = handover_dialog
    first = QListWidgetItem("manual.pdf")
    first.setToolTip("/a/manual.pdf")
    dialog.documentList.addItem(first)
    assert dialog.uniquePdfName("/a/manual.pdf") == "manual.pdf"  # same file again
    name = dialog.uniquePdfName("/b/manual.pdf")
    assert name != "manual.pdf" and name.endswith(".pdf")
    second = QListWidgetItem(name)
    second.setToolTip("/b/manual.pdf")
    dialog.documentList.addItem(second)
    assert dialog.pdfFiles() == {"manual.pdf": "/a/manual.pdf", name: "/b/manual.pdf"}


def test_pasted_api_key_is_stripped(handover_dialog, monkeypatch) -> None:
    # HTTP refuses such a header with an error, and a log line, naming the key
    from aas_editor.tools.handover_doc_llm import handover_documentation_tool as tool

    monkeypatch.setattr(tool.PdfProcessingThread, "start", lambda self: None)
    handover_dialog.apiKeyLineEdit.setText(" sk-secret\u2028")
    handover_dialog.processPdf("a.pdf")

    assert handover_dialog.processingThread.api_key == "sk-secret"
    handover_dialog.cleanup_thread()


def test_vertex_takes_no_api_key(handover_dialog) -> None:
    # ChatVertexAI ignores one: it signs in with the Google Cloud login
    providers = handover_dialog.providerLineEdit
    providers.setCurrentText("Google Vertex")
    assert not handover_dialog.apiKeyLineEdit.isEnabled()
    assert "gcloud" in handover_dialog.apiKeyLineEdit.placeholderText()
    providers.setCurrentText("OpenAI")
    assert handover_dialog.apiKeyLineEdit.isEnabled()


def _pdf_without_text(path: Path) -> Path:
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.write(path)
    return path


class TestProcessingErrors:
    """What the user reads when an extraction fails."""

    @staticmethod
    def run(monkeypatch, path: Path, answers: list, api_key: str = "key") -> tuple:
        """Run the thread with a fake LLM: errors shown, answers left over."""
        from langchain_core.messages import AIMessage
        from langchain_core.runnables import RunnableLambda
        from aas_editor.tools.handover_doc_llm import handover_documentation_tool as tool

        fake_llm = RunnableLambda(lambda prompt: AIMessage(content=answers.pop(0)))
        monkeypatch.setattr(tool.PdfProcessingThread, "init_llm",
                            lambda self, *args, **kwargs: fake_llm)
        thread = tool.PdfProcessingThread(str(path), "Anthropic", "model", api_key,
                                          pages_front="", pages_end="")
        errors = []
        thread.processing_error.connect(errors.append)
        thread.run()
        return errors, answers

    def test_pdf_without_text_is_not_sent(self, qapp, tmp_path, monkeypatch) -> None:
        # A scan has no text: the LLM would invent a document
        errors, left = self.run(
            monkeypatch, _pdf_without_text(tmp_path / "scan.pdf"), ["{}"] * 3)

        assert left == ["{}"] * 3
        assert "No text found" in errors[0]

    def test_only_selected_pages_are_read(self, qapp, tmp_path, monkeypatch) -> None:
        from pypdf import PageObject, PdfWriter
        from aas_editor.tools.handover_doc_llm.handover_documentation_tool import load_pages

        writer = PdfWriter()
        for _ in range(20):
            writer.add_blank_page(width=612, height=792)
        writer.write(tmp_path / "long.pdf")
        read = []
        monkeypatch.setattr(PageObject, "extract_text",
                            lambda page: read.append(page) or "text")

        docs = load_pages(str(tmp_path / "long.pdf"), "2", "1")

        assert [doc.metadata["page"] for doc in docs] == [0, 1, 19]
        assert len(read) == 3

    def test_reason_comes_before_traceback(self, qapp, tmp_path, monkeypatch) -> None:
        (tmp_path / "empty.pdf").write_bytes(b"")
        errors, _ = self.run(monkeypatch, tmp_path / "empty.pdf", [])

        assert "Cannot read an empty file" in errors[0].splitlines()[0]
        assert "Traceback" in errors[0]

    def test_correction_in_content_blocks_is_read(self, qapp, tmp_path,
                                                  monkeypatch) -> None:
        # Reasoning models answer with a list of blocks, not with one text
        blocks = [{"type": "text", "text": "still wrong"}]
        errors, left = self.run(monkeypatch, _encrypted_pdf(tmp_path / "a.pdf"),
                                [blocks] * 3)

        assert left == []
        assert "No JSON found in response" in errors[0]


def test_cancelled_answer_ends_the_spinner(handover_dialog, monkeypatch) -> None:
    from aas_editor.tools.handover_doc_llm import handover_documentation_tool as tool

    pages = []
    monkeypatch.setattr(handover_dialog.html_renderer, "setHtml", pages.append)
    monkeypatch.setattr(tool.PdfProcessingThread, "start", lambda self: None)
    monkeypatch.setattr(tool.AnswerDialog, "exec", lambda self: 0)
    handover_dialog.openPdfCheckbox.setChecked(False)
    handover_dialog.processPdf("a.pdf")
    assert "Processing PDF" in pages[-1]

    handover_dialog.show_answer_dialog("{}")

    assert "Drop another PDF file here" in pages[-1]


def test_documents_can_be_finished_again(qapp) -> None:
    # The first try may not end in a file: cancelled, or the id is taken
    from aas_editor.tools.handover_doc_llm.documentation_generator import (
        documents2handover_documentation,
        json2document,
    )

    documents = [json2document(json.dumps({"document": {
        "documentId": {"documentDomainId": "example", "documentIdentifier": "1"},
        "documentClassification": {"classId": "03-02"},
        "documentVersion": {"title": {"en": "Manual"}, "language": ["en"]},
    }}), "a.pdf")]
    first, second = (json.dumps(documents2handover_documentation(documents, "urn:x"),
                                cls=AASToJsonEncoder) for _ in range(2))
    assert first == second


class TestToolInApp:
    @pytest.fixture
    def finish(self, qapp, monkeypatch):
        """Run the tool; its Finish emits, then the user closes it if still open."""
        from basyx.aas.model import Submodel
        from PyQt6 import sip
        from PyQt6.QtCore import QEvent
        from PyQt6.QtWidgets import QWidget
        from aas_editor.editorApp import EditorApp
        from aas_editor.tools.handover_doc_llm import handover_documentation_tool as tool

        class Dialog(tool.HandoverDocumentationToolDialog):
            accepted_ = False

            def exec(self):
                dialogs.append(self)
                self.handoverExtracted.emit(Submodel("urn:handover"))

            def accept(self):
                self.accepted_ = True

        def run() -> bool:
            EditorApp.openHandoverDocumentationTool(window)
            accepted = dialogs[-1].accepted_
            qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            assert sip.isdeleted(dialogs[-1])  # with its web view
            return accepted

        dialogs = []
        window = QWidget()
        monkeypatch.setattr(tool, "HandoverDocumentationToolDialog", Dialog)
        yield run, window
        sip.delete(window)

    @pytest.mark.parametrize("added", [True, False])
    def test_tool_stays_open_unless_added(self, finish, added) -> None:
        run, window = finish
        window.mainTreeView = SimpleNamespace(
            add_handover_to_file=lambda submodel, files: added)
        assert run() is added


def test_finish_without_documents_says_so(handover_dialog, monkeypatch) -> None:
    from PyQt6.QtWidgets import QMessageBox

    shown = []
    monkeypatch.setattr(QMessageBox, "exec", lambda box: shown.append(box.text()))
    handover_dialog.finish_handover_documentation()
    assert shown == ["No documents extracted!"]


class TestCloseWhileProcessing:
    """The LLM call cannot be stopped: closing must not wait for it, and its
    late answer must not open a dialog."""

    @pytest.fixture
    def answers(self, handover_dialog, monkeypatch):
        import time

        from aas_editor.tools.handover_doc_llm import handover_documentation_tool as tool

        def slowRun(thread) -> None:
            time.sleep(1)
            thread.show_answer_dialog.emit("{}")

        answers = []
        monkeypatch.setattr(tool.PdfProcessingThread, "run", slowRun)
        monkeypatch.setattr(tool.HandoverDocumentationToolDialog,
                            "show_answer_dialog",
                            lambda self, answer: answers.append(answer))
        handover_dialog.show()
        handover_dialog.processPdf("a.pdf")
        return answers

    @pytest.mark.parametrize("close", ["close", "reject", "accept"])
    def test_close_does_not_wait(self, qapp, handover_dialog, answers, close) -> None:
        import time

        start = time.monotonic()
        getattr(handover_dialog, close)()
        assert time.monotonic() - start < 0.5
        handover_dialog.processingThread.wait()
        qapp.processEvents()
        assert answers == []
