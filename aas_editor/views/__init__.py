#  Copyright (C) 2026  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
"""Specific views: custom views for some objects, shown in the item pane's
Specific tab. Built-in views and plugins register the same way:

    class NameplateView(ItemView):
        name = "Nameplate"

        @staticmethod
        def match(obj: object) -> int:
            return 100 if isNameplate(obj) else 0

        def createWidget(self, parent): ...
        def showItem(self, index): ...

    registerView(NameplateView)
"""
import logging
from typing import List, Type

from PyQt6.QtCore import QModelIndex
from PyQt6.QtWidgets import QWidget


class ItemView:
    name: str = ""

    @staticmethod
    def match(obj: object) -> int:
        """0: not for this object; higher: more specific. The best match is shown.

        Typical scores: exact semanticId of a submodel version 100, other
        version of the same submodel 50, generic per object type 10.
        """
        return 0

    def __init__(self, parent: QWidget) -> None:
        self.widget = self.createWidget(parent)

    def createWidget(self, parent: QWidget) -> QWidget:
        raise NotImplementedError

    def showItem(self, index: QModelIndex) -> None:
        """Show the object of the file tree row; also called after edits."""
        raise NotImplementedError


SPECIFIC_VIEWS: List[Type[ItemView]] = []


def registerView(view: Type[ItemView]) -> Type[ItemView]:
    """Make a view available in the Specific tab; usable as class decorator."""
    SPECIFIC_VIEWS.append(view)
    return view


def _score(view: Type[ItemView], obj: object) -> int:
    try:
        return view.match(obj)
    except Exception:  # a broken (plugin) view must not break opening objects
        logging.exception(f"View {view.name} failed to match {type(obj).__name__}")
        return 0


def specificViews(obj: object) -> List[Type[ItemView]]:
    """Views for obj, best match first."""
    scored = [(_score(view, obj), view) for view in SPECIFIC_VIEWS]
    return [view for score, view in sorted(scored, key=lambda s: -s[0]) if score > 0]


# Built-in views register themselves on import, like plugins
from aas_editor.views import documentation, nameplate, technical_data  # noqa: E402,F401
