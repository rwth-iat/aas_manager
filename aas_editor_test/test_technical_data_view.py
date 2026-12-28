# QtWebEngineWidgets must be imported before the QApplication exists (qapp)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
import io
import json
import re
from pathlib import Path

import pytest

from aas_editor_test.test_nameplate_view import semanticId

SAMPLE = Path(__file__).parent.parent / "aas_editor" / "submodel_templates" / \
    "Technical_Data" / "2" / "0" / "IDTA 02003_Sample_TechnicalData.json"
V2 = "0173-1#01-AHX837#002"


@pytest.fixture
def sample(qapp, tmp_path):
    from aas_editor.package import Package

    # Its AAS has an empty asset type, which basyx cannot read even failsafe:
    # keep the submodel and the concept descriptions only
    data = json.loads(SAMPLE.read_text())
    data.pop("assetAdministrationShells")
    fixSample(data)  # more spec violations of the sample
    file = tmp_path / "technical_data.json"
    file.write_text(json.dumps(data))
    pack = Package(file)
    [submodel] = pack.submodels
    return pack, submodel


def fixSample(data) -> None:
    """Empty strings, invalid idShorts, property lists without value type."""
    if isinstance(data, dict):
        for key in [k for k, v in data.items() if v == ""]:
            del data[key]
        if "idShort" in data:  # e.g. "IEC CDD", "{arbitrary}"
            idShort = re.sub(r"[^A-Za-z0-9_-]", "_", data["idShort"])
            data["idShort"] = idShort if idShort[0].isalpha() else f"x{idShort}"
        if data.get("typeValueListElement") == "Property":
            data.setdefault("valueTypeListElement", "xs:string")
        for value in data.values():
            fixSample(value)
    elif isinstance(data, list):
        for value in data:
            fixSample(value)


def openView(pack, submodel):
    from aas_editor.views.technical_data import TechnicalDataView
    from aas_editor_test.test_performance import newPackTreeView

    tree = newPackTreeView()
    tree.add_pack_to_tree(pack)
    view = TechnicalDataView(None)
    view.keep = tree
    view.showItem(tree.indexOfObjects((pack, submodel)))
    return view


def lines(view) -> list:
    return [line.strip() for line in view.widget.toPlainText().splitlines()
            if line.strip()]


def test_matches_technical_data_versions(qapp) -> None:
    from basyx.aas import model

    from aas_editor.views.technical_data import TechnicalDataView

    def submodel(semId: str):
        return model.Submodel("urn:x", semantic_id=semanticId(semId))

    assert TechnicalDataView.match(submodel(V2)) == 100
    assert TechnicalDataView.match(
        submodel("https://admin-shell.io/ZVEI/TechnicalData/Submodel/1/2")) == 100
    assert TechnicalDataView.match(submodel("0173-1#01-AHX837#003")) == 50
    assert TechnicalDataView.match(submodel("0173-1#01-AHF578#003")) == 0


def test_general_information_and_classifications(sample) -> None:
    shown = lines(openView(*sample))
    assert "Manufacturer: Manufacturer AG" in shown
    assert any("12345" in line for line in shown)
    assert any("ECLASS" in line and "15.0" in line and "27274001" in line
               for line in shown)


def test_properties_with_names_and_units_from_concept_descriptions(sample) -> None:
    shown = lines(openView(*sample))
    # One section per property area, as in the submodel
    for heading in ("ECLASS", "IEC CDD", "CUSTOMER"):
        assert heading in shown
    assert any(line.startswith("diameter") and "30 mm" in line for line in shown)
    assert any(line.startswith("max. ambient temperature") and "70 °C" in line
               for line in shown)
    assert any(line.startswith("Material of the housing")
               and "plastic, brass nickel-plated" in line for line in shown)
    # Without a concept description: the idShort, readable
    assert any(line.startswith("Operating voltage type") for line in shown)


def test_further_information(sample) -> None:
    shown = lines(openView(*sample))
    assert any("2025-03-15" in line for line in shown)


def test_product_image_from_package(sample) -> None:
    from PyQt6.QtCore import QBuffer, QIODevice
    from PyQt6.QtGui import QImage

    pack, submodel = sample
    image = QImage(8, 8, QImage.Format.Format_RGB32)
    image.fill(0x00FF00)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    pack.fileStore.add_file("/aasx/files/product_front.jpg",
                            io.BytesIO(bytes(buffer.data())), "image/png")
    view = openView(pack, submodel)
    assert view.widget.toHtml().count("<img") == 1  # only the image in the package


def test_list_of_collections_is_shown(qapp) -> None:
    from basyx.aas import model

    from aas_editor.package import Package

    def item(power: str) -> model.SubmodelElementCollection:
        return model.SubmodelElementCollection(None, value=[
            model.Property("Power", model.datatypes.String, value=power)])

    points = model.SubmodelElementList(
        "OperatingPoints", model.SubmodelElementCollection,
        value=[item("5 kW"), item("7 kW")])
    names = model.SubmodelElementList(
        "Colours", model.Property, value_type_list_element=model.datatypes.String,
        value=[model.Property(None, model.datatypes.String, value=c)
               for c in ("red", "blue")])
    area = model.SubmodelElementCollection("Electrical", value=[points, names])
    submodel = model.Submodel("urn:td", semantic_id=semanticId(V2), submodel_element=[
        model.SubmodelElementCollection("TechnicalPropertyAreas", value=[area])])
    pack = Package()
    pack.add(submodel)
    assert lines(openView(pack, submodel)) == [
        "Electrical", "OperatingPoints", "1.", "Power: 5 kW", "2.", "Power: 7 kW",
        "Colours: red, blue"]


def test_area_without_id_short_gets_plain_heading(qapp) -> None:
    from basyx.aas import model

    from aas_editor.package import Package

    area = model.SubmodelElementCollection(None, value=[
        model.Property("Weight", model.datatypes.String, value="3 kg")])
    areas = model.SubmodelElementList(
        "TechnicalPropertyAreas", model.SubmodelElementCollection, value=[area]
    )
    submodel = model.Submodel(
        "urn:td",
        id_short="TechnicalData",
        semantic_id=semanticId(V2),
        submodel_element=[areas],
    )
    pack = Package()
    pack.add(submodel)
    text = openView(pack, submodel).widget.toPlainText()
    assert "generated" not in text and "Technical properties" in text
