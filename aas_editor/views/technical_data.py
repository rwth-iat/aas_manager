#  Copyright (C) 2026  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
"""Technical Data (IDTA 02003): product data with names and units from the
concept descriptions, as a read-only card."""
from typing import List, Optional, Tuple

from basyx.aas import model
from PyQt6.QtCore import QModelIndex
from PyQt6.QtWidgets import QWidget

from aas_editor.package import Package
from aas_editor.settings.app_settings import OBJECT_ROLE, PACKAGE_ROLE
from aas_editor.views import ItemView, registerView
from aas_editor.views.card import Card, esc, packageImage, valueHtml
from aas_editor.views.elements import child, elements, text

SEMANTIC_IDS = {
    "0173-1#01-AHX837#002",  # IDTA 02003 v2
    "https://admin-shell.io/ZVEI/TechnicalData/Submodel/1/2",
    "https://admin-shell.io/ZVEI/TechnicalData/Submodel/1/1",
}
OTHER_VERSION = "0173-1#01-AHX837#"
GENERAL_FIELDS = [("Manufacturer", "ManufacturerName"),
                  ("Product", "ManufacturerProductDesignation"),
                  ("Article number", "ManufacturerArticleNumber"),
                  ("Order code", "ManufacturerOrderCode")]
CLASSIFICATION_FIELDS = ["ClassificationSystem", "ClassificationSystemVersion",
                         "ProductClassId", "ProductClassCodedName", "ProductClassName"]


@registerView
class TechnicalDataView(ItemView):
    name = "Technical Data"

    @staticmethod
    def match(obj: object) -> int:
        if not isinstance(obj, model.Submodel) or not obj.semantic_id:
            return 0
        values = [key.value for key in obj.semantic_id.key]
        if SEMANTIC_IDS.intersection(values):
            return 100
        return 50 if any(v.startswith(OTHER_VERSION) for v in values) else 0

    def createWidget(self, parent: Optional[QWidget]) -> QWidget:
        return Card(parent)

    def showItem(self, index: QModelIndex) -> None:
        pack = index.data(PACKAGE_ROLE)
        submodel = index.data(OBJECT_ROLE)
        self.widget.images = {}
        parts = self._general(pack, child(submodel, "GeneralInformation"))
        parts += _classifications(child(submodel, "ProductClassifications"))
        for area in elements(child(submodel, "TechnicalPropertyAreas")):
            rows = _propertyRows(pack, area, depth=0)
            if rows:
                # Not the display name: in practice "Technical property area" for all
                heading = _idShort(area) or "Technical properties"
                parts.append(f"<h3>{esc(heading)}</h3>")
                parts += rows
        further = _fieldRows(pack, child(submodel, "FurtherInformation"))
        if further:
            parts += ["<h3>Further information</h3>", *further]
        self.widget.setHtml("".join(parts))

    def _general(self, pack: Optional[Package],
                 general: Optional[model.SubmodelElement]) -> List[str]:
        parts = []
        for image in elements(child(general, "ProductImages")):
            file = child(image, "ImageFile")
            path = file.value if isinstance(file, model.File) else None
            picture = packageImage(pack, path)
            if not picture.isNull():
                name = f"image-{len(self.widget.images)}"
                self.widget.images[name] = picture
                parts.append(f"<img src='{name}' height='96'> ")
        rows = [(label, text(child(general, idShort)))
                for label, idShort in GENERAL_FIELDS]
        rows = [_line(label, value) for label, value in rows if value]
        if rows:
            parts = ["<h3>General information</h3>", *parts, *rows]
        return parts


def _classifications(classifications: Optional[model.SubmodelElement]) -> List[str]:
    lines = []
    for classification in elements(classifications):
        texts = [text(child(classification, f)) for f in CLASSIFICATION_FIELDS]
        texts = [t for t in texts if t]
        if texts:
            lines.append(f"<p>{esc(' · '.join(texts))}</p>")
    return ["<h3>Product classifications</h3>", *lines] if lines else []


def _propertyRows(pack: Optional[Package], container: Optional[model.SubmodelElement],
                  depth: int) -> List[str]:
    """One line per property; collections and lists of them as indented groups."""
    rows = []
    indent = f"margin-left: {16 * depth}px"
    for i, element in enumerate(elements(container), start=1):
        name, unit = _nameAndUnit(pack, element)
        name = name or f"{i}."  # an item of a list
        if isinstance(element, model.SubmodelElementCollection) \
                or isinstance(element, model.SubmodelElementList) \
                and any(isinstance(e, model.SubmodelElementCollection)
                        for e in element.value):
            inner = _propertyRows(pack, element, depth + 1)
            if inner:
                rows.append(f"<p style='{indent}'><b>{esc(name)}</b></p>")
                rows += inner
            continue
        value = _valueText(element)
        if value:
            shown = f"{value} {unit}" if unit else value
            rows.append(f"<p style='{indent}'>{_line(name, shown)[3:]}")
    return rows


def _fieldRows(pack: Optional[Package],
               container: Optional[model.SubmodelElement]) -> List[str]:
    rows = []
    for element in elements(container):
        value = _valueText(element)
        if value:
            rows.append(_line(_nameAndUnit(pack, element)[0], value))
    return rows


def _line(label: str, value: str) -> str:
    return f"<p>{esc(label)}: {valueHtml(value)}</p>"


def _valueText(element: model.SubmodelElement) -> str:
    if isinstance(element, model.SubmodelElementList):
        return ", ".join(t for t in (_valueText(e) for e in element.value) if t)
    return text(element)


def _idShort(element: model.SubmodelElement) -> str:
    """With spaces; items of a list have none, basyx fills in a generated one."""
    idShort = element.id_short or ""
    return "" if idShort.startswith("generated_submodel_list_hack_") \
        else idShort.replace("_", " ")


def _label(element: model.SubmodelElement) -> str:
    """Display name, else the idShort with spaces."""
    names = element.display_name or {}
    return names.get("en") or next(iter(names.values()), "") \
        or _idShort(element)


def _nameAndUnit(pack: Optional[Package],
                 element: model.SubmodelElement) -> Tuple[str, str]:
    """Preferred name and unit of the element's concept description, if in the
    package; else its label."""
    name = _label(element)
    content = _iec61360(pack, element)
    if content is None:
        return name, ""
    names = content.preferred_name or {}
    preferred = names.get("en") or next(iter(names.values()), "")
    return preferred or name, content.unit or ""


def _iec61360(pack: Optional[Package], element: model.SubmodelElement
              ) -> Optional[model.DataSpecificationIEC61360]:
    if pack is None or not element.semantic_id:
        return None
    for key in element.semantic_id.key:
        try:
            description = pack.objStore.get_item(key.value)
        except KeyError:
            continue
        for spec in description.embedded_data_specifications:
            content = spec.data_specification_content
            if isinstance(content, model.DataSpecificationIEC61360):
                return content
    return None
