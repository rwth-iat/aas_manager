#  Copyright (C) 2026  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
"""Digital Nameplate (IDTA 02006, ZVEI v1/v2): the submodel as a read-only card."""
import html
import io
import re
from typing import Iterable, List, Optional

from basyx.aas import model
from PyQt6.QtCore import QModelIndex, QUrl
from PyQt6.QtGui import QImage, QTextDocument
from PyQt6.QtWidgets import QTextBrowser, QWidget

from aas_editor.settings.app_settings import OBJECT_ROLE, PACKAGE_ROLE
from aas_editor.views import ItemView, registerView

SEMANTIC_IDS = {
    "https://admin-shell.io/idta/nameplate/3/0/Nameplate",
    "https://admin-shell.io/zvei/nameplate/2/0/Nameplate",
    "https://admin-shell.io/zvei/nameplate/1/0/Nameplate",
}
OTHER_VERSION = re.compile(r"/nameplate/\d+/\d+/Nameplate$", re.IGNORECASE)
PRODUCT_FIELDS = [
    ("Product root", "ManufacturerProductRoot"),
    ("Product family", "ManufacturerProductFamily"),
    ("Product type", "ManufacturerProductType"),
    ("Order code", "OrderCodeOfManufacturer"),
    ("Article number", "ProductArticleNumberOfManufacturer"),
    ("Serial number", "SerialNumber"),
    ("Year of construction", "YearOfConstruction"),
    ("Date of manufacture", "DateOfManufacture"),
    ("Hardware version", "HardwareVersion"),
    ("Firmware version", "FirmwareVersion"),
    ("Software version", "SoftwareVersion"),
    ("Country of origin", "CountryOfOrigin"),
    ("Product URI", "URIOfTheProduct"),
    ("Facility", "UniqueFacilityIdentifier"),
]
LOGO_URL = QUrl("nameplate-logo")


class _Card(QTextBrowser):
    """Read-only rich text; serves the company logo as an image resource."""

    def __init__(self, parent: Optional[QWidget]):
        super().__init__(parent, openExternalLinks=True)
        self.logo = QImage()

    def loadResource(self, type: int, url: QUrl):
        if url == LOGO_URL:
            return self.logo
        return super().loadResource(type, url)


@registerView
class NameplateView(ItemView):
    name = "Nameplate"

    @staticmethod
    def match(obj) -> int:
        if not isinstance(obj, model.Submodel) or not obj.semantic_id:
            return 0
        values = [key.value for key in obj.semantic_id.key]
        if SEMANTIC_IDS.intersection(values):
            return 100
        return 50 if any(OTHER_VERSION.search(v) for v in values) else 0

    def createWidget(self, parent: Optional[QWidget]) -> QWidget:
        return _Card(parent)

    @property
    def logo(self) -> QImage:
        return self.widget.logo

    def showItem(self, index: QModelIndex) -> None:
        nameplate = index.data(OBJECT_ROLE)
        logoFile = _child(nameplate, "CompanyLogo")
        self.widget.logo = _logo(index.data(PACKAGE_ROLE), logoFile)
        self.widget.setHtml(_cardHtml(nameplate, hasLogo=not self.widget.logo.isNull()))


def _cardHtml(nameplate: model.Submodel, hasLogo: bool) -> str:
    parts = []
    if hasLogo:
        parts.append(f"<p><img src='{LOGO_URL.toString()}' height='56'></p>")
    parts.append(f"<h2>{_esc(_text(_child(nameplate, 'ManufacturerName')))}</h2>")
    designation = _text(_child(nameplate, "ManufacturerProductDesignation"))
    if designation:
        parts.append(f"<p>{_esc(designation)}</p>")

    rows = [(label, _text(_child(nameplate, idShort)))
            for label, idShort in PRODUCT_FIELDS]
    rows = [(label, value) for label, value in rows if value]
    if rows:
        parts.append("<h3>Product</h3><table cellpadding='2'>")
        labelStyle = "padding-right: 16px; opacity: 0.7"
        parts += [f"<tr><td style='{labelStyle}'>{_esc(label)}</td>"
                  f"<td>{_valueHtml(value)}</td></tr>" for label, value in rows]
        parts.append("</table>")

    address = _child(nameplate, "AddressInformation") or _child(nameplate, "Address")
    lines = _addressLines(address) if address is not None else []
    if lines:
        addressHtml = "<br>".join(_esc(line) for line in lines)
        parts.append(f"<h3>Address</h3><p>{addressHtml}</p>")

    markings = [_markingText(m) for m in _elements(_child(nameplate, "Markings"))]
    markings = [m for m in markings if m]
    if markings:
        parts.append("<h3>Markings</h3><ul>")
        parts += [f"<li>{_esc(m)}</li>" for m in markings]
        parts.append("</ul>")
    return "".join(parts)


def _addressLines(address) -> List[str]:
    def get(*path: str) -> str:
        element = address
        for idShort in path:
            element = _child(element, idShort)
        return _text(element)

    cityLine = f"{get('Zipcode')} {get('CityTown')}".strip()
    lines = [get("Street"), cityLine, get("StateCounty"), get("NationalCode")]
    phone, email = get("Phone", "TelephoneNumber"), get("Email", "EmailAddress")
    lines += [f"Phone: {phone}" if phone else "", f"Email: {email}" if email else ""]
    return [line for line in lines if line]


def _markingText(marking) -> str:
    names = ("MarkingName", "DesignationOfCertificateOrApproval",
             "MarkingAdditionalText")
    return " · ".join(t for t in (_text(_child(marking, n)) for n in names) if t)


def _elements(container) -> Iterable:
    if container is None:
        return ()
    if isinstance(container, model.Submodel):
        return container.submodel_element
    value = getattr(container, "value", None)
    return value if isinstance(value, Iterable) and not isinstance(value, str) else ()


def _child(container, idShort: str):
    """Element by idShort, ignoring case: templates and files differ in case."""
    wanted = idShort.lower()
    return next((e for e in _elements(container)
                 if (getattr(e, "id_short", None) or "").lower() == wanted), None)


def _text(element) -> str:
    if isinstance(element, model.MultiLanguageProperty):
        texts = element.value or {}
        return texts.get("en") or next(iter(texts.values()), "")
    if isinstance(element, model.Range):
        bounds = [str(b) for b in (element.min, element.max) if b is not None]
        return " – ".join(bounds)
    if isinstance(element, (model.Property, model.File)):
        return "" if element.value is None else str(element.value)
    return ""


def _valueHtml(value: str) -> str:
    if value.startswith(("http://", "https://")):
        return f"<a href='{_esc(value)}'>{_esc(value)}</a>"
    return _esc(value)


def _esc(text: str) -> str:
    return html.escape(text, quote=True)


def _logo(pack, logoFile) -> QImage:
    """The company logo from the package's supplementary files, if there."""
    if pack is None or not isinstance(logoFile, model.File) or not logoFile.value:
        return QImage()
    data = io.BytesIO()
    try:
        pack.fileStore.write_file(logoFile.value, data)
    except KeyError:  # path not in the package, e.g. an external URL
        return QImage()
    return QImage.fromData(data.getvalue())
