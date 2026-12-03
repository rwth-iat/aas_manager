# QtWebEngineWidgets must be imported before the QApplication exists (qapp)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
import io
from pathlib import Path

import pytest

TEMPLATE = Path(__file__).parent.parent / "aas_editor" / "submodel_templates" / \
    "Digital nameplate" / "3" / "0" / "2" / \
    "IDTA 02006-3-0-2_Template_Digital Nameplate.json"
V3 = "https://admin-shell.io/idta/nameplate/3/0/Nameplate"
V2 = "https://admin-shell.io/zvei/nameplate/2/0/Nameplate"


def semanticId(value: str):
    from basyx.aas import model

    return model.ExternalReference((model.Key(model.KeyTypes.GLOBAL_REFERENCE, value),))


def mlp(idShort: str, text: str):
    from basyx.aas import model

    texts = model.MultiLanguageTextType({"en": text})
    return model.MultiLanguageProperty(idShort, texts)


def prop(idShort: str, value: str):
    from basyx.aas import model

    return model.Property(idShort, model.datatypes.String, value=value)


@pytest.fixture
def v3Pack(qapp):
    """The bundled v3 template, filled like a real nameplate."""
    from basyx.aas import model

    from aas_editor.package import Package

    pack = Package(TEMPLATE)
    [nameplate] = pack.submodels
    nameplate.get_referable("ManufacturerName").value = \
        model.MultiLanguageTextType({"en": "ACME GmbH", "de": "ACME Deutschland"})
    nameplate.get_referable("ManufacturerProductDesignation").value = \
        model.MultiLanguageTextType({"en": "Pump P-100"})
    nameplate.get_referable("SerialNumber").value = "SN-4711"
    nameplate.get_referable("YearOfConstruction").value = "2024"
    nameplate.get_referable("HardwareVersion").value = ""
    address = nameplate.get_referable("AddressInformation")
    address.value.add(mlp("Street", "Main Street 1"))
    address.value.add(mlp("Zipcode", "52062"))
    address.value.add(mlp("CityTown", "Aachen"))
    markings = nameplate.get_referable("Markings")
    marking = next(iter(markings.value))
    marking.get_referable("MarkingName").value = "CE"
    return pack


def openView(pack, submodel):
    from aas_editor.views.nameplate import NameplateView
    from aas_editor_test.test_performance import newPackTreeView

    tree = newPackTreeView()
    tree.add_pack_to_tree(pack)
    view = NameplateView(None)
    view.keep = tree
    view.showItem(tree.indexOfObjects((pack, submodel)))
    return view


def text(view) -> str:
    return view.widget.toPlainText()


def test_matches_nameplate_versions(qapp) -> None:
    from basyx.aas import model

    from aas_editor.views.nameplate import NameplateView

    def submodel(semId: str):
        return model.Submodel("urn:x", id_short="Nameplate",
                              semantic_id=semanticId(semId))

    assert NameplateView.match(submodel(V3)) == 100
    assert NameplateView.match(submodel(V2)) == 100
    assert NameplateView.match(
        submodel("https://admin-shell.io/idta/nameplate/4/0/Nameplate")) == 50
    assert NameplateView.match(
        submodel("https://admin-shell.io/zvei/nameplate/1/0/ContactInformations")) == 0
    assert NameplateView.match(prop("Nameplate", "x")) == 0


def test_registered_as_specific_view(qapp) -> None:
    from basyx.aas import model

    from aas_editor.views import specificViews
    from aas_editor.views.nameplate import NameplateView

    submodel = model.Submodel("urn:x", semantic_id=semanticId(V3))
    assert specificViews(submodel)[0] is NameplateView


def test_v3_card_shows_filled_fields_only(v3Pack) -> None:
    [nameplate] = v3Pack.submodels
    shown = text(openView(v3Pack, nameplate))
    for expected in ("ACME GmbH", "Pump P-100", "Serial number", "SN-4711", "2024",
                     "Main Street 1", "52062 Aachen", "Markings", "CE"):
        assert expected in shown
    assert "ACME Deutschland" not in shown  # English preferred
    assert "Hardware version" not in shown  # empty fields are left out


def test_v2_card_with_address(qapp) -> None:
    from basyx.aas import model

    from aas_editor.package import Package

    address = model.SubmodelElementCollection(
        "Address", value=[mlp("Street", "Ring 5"), mlp("Zipcode", "10115"),
                          mlp("CityTown", "Berlin")])
    nameplate = model.Submodel("urn:np2", id_short="Nameplate",
                               semantic_id=semanticId(V2),
                               submodel_element=[mlp("ManufacturerName", "Old Corp"),
                                                 prop("SerialNumber", "42"), address])
    pack = Package()
    pack.add(nameplate)
    shown = text(openView(pack, nameplate))
    assert "Old Corp" in shown and "42" in shown and "10115 Berlin" in shown


def test_company_logo_from_package_file(v3Pack) -> None:
    from PyQt6.QtCore import QBuffer, QIODevice
    from PyQt6.QtGui import QImage

    image = QImage(8, 8, QImage.Format.Format_RGB32)
    image.fill(0xFF0000)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    name = v3Pack.fileStore.add_file("/aasx/logo.png", io.BytesIO(bytes(buffer.data())),
                                     "image/png")
    [nameplate] = v3Pack.submodels
    nameplate.get_referable("CompanyLogo").value = name
    view = openView(v3Pack, nameplate)
    assert "<img" in view.widget.toHtml()
    assert not view.logo.isNull()


def test_shows_next_nameplate(v3Pack) -> None:
    from basyx.aas import model

    [nameplate] = v3Pack.submodels
    view = openView(v3Pack, nameplate)
    other = model.Submodel("urn:np3", id_short="Other", semantic_id=semanticId(V3),
                           submodel_element=[mlp("ManufacturerName", "Second Ltd")])
    v3Pack.add(other)
    from aas_editor_test.test_performance import newPackTreeView

    tree = newPackTreeView()  # a tree that has the new submodel
    tree.add_pack_to_tree(v3Pack)
    view.showItem(tree.indexOfObjects((v3Pack, other)))
    assert "Second Ltd" in text(view) and "ACME" not in text(view)
