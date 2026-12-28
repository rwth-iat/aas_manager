#  Copyright (C) 2026  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
"""Button to load the web content that was blocked in a shown embedded file."""
from typing import Optional, Tuple

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWebEngineCore import QWebEngineUrlRequestInfo, \
    QWebEngineUrlRequestInterceptor
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QPushButton, QWidget

from aas_editor.utils.util import showInWebView


class LoadWebBtn(QPushButton):
    """Shows embedded files in view offline: a file of an untrusted package must not
    go online unasked. Visible only while something of the file is blocked."""
    blocked = pyqtSignal()

    def __init__(self, view: QWebEngineView, parent: Optional[QWidget] = None) -> None:
        super().__init__("Load web content", parent, toolTip=(
            "This file wants to load content from the web, which was blocked.\n"
            "Loading it shows the server your IP address."))
        self._view = view
        self._file: Tuple[bytes, str, str] = (b"", "", "")
        self._offline = _Offline(self)
        self.blocked.connect(self.show)
        self.clicked.connect(self._load)
        self.hide()

    def showFile(self, data: bytes, contentType: str, name: str) -> None:
        self.hide()
        self._file = (data, contentType, name)
        self._view.page().setUrlRequestInterceptor(self._offline)
        showInWebView(self._view, *self._file)

    def allowWeb(self) -> None:
        """For what the view shows next, until the next showFile."""
        self.hide()
        self._view.page().setUrlRequestInterceptor(None)

    def _load(self) -> None:
        self.allowWeb()
        showInWebView(self._view, *self._file)


class _Offline(QWebEngineUrlRequestInterceptor):
    """Blocks what a shown file asks from the web with its scripts and images."""

    def __init__(self, button: LoadWebBtn) -> None:
        super().__init__(button)
        self._button = button

    def interceptRequest(self, info: QWebEngineUrlRequestInfo) -> None:
        if info.requestUrl().scheme() in ("http", "https", "ws", "wss"):
            info.block(True)
            self._button.blocked.emit()
