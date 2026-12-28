#  Copyright (C) 2026  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
"""Read-only rich text card for views, with images from the package's files."""
import html
import io
from typing import Dict, Optional

from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QTextBrowser, QWidget

from aas_editor.package import Package


class Card(QTextBrowser):
    """HTML card; <img src='name'> shows images[name]."""

    def __init__(self, parent: Optional[QWidget]) -> None:
        super().__init__(parent, openExternalLinks=True)
        self.images: Dict[str, QImage] = {}
        self._html = ""

    def setHtml(self, html: str) -> None:
        self._html = html
        super().setHtml(html)

    def recolourLinks(self) -> None:
        """Links keep the colour of the theme they were set in."""
        position = self.verticalScrollBar().value()
        self.setHtml(self._html)
        self.verticalScrollBar().setValue(position)

    def loadResource(self, type: int, url: QUrl) -> object:
        image = self.images.get(url.toString())
        return image if image is not None else super().loadResource(type, url)


def packageImage(pack: Optional[Package], path: Optional[str]) -> QImage:
    """Image from the package's supplementary files; null if not there."""
    if pack is None or not path or path not in pack.fileStore:
        return QImage()
    data = io.BytesIO()
    pack.fileStore.write_file(path, data)
    return QImage.fromData(data.getvalue())


def esc(text: str) -> str:
    return html.escape(text, quote=True)


def valueHtml(value: str) -> str:
    """Text, or a link for web addresses."""
    if value.startswith(("http://", "https://")):
        return f"<a href='{esc(value)}'>{esc(value)}</a>"
    return esc(value)
