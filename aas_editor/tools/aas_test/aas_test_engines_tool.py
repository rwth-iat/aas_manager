#  Copyright (C) 2025  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
from pathlib import Path

import aas_test_engines.file as test_engines_file_check
from PyQt6.QtWidgets import QDialog, QPushButton, QVBoxLayout, QFileDialog
from aas_editor.settings import FILTER_AAS_FILES, AAS_METAMODEL_VERSION
from aas_editor.widgets.messsageBoxes import ErrorMessageBox
from aas_editor.widgets.dropfilebox import DropFileQWebEngineView


class AasTestEnginesToolDialog(QDialog):
    def __init__(self, parent=None):  # <1>
        super().__init__(parent)
        self._initLayout()
        self.setWindowTitle(f"AAS-Test-Engines Tool (metamodel {test_engines_file_check.latest_version()})")
        self.setMinimumSize(500, 300)

        description = 'Official test tooling for the Asset Administration Shell: https://github.com/admin-shell-io/aas-test-engines'
        # aas-test-engines may lag behind the metamodel version AAS Manager writes
        description += (f'<br>Checks against AAS metamodel {test_engines_file_check.latest_version()}: '
                        f'files in metamodel {AAS_METAMODEL_VERSION} may show findings for newer features.')
        self.html_renderer = DropFileQWebEngineView(self, emptyViewMsg="Drop AAS file to test here", description=description)
        self.html_renderer.setMinimumSize(300, 300)
        self.html_renderer.fileDropped.connect(self.checkFile)

        self.chooseButton = QPushButton(f"Choose file", self,
                                        toolTip="Choose file",
                                        clicked=self.chooseAndCheckFile)
        self.layout().addWidget(self.html_renderer)
        self.layout().addWidget(self.chooseButton)

    def _initLayout(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.setLayout(layout)

    def chooseAndCheckFile(self):
        file, _ = QFileDialog.getOpenFileName(self, "Open AAS file", filter=FILTER_AAS_FILES)
        if file:
            self.checkFile(file)
        else:
            return

    def checkFile(self, file):
        checks = {".xml": test_engines_file_check.check_xml_file,
                  ".json": test_engines_file_check.check_json_file,
                  ".aasx": test_engines_file_check.check_aasx_file}
        suffix = Path(file).suffix.lower()
        try:
            if suffix not in checks:
                raise TypeError(f"File of unknown type: {file}")
            with Path(file).open("rb" if suffix == ".aasx" else "r") as f:  # AASX is a zip
                result = checks[suffix](f)
            self.html_renderer.setHtml(result.to_html())
        except Exception as e:
            ErrorMessageBox.withTraceback(self, str(e)).exec()
