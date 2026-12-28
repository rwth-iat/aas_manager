#  Copyright (C) 2021  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
from typing import NamedTuple

from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication

LIGHT_BLUE_ALTERNATE = QColor(132, 185, 255, 30)
ICON_BLUE = QColor(83, 148, 236)  # visible on the light and the dark themes
# Light enough for the light text of the dark themes, still marks on white
HIGHLIGHT_YELLOW = QColor(230, 160, 0, 64)


class TextColors(NamedTuple):
    link: QColor
    changed: QColor
    new: QColor


ON_LIGHT = TextColors(link=QColor(20, 95, 190), changed=QColor(20, 95, 190),
                      new=QColor(0, 115, 0))
ON_DARK = TextColors(link=QColor(145, 195, 255), changed=QColor(145, 195, 255),
                     new=QColor(110, 205, 120))
_current = ON_DARK


def textColors() -> TextColors:
    """Colours of texts in the views, readable on the current theme."""
    return _current


def useTheme(theme: str) -> None:
    global _current
    _current = ON_LIGHT if theme == "light" else ON_DARK
    # Links in rich texts (labels, cards) take the application's link colour
    palette = QApplication.palette()
    palette.setColor(QPalette.ColorRole.Link, _current.link)
    QApplication.setPalette(palette)
