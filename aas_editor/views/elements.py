#  Copyright (C) 2026  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
"""Reading submodel elements for views: by idShort, as display text."""
from typing import Iterable, Optional

from basyx.aas import model


def elements(container: object) -> Iterable:
    if container is None:
        return ()
    if isinstance(container, model.Submodel):
        return container.submodel_element
    value = getattr(container, "value", None)
    return value if isinstance(value, Iterable) and not isinstance(value, str) else ()


def child(container: object, idShort: str) -> Optional[model.SubmodelElement]:
    """Element by idShort, ignoring case: templates and files differ in case."""
    wanted = idShort.lower()
    return next((e for e in elements(container)
                 if (getattr(e, "id_short", None) or "").lower() == wanted), None)


def text(element: Optional[model.SubmodelElement]) -> str:
    if isinstance(element, model.MultiLanguageProperty):
        texts = element.value or {}
        return texts.get("en") or next(iter(texts.values()), "")
    if isinstance(element, model.Range):
        bounds = [str(b) for b in (element.min, element.max) if b is not None]
        return " – ".join(bounds)
    if isinstance(element, (model.Property, model.File)):
        return "" if element.value is None else str(element.value)
    return ""
