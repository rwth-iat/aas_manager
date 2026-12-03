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
import re
from typing import List, Optional

from basyx.aas import model
from PyQt6.QtCore import QModelIndex
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QWidget

from aas_editor.settings.app_settings import OBJECT_ROLE, PACKAGE_ROLE
from aas_editor.views import ItemView, registerView
from aas_editor.views.card import Card, esc, packageImage, valueHtml
from aas_editor.views.elements import child, elements, text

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
LOGO = "nameplate-logo"


@registerView
class NameplateView(ItemView):
    name = "Nameplate"

    @staticmethod
    def match(obj: object) -> int:
        if not isinstance(obj, model.Submodel) or not obj.semantic_id:
            return 0
        values = [key.value for key in obj.semantic_id.key]
        if SEMANTIC_IDS.intersection(values):
            return 100
        return 50 if any(OTHER_VERSION.search(v) for v in values) else 0

    def createWidget(self, parent: Optional[QWidget]) -> QWidget:
        return Card(parent)

    @property
    def logo(self) -> QImage:
        return self.widget.images.get(LOGO, QImage())

    def showItem(self, index: QModelIndex) -> None:
        nameplate = index.data(OBJECT_ROLE)
        logoFile = child(nameplate, "CompanyLogo")
        path = logoFile.value if isinstance(logoFile, model.File) else None
        self.widget.images = {LOGO: packageImage(index.data(PACKAGE_ROLE), path)}
        self.widget.setHtml(_cardHtml(nameplate, hasLogo=not self.logo.isNull()))


def _cardHtml(nameplate: model.Submodel, hasLogo: bool) -> str:
    parts = []
    if hasLogo:
        parts.append(f"<p><img src='{LOGO}' height='56'></p>")
    parts.append(f"<h2>{esc(text(child(nameplate, 'ManufacturerName')))}</h2>")
    designation = text(child(nameplate, "ManufacturerProductDesignation"))
    if designation:
        parts.append(f"<p>{esc(designation)}</p>")

    rows = [(label, text(child(nameplate, idShort)))
            for label, idShort in PRODUCT_FIELDS]
    rows = [(label, value) for label, value in rows if value]
    if rows:
        parts.append("<h3>Product</h3><table cellpadding='2'>")
        labelStyle = "padding-right: 16px; opacity: 0.7"
        parts += [f"<tr><td style='{labelStyle}'>{esc(label)}</td>"
                  f"<td>{valueHtml(value)}</td></tr>" for label, value in rows]
        parts.append("</table>")

    address = child(nameplate, "AddressInformation") or child(nameplate, "Address")
    lines = _addressLines(address) if address is not None else []
    if lines:
        addressHtml = "<br>".join(esc(line) for line in lines)
        parts.append(f"<h3>Address</h3><p>{addressHtml}</p>")

    markings = [_markingText(m) for m in elements(child(nameplate, "Markings"))]
    markings = [m for m in markings if m]
    if markings:
        parts.append("<h3>Markings</h3><ul>")
        parts += [f"<li>{esc(m)}</li>" for m in markings]
        parts.append("</ul>")
    return "".join(parts)


def _addressLines(address: Optional[model.SubmodelElement]) -> List[str]:
    def get(*path: str) -> str:
        element = address
        for idShort in path:
            element = child(element, idShort)
        return text(element)

    cityLine = f"{get('Zipcode')} {get('CityTown')}".strip()
    lines = [get("Street"), cityLine, get("StateCounty"), get("NationalCode")]
    phone, email = get("Phone", "TelephoneNumber"), get("Email", "EmailAddress")
    lines += [f"Phone: {phone}" if phone else "", f"Email: {email}" if email else ""]
    return [line for line in lines if line]


def _markingText(marking: model.SubmodelElement) -> str:
    names = ("MarkingName", "DesignationOfCertificateOrApproval",
             "MarkingAdditionalText")
    return " · ".join(t for t in (text(child(marking, n)) for n in names) if t)
