#  Copyright (C) 2026  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
"""Handover Documentation (IDTA 02004 v2, VDI 2770 v1): documents with preview."""
import html
import io
from pathlib import PurePosixPath
from typing import List, Optional, Tuple

from basyx.aas import model
from PyQt6.QtCore import QModelIndex, Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSplitter, \
    QStackedWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from aas_editor.settings.app_settings import OBJECT_ROLE, PACKAGE_ROLE
from aas_editor.views import ItemView, registerView
from aas_editor.utils.util import plainTip, writeTempFile
from aas_editor.views.elements import child, elements, text
from aas_editor.widgets.load_web_btn import LoadWebBtn

SEMANTIC_IDS = {
    "0173-1#01-AHF578#003",  # IDTA 02004 v2
    "0173-1#01-AHF578#001",  # VDI 2770 v1.2
    "http://admin-shell.io/vdi/2770/1/0/Documentation",
    "https://admin-shell.io/vdi/2770/1/0/Documentation",
}
OTHER_VERSION = "0173-1#01-AHF578#"
COLUMNS = ["Title", "Class", "Version", "Status", "Languages"]
PREVIEWABLE = ("application/pdf", "image/")
# The system runs programs (.bat, .exe, .js...) it is asked to open: documents only
OPENABLE = {
    ".pdf", ".txt", ".csv", ".rtf", ".xml", ".json",
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".svg", ".webp",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods", ".odp",
    ".step", ".stp", ".iges", ".igs", ".stl", ".dxf", ".dwg",
    ".mp3", ".mp4",
}


@registerView
class DocumentationView(ItemView):
    name = "Documentation"

    @staticmethod
    def match(obj: object) -> int:
        if not isinstance(obj, model.Submodel) or not obj.semantic_id:
            return 0
        values = [key.value for key in obj.semantic_id.key]
        if SEMANTIC_IDS.intersection(values):
            return 100
        return 50 if any(v.startswith(OTHER_VERSION) for v in values) else 0

    def createWidget(self, parent: Optional[QWidget]) -> QWidget:
        self.pack = None
        self.preview: Tuple[str, str] = ("message", "")  # what the preview shows
        self._openable: Optional[str] = None  # package file of the selected row

        self.documents = QTreeWidget(rootIsDecorated=False, uniformRowHeights=True)
        self.documents.setHeaderLabels(COLUMNS)
        self.documents.currentItemChanged.connect(
            lambda item, _: self._showVersion(item))
        self.web = QWebEngineView()
        self.loadWebBtn = LoadWebBtn(self.web)
        self.webPage = QWidget()
        webLayout = QVBoxLayout(self.webPage)
        webLayout.setContentsMargins(0, 0, 0, 0)
        webLayout.addWidget(self.loadWebBtn)
        webLayout.addWidget(self.web)
        # Escaped HTML, also without a tag: automatic would show "&amp;"
        self.message = QLabel(alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True,
                              openExternalLinks=True,
                              textFormat=Qt.TextFormat.RichText)
        self.previewStack = QStackedWidget()
        self.previewStack.addWidget(self.webPage)
        self.previewStack.addWidget(self.message)
        self.openBtn = QPushButton("Open", clicked=self._openFile, enabled=False,
                                   toolTip="Open the file with the system's app")

        bottom = QWidget()
        bottomLayout = QVBoxLayout(bottom)
        bottomLayout.setContentsMargins(0, 0, 0, 0)
        bottomLayout.addWidget(self.previewStack)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self.openBtn)
        bottomLayout.addLayout(buttons)

        splitter = QSplitter(Qt.Orientation.Vertical, parent)
        splitter.addWidget(self.documents)
        splitter.addWidget(bottom)
        splitter.setSizes([200, 400])
        return splitter

    def showItem(self, index: QModelIndex) -> None:
        self.pack = index.data(PACKAGE_ROLE)
        self.documents.clear()
        for document in _documents(index.data(OBJECT_ROLE)):
            for version in _versions(document):
                row = QTreeWidgetItem(_rowTexts(document, version))
                row.setData(0, Qt.ItemDataRole.UserRole, version)
                row.setToolTip(0, plainTip(text(child(version, "Description"))
                                           or text(child(version, "Summary"))))
                self.documents.addTopLevelItem(row)
        for column in range(len(COLUMNS)):
            self.documents.resizeColumnToContents(column)
        self._showMessage("Choose a document", "")
        if self.documents.topLevelItemCount():
            self.documents.setCurrentItem(self.documents.topLevelItem(0))

    def _showVersion(self, row: Optional[QTreeWidgetItem]) -> None:
        self._openable = None
        self.openBtn.setEnabled(False)
        if row is None:
            return
        version = row.data(0, Qt.ItemDataRole.UserRole)
        files = _digitalFiles(version)
        inPackage = [f for f in files if self._inPackage(f.value)]
        openable = bool(inPackage) and _isDocument(inPackage[0].value)
        if openable:
            self._openable = inPackage[0].value
            self.openBtn.setEnabled(True)
        shown = next((f for f in inPackage if _previewable(f.content_type)), None) \
            or next((f for f in [child(version, "PreviewFile")]
                     if isinstance(f, model.File) and self._inPackage(f.value)
                     and _previewable(f.content_type)), None)
        if shown is not None:
            self.loadWebBtn.showFile(
                self._read(shown.value), shown.content_type, shown.value)
            self.previewStack.setCurrentWidget(self.webPage)
            self.preview = ("content", shown.value)
        elif openable:
            self._showMessage(f"No preview for {inPackage[0].content_type}: "
                              f"open it with Open", inPackage[0].value)
        elif inPackage:
            self._showMessage(f"Not opened from here, it could be a program: "
                              f"{inPackage[0].value}", inPackage[0].value)
        elif any(_isUrl(f.value) for f in files):
            url = next(f.value for f in files if _isUrl(f.value))
            # Not loaded on its own: opening a document must not go online unasked
            self.message.setText(f"File on the web: <a href='{html.escape(url)}'>"
                                 f"{html.escape(url)}</a>")
            self.previewStack.setCurrentWidget(self.message)
            self.preview = ("link", url)
        else:
            missing = files[0].value if files else ""
            self._showMessage(f"File not in this package: {missing}" if missing
                              else "No file for this document", missing)

    def _showMessage(self, message: str, source: str) -> None:
        self.message.setText(html.escape(message))
        self.previewStack.setCurrentWidget(self.message)
        self.preview = ("message", source)

    def _inPackage(self, name: Optional[str]) -> bool:
        return bool(name) and self.pack is not None and name in self.pack.fileStore

    def _read(self, name: str) -> bytes:
        data = io.BytesIO()
        self.pack.fileStore.write_file(name, data)
        return data.getvalue()

    def _openFile(self) -> None:
        file = writeTempFile(self._openable, self._read(self._openable))
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(file)))


def _documents(submodel: model.Submodel) -> List:
    documents = child(submodel, "Documents")  # v2: a list of documents
    if documents is not None:
        return list(elements(documents))
    return _startingWith(submodel, "Document")  # v1: Document01, Document02...


def _versions(document: model.SubmodelElement) -> List:
    versions = child(document, "DocumentVersions")
    if versions is not None:
        return list(elements(versions))
    return _startingWith(document, "DocumentVersion")


def _rowTexts(document: model.SubmodelElement,
              version: model.SubmodelElement) -> List[str]:
    classes = child(document, "DocumentClassifications")
    classification = next(iter(elements(classes)), None) if classes is not None \
        else next(iter(_startingWith(document, "DocumentClassification")), None)
    className = " ".join(t for t in (text(child(classification, "ClassId")),
                                     text(child(classification, "ClassName"))) if t)
    languages = child(version, "Languages")
    found = list(elements(languages)) if languages is not None \
        else _startingWith(version, "Language")
    # v2: one list "Language" of properties; v1: properties Language01...
    languageTexts = [
        text(e)
        for item in found
        for e in (
            elements(item) if isinstance(item, model.SubmodelElementList) else [item]
        )
    ]
    versionText = text(child(version, "Version")) \
        or text(child(version, "DocumentVersionId"))
    languagesText = ", ".join(t for t in languageTexts if t)
    return [text(child(version, "Title")), className, versionText,
            text(child(version, "StatusValue")), languagesText]


def _digitalFiles(version: model.SubmodelElement) -> List[model.File]:
    files = child(version, "DigitalFiles")
    found = list(elements(files)) if files is not None \
        else _startingWith(version, "DigitalFile")
    return [f for f in found if isinstance(f, model.File) and f.value]


def _startingWith(container: object, prefix: str) -> List:
    prefix = prefix.lower()
    return [e for e in elements(container)
            if (getattr(e, "id_short", None) or "").lower().startswith(prefix)
            and (getattr(e, "id_short", "") or "").lower() != f"{prefix}s"]


def _isDocument(name: str) -> bool:
    return PurePosixPath(name).suffix.lower() in OPENABLE


def _isUrl(value: str) -> bool:
    return value.startswith(("http://", "https://"))


def _previewable(contentType: Optional[str]) -> bool:
    return bool(contentType) and contentType.startswith(PREVIEWABLE)
