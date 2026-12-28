# QtWebEngineWidgets must be imported before the QApplication exists (qapp)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
import hashlib
from pathlib import Path

import pytest

from aas_editor_test.test_nameplate_view import mlp, prop, semanticId

EXAMPLE = Path(__file__).parent.parent / "aas_editor" / "submodel_templates" / \
    "Handover Documentation" / "2" / "0" / \
    "IDTA 02004-2-0_Example_HandoverDocumentation.aasx"
V2 = "0173-1#01-AHF578#003"
V1 = "http://admin-shell.io/vdi/2770/1/0/Documentation"


@pytest.fixture
def example(qapp):
    from aas_editor.package import Package

    # Its Languages lists lack a value type: the app reads such files failsafe too
    pack = Package(EXAMPLE, failsafe=True)
    [submodel] = pack.submodels
    return pack, submodel


def openView(pack, submodel):
    from aas_editor.views.documentation import DocumentationView
    from aas_editor_test.test_performance import newPackTreeView

    tree = newPackTreeView()
    tree.add_pack_to_tree(pack)
    view = DocumentationView(None)
    view.keep = tree
    view.showItem(tree.indexOfObjects((pack, submodel)))
    return view


def rows(view, column: int = 0):
    table = view.documents
    return [table.topLevelItem(i).text(column)
            for i in range(table.topLevelItemCount())]


def select(view, row: int) -> None:
    view.documents.setCurrentItem(view.documents.topLevelItem(row))


def test_matches_documentation_versions(qapp) -> None:
    from basyx.aas import model

    from aas_editor.views.documentation import DocumentationView

    def submodel(semId: str):
        return model.Submodel("urn:x", semantic_id=semanticId(semId))

    assert DocumentationView.match(submodel(V2)) == 100
    assert DocumentationView.match(submodel(V1)) == 100
    assert DocumentationView.match(submodel("0173-1#01-AHF578#001")) == 100
    assert DocumentationView.match(submodel("0173-1#01-AHF578#009")) == 50
    assert DocumentationView.match(
        submodel("https://admin-shell.io/idta/nameplate/3/0/Nameplate")) == 0


def test_lists_one_row_per_document_version(example) -> None:
    view = openView(*example)
    assert rows(view) == ["Datasheet 123-ABC-456 (en)", "Datasheet 123-ABC-456 (de)",
                          "Datasheet 123-ABC-456 (en, de, fr)",
                          "CAD model (STEP)", "CAD model (STEP)"]
    assert rows(view, 1)[0] == "02-01 Technical specification"
    assert rows(view, 2)[0] == "1.0"
    assert rows(view, 3)[0] == "released"


def test_pdf_in_package_is_previewed(example) -> None:
    view = openView(*example)
    select(view, 0)
    assert view.preview == ("content", "/aasx/files/datasheet_en.pdf")
    assert view.openBtn.isEnabled()


def test_file_without_preview_can_be_opened(example, monkeypatch) -> None:
    from PyQt6.QtGui import QDesktopServices

    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url))
    pack, _ = example
    view = openView(*example)
    select(view, 3)  # STEP file in the package
    assert view.preview[0] == "message"
    view.openBtn.click()
    [url] = opened
    file = Path(url.toLocalFile())
    assert file.suffix == ".step"
    expected = pack.fileStore.get_sha256("/aasx/files/3dmodel.step")
    assert hashlib.sha256(file.read_bytes()).digest() == expected


def test_program_in_package_is_not_opened(qapp) -> None:
    import io

    from basyx.aas import model

    from aas_editor.package import Package

    pack = Package()
    name = pack.fileStore.add_file(
        "/aasx/files/manual.bat", io.BytesIO(b"calc"), "application/octet-stream")
    version = model.SubmodelElementCollection("DocumentVersion01", value=[
        mlp("Title", "Manual"),
        model.File("DigitalFile", "application/octet-stream", value=name)])
    document = model.SubmodelElementCollection("Document01", value=[version])
    submodel = model.Submodel("urn:doc1", id_short="Documentation",
                              semantic_id=semanticId(V1), submodel_element=[document])
    pack.add(submodel)
    view = openView(pack, submodel)
    select(view, 0)
    assert not view.openBtn.isEnabled()
    assert "could be a program" in view.message.text()


def test_web_file_is_a_link_not_loaded(example) -> None:
    view = openView(*example)
    select(view, 4)
    assert view.preview == ("link", "https://files.aasexample.com/path/cadmodel.step")
    assert "href" in view.message.text()


def test_message_shows_name_with_special_characters(qapp) -> None:
    from PyQt6.QtWidgets import QLabel

    from aas_editor.views.documentation import DocumentationView

    view = DocumentationView(None)
    view._showMessage("File not in this package: /R&D's.pdf", "")
    plain = QLabel("File not in this package: /R&D's.pdf")
    view.message.setWordWrap(False)
    assert view.message.sizeHint().width() <= plain.sizeHint().width() + 4


def test_v1_documents(qapp) -> None:
    from basyx.aas import model

    from aas_editor.package import Package

    version = model.SubmodelElementCollection("DocumentVersion01", value=[
        prop("Language", "de"), mlp("Title", "Betriebsanleitung"),
        prop("DocumentVersionId", "A"),
        model.File("DigitalFile", "application/pdf", value="/aasx/manual.pdf")])
    document = model.SubmodelElementCollection("Document01", value=[version])
    submodel = model.Submodel("urn:doc1", id_short="Documentation",
                              semantic_id=semanticId(V1), submodel_element=[document])
    pack = Package()
    pack.add(submodel)
    view = openView(pack, submodel)
    assert rows(view) == ["Betriebsanleitung"]
    assert rows(view, 2) == ["A"]
    assert rows(view, 4) == ["de"]
    select(view, 0)
    assert view.preview[0] == "message"  # the PDF is not in this package


def test_markup_in_a_description_is_shown_as_text(qapp) -> None:
    from basyx.aas import model
    from PyQt6.QtGui import QTextDocument

    from aas_editor.package import Package

    description = "<img src=x>Safe</b> below 5 bar"
    version = model.SubmodelElementCollection("DocumentVersion01", value=[
        mlp("Title", "Manual"), mlp("Description", description)])
    document = model.SubmodelElementCollection("Document01", value=[version])
    submodel = model.Submodel("urn:doc1", id_short="Documentation",
                              semantic_id=semanticId(V1), submodel_element=[document])
    pack = Package()
    pack.add(submodel)
    view = openView(pack, submodel)
    shown = QTextDocument()
    shown.setHtml(view.documents.topLevelItem(0).toolTip(0))
    assert shown.toPlainText().replace("\xa0", " ") == description


def test_v2_languages_list(qapp) -> None:
    from basyx.aas import model

    from aas_editor.package import Package

    languages = model.SubmodelElementList(
        "Language",
        model.Property,
        value_type_list_element=model.datatypes.String,
        value=[
            model.Property(None, model.datatypes.String, value=v) for v in ("en", "de")
        ],
    )
    version = model.SubmodelElementCollection(
        None, value=[mlp("Title", "Manual"), languages]
    )
    versions = model.SubmodelElementList(
        "DocumentVersions", model.SubmodelElementCollection, value=[version]
    )
    document = model.SubmodelElementCollection(None, value=[versions])
    documents = model.SubmodelElementList("Documents", model.SubmodelElementCollection,
                                          value=[document])
    submodel = model.Submodel("urn:doc2", id_short="HandoverDocumentation",
                              semantic_id=semanticId(V2), submodel_element=[documents])
    pack = Package()
    pack.add(submodel)
    view = openView(pack, submodel)
    assert rows(view, 4) == ["en, de"]


def test_temp_files_are_private_and_flat(qapp) -> None:
    import os
    import stat

    from aas_editor.utils.util import writeTempFile

    file = writeTempFile("/aasx/../../evil/manual.pdf", b"%PDF")
    assert file.name == "manual.pdf" and file.read_bytes() == b"%PDF"
    assert stat.S_IMODE(os.stat(file.parent).st_mode) == 0o700


def test_blocked_web_content_of_a_document_can_be_loaded(example) -> None:
    view = openView(*example)
    assert view.loadWebBtn.isHidden()
    view.loadWebBtn.blocked.emit()
    assert not view.loadWebBtn.isHidden()
    select(view, 1)
    assert view.loadWebBtn.isHidden()


def test_big_media_is_shown_from_file(qapp, monkeypatch) -> None:
    from PyQt6.QtWebEngineWidgets import QWebEngineView

    from aas_editor.utils.util import showInWebView

    loaded = []
    view = QWebEngineView()
    monkeypatch.setattr(view, "load", loaded.append)
    monkeypatch.setattr(view, "setContent", lambda *a: loaded.append("content"))
    showInWebView(view, b"x" * 10, "application/pdf", "a.pdf")
    showInWebView(view, b"x" * 3_000_000, "application/pdf", "big.pdf")
    # Below 2 MB, but not as Qt hands it to Chromium
    showInWebView(view, b"\xff" * 900_000, "application/pdf", "binary.pdf")
    assert loaded[0] == "content"
    assert loaded[1].toLocalFile().endswith("big.pdf")
    assert loaded[2].toLocalFile().endswith("binary.pdf")


@pytest.mark.parametrize("name, contentType, allowed", [
    ("a.mp3", "audio/mpeg", True),
    ("Video", "video/webm", True),
    ("a.html", "audio/mpeg", False),  # Chromium goes by the extension
])
def test_big_sound_and_video_can_be_played(qapp, monkeypatch, name, contentType,
                                           allowed) -> None:
    from PyQt6.QtWebEngineCore import QWebEngineSettings
    from PyQt6.QtWebEngineWidgets import QWebEngineView

    from aas_editor.utils.util import showInWebView

    view = QWebEngineView()
    monkeypatch.setattr(view, "load", lambda url: None)
    showInWebView(view, b"x" * 3_000_000, contentType, name)
    assert view.settings().testAttribute(
        QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls) is allowed
    # Never both: a page could send local files away
    assert view.settings().testAttribute(
        QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls) is not allowed


def test_big_media_cannot_read_other_local_files(qapp, monkeypatch) -> None:
    """An HTML of an untrusted package, shown from a file, must not read the
    user's files (Qt allows it for local pages by default)."""
    from PyQt6.QtWebEngineCore import QWebEngineSettings
    from PyQt6.QtWebEngineWidgets import QWebEngineView

    from aas_editor.utils.util import showInWebView

    view = QWebEngineView()
    monkeypatch.setattr(view, "load", lambda url: None)
    showInWebView(view, b"x" * 3_000_000, "text/html", "big.html")
    assert not view.settings().testAttribute(
        QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls)

def test_temp_file_gets_extension_of_its_type(qapp) -> None:
    from aas_editor.utils.util import writeTempFile

    assert writeTempFile("Manual", b"%PDF", "application/pdf").name == "Manual.pdf"
    assert writeTempFile("Photo", b"x", "image/jpg").name == "Photo.jpg"
    assert writeTempFile("a.png", b"x", "application/pdf").name == "a.png"


def test_same_named_temp_files_do_not_overwrite(qapp) -> None:
    from aas_editor.utils.util import writeTempFile

    first = writeTempFile("/aasx/files/manual.pdf", b"package A")
    second = writeTempFile("/aasx/files/manual.pdf", b"package B")
    assert first != second
    assert first.read_bytes() == b"package A" and second.read_bytes() == b"package B"
