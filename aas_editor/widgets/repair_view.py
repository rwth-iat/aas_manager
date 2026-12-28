#  Copyright (C) 2026  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
"""Repair an AAS file that cannot be opened: edit its text (for an AASX, its AAS
part), checked against the schema while typing, then save and open it."""
import itertools
import os
import re
import shutil
import zipfile
from pathlib import Path
from typing import List, Optional

from PyQt6.Qsci import QsciLexerXML
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QPushButton, \
    QVBoxLayout, QWidget

from aas_editor.utils.file_check import UNREADABLE, aasSpecParts, checkXmlText, \
    partToRepair
from aas_editor.utils.json_check import Problem, checkEnvironment
from aas_editor.utils.util import plainTip
from aas_editor.widgets.json_view import JsonView


def backupPath(file: Path) -> Path:
    """<name>.bak, else .bak2, .bak3, …: an existing backup is never overwritten."""
    backup = file.with_name(f"{file.name}.bak")
    number = 2
    while backup.exists():
        backup = file.with_name(f"{file.name}.bak{number}")
        number += 1
    return backup


def xmlProblems(text: str) -> List[Problem]:
    """XML schema problems, each spanning its line (XML errors have no column)."""
    lines = text.split("\n")
    starts = [0, *itertools.accumulate(len(line) + 1 for line in lines)]
    problems = []
    for found in checkXmlText(text):
        line = min(found.line or 1, len(lines))
        start = starts[line - 1]
        content = lines[line - 1].rstrip("\r")
        start += len(content) - len(content.lstrip())
        end = max(start + 1, start + len(content.strip()))
        message = f"{found.location}: {found.message}" if found.location \
            else found.message
        problems.append(Problem((), message, start, end, line))
    return problems


class RepairView(QWidget):
    """Header 'Repairing <name> — Save and open, Close' over the text editor."""
    saved = pyqtSignal(str)  # the repaired file: to be opened
    closed = pyqtSignal()

    def __init__(self, parent: QWidget = None) -> None:
        super().__init__(parent)
        self.file: Optional[Path] = None
        self.part: Optional[str] = None  # the AAS part of an AASX
        self._backup: Optional[Path] = None  # made before the first save
        self.view: Optional[JsonView] = None
        self.titleLabel = QLabel(self, textFormat=Qt.TextFormat.PlainText)
        # A long file name must not push the buttons together
        self.titleLabel.setMinimumWidth(1)
        # Why the saved file could still not be opened, from the reader
        self.errorLabel = QLabel(self, wordWrap=True,
                                 textFormat=Qt.TextFormat.PlainText)
        self.errorLabel.setProperty("textRole", "error")  # colour: see the themes
        self.errorLabel.hide()
        self.saveBtn = QPushButton("Save and open", self, clicked=self.saveAndOpen,
                                   toolTip="Keep a backup of the original, save "
                                           "and open the file")
        self.closeBtn = QPushButton("Close", self, clicked=self.closeRepair)
        header = QHBoxLayout()
        header.addWidget(self.titleLabel, 1)
        header.addWidget(self.saveBtn)
        header.addWidget(self.closeBtn)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 2, 0, 0)
        self._layout.addLayout(header)
        self._layout.addWidget(self.errorLabel)

    def openFile(self, file: Path, readerError: Optional[str] = None) -> None:
        """readerError: why the file, saved here, could still not be opened.

        :raise ValueError with a message for the user if it cannot be edited
        """
        file = Path(file)
        # Again after a failed open: the backup of the original stays the one.
        # A new repair backs up what the file is now.
        keepBackup = readerError is not None and self.file is not None \
            and file.absolute() == self.file.absolute()
        part = None
        try:
            if file.suffix.lower() == ".aasx":
                with zipfile.ZipFile(file) as package:
                    parts = aasSpecParts(package)
                    if not parts:
                        raise ValueError("No AAS part found in the package")
                    part = partToRepair(package, parts)
                    data = package.read(part)
            else:
                data = file.read_bytes()
            text = data.decode("utf-8-sig")
        except UNREADABLE as e:
            raise ValueError(f"The file could not be read: {e}") from e
        except UnicodeDecodeError as e:
            raise ValueError(f"The file is not UTF-8 text: {e}") from e
        xml = (part or file.name).lower().endswith(".xml")
        if self.view is not None:
            self.view.deleteLater()
        if xml:
            self.view = JsonView(self, checker=xmlProblems, lexer=QsciLexerXML())
        else:
            self.view = JsonView(self, checker=checkEnvironment,
                                 rootType="Environment")
        self.view.applyBtn.hide()
        self.view.revertBtn.hide()
        self._layout.addWidget(self.view)
        self.file, self.part = file, part
        if not keepBackup:
            self._backup = None
        self.errorLabel.setVisible(readerError is not None)
        self.errorLabel.setText(f"AAS Manager still cannot open the file: {readerError}"
                                if readerError else "")
        inPart = f" ({part})" if part else ""
        self.titleLabel.setText(f"Repairing {file.name}{inPart}")
        self.view.showText(text)
        self.view.runCheck()

    def isDirty(self) -> bool:
        return self.view is not None and self.view.isDirty()

    def saveAndOpen(self) -> bool:
        """Back up the original once, write the text, close and emit saved."""
        text = self.view.editor.text()
        # Written as UTF-8, whatever an XML declaration said
        data = re.sub(r"^(<\?xml[^>]*\sencoding\s*=\s*[\"'])(?!utf-8[\"'])[^\"']+",
                      r"\1UTF-8", text, flags=re.I).encode()
        try:
            if self._backup is None:
                backup = backupPath(self.file)
                shutil.copy2(self.file, backup)
                self._backup = backup
            if self.part is None:
                self.file.write_bytes(data)  # bytes: keep its line ends
            else:
                _replacePart(self.file, self.part, data)
        except UNREADABLE as e:
            QMessageBox.warning(self, "Not saved",
                                plainTip(f"The file could not be saved: {e}"))
            return False
        file = self.file
        self._close()
        self.saved.emit(str(file))
        return True

    def closeRepair(self) -> bool:
        """Close; with unsaved edits ask first. False if it stays open."""
        if self.isDirty():
            box = QMessageBox(QMessageBox.Icon.Question, "Unsaved repair",
                              plainTip(f"Save the changes to {self.file.name} and "
                                       f"open it?"),
                              QMessageBox.StandardButton.Save
                              | QMessageBox.StandardButton.Discard
                              | QMessageBox.StandardButton.Cancel, self)
            box.button(QMessageBox.StandardButton.Save).setText("Save and open")
            answer = QMessageBox.StandardButton(box.exec())
            if answer == QMessageBox.StandardButton.Save:
                return self.saveAndOpen()
            if answer != QMessageBox.StandardButton.Discard:
                return False
        self._close()
        return True

    def _close(self) -> None:
        self.view.showText("")  # nothing left to ask about
        self.closed.emit()


def _replacePart(file: Path, part: str, data: bytes) -> None:
    """Rewrite the package with the part replaced, other entries as they are."""
    file = file.resolve()  # through a link: replace the file, keep the link
    if not os.access(file, os.W_OK):
        raise PermissionError(f"File is read-only: {file}")
    with zipfile.ZipFile(file) as package:
        entries = [(info, data if info.filename == part else package.read(info))
                   for info in package.infolist()]
    written = file.with_name(f"{file.name}.tmp")
    try:
        with zipfile.ZipFile(written, "w") as package:
            for info, content in entries:
                package.writestr(info, content)
        shutil.copymode(file, written)
        written.replace(file)
    except Exception:
        written.unlink(missing_ok=True)
        raise
