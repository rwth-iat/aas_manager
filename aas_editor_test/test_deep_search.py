"""Search in all fields of all objects, as the detail tab shows them."""
# QtWebEngineWidgets must be imported before the QApplication exists (qapp)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
from typing import List

import pytest


@pytest.fixture
def pack(qapp):
    """Package: submodel Contact/[Info (collection)/[Phone], Email], one CD."""
    from basyx.aas import model

    from aas_editor.package import Package

    def semanticId(value: str) -> model.ExternalReference:
        return model.ExternalReference((model.Key(model.KeyTypes.GLOBAL_REFERENCE,
                                                  value),))

    phone = model.Property("Phone", model.datatypes.String, value="+49 241 80 phone",
                           semantic_id=semanticId("urn:example:phone"))
    email = model.Property("Email", model.datatypes.String, value="mail@example.org",
                           description=model.MultiLanguageTextType(
                               {"en": "Office email address"}))
    info = model.SubmodelElementCollection("Info", value=[phone])
    submodel = model.Submodel("urn:example:sm:contact", id_short="Contact",
                              submodel_element=[info, email])
    conceptDescription = model.ConceptDescription("urn:example:cd:phone",
                                                  id_short="PhoneConcept")
    pack = Package()
    pack.add(submodel)
    pack.add(conceptDescription)
    # Not as a Package attribute: it would be searched as a field
    OBJECTS[id(pack)] = {"phone": phone, "email": email, "info": info,
                         "submodel": submodel, "cd": conceptDescription}
    return pack


OBJECTS = {}


def objectsOf(pack) -> dict:
    return OBJECTS[id(pack)]


def search(pack, pattern: str, **kwargs):
    from aas_editor.models.deep_search import deepSearch

    return deepSearch([pack], pattern, **kwargs)


def hitFields(result, obj) -> List[str]:
    return [" › ".join(hit.field) for objHits in result.objects
            if objHits.objects[-1] is obj for hit in objHits.fields]


def hitObjects(result) -> list:
    return [objHits.objects[-1] for objHits in result.objects]


def test_finds_value_with_match_position(pack) -> None:
    result = search(pack, "241")
    phone = objectsOf(pack)["phone"]
    assert hitObjects(result) == [phone]
    [hit] = result.objects[0].fields
    assert hit.field == ("value",)
    assert hit.text == "+49 241 80 phone"
    assert hit.spans == [(4, 7)]


def test_finds_nested_fields_with_detail_tab_names(pack) -> None:
    result = search(pack, "urn:example:phone")
    assert hitFields(result, objectsOf(pack)["phone"]) == \
        ["semantic_id › key › Key 0 › value"]
    result = search(pack, "office")
    assert hitFields(result, objectsOf(pack)["email"]) == ["description › DictItem 0"]
    assert result.objects[0].fields[0].text == "en: Office email address"


def test_object_shared_by_two_fields_is_found_in_both(pack) -> None:
    from basyx.aas import model

    email = objectsOf(pack)["email"]
    reference = model.ExternalReference(
        (model.Key(model.KeyTypes.GLOBAL_REFERENCE, "urn:shared"),))
    email.semantic_id = email.value_id = reference
    assert sorted(hitFields(search(pack, "urn:shared"), email)) == \
        ["semantic_id › key › Key 0 › value", "value_id › key › Key 0 › value"]


def test_child_objects_are_own_results_not_parent_fields(pack) -> None:
    # "Phone" is in the collection's value, but the phone is its own object
    result = search(pack, "Phone", matchCase=True)
    objects = objectsOf(pack)
    assert hitObjects(result) == [objects["phone"], objects["cd"]]
    assert hitFields(result, objects["phone"]) == ["id_short"]


def test_result_knows_object_path_from_package(pack) -> None:
    result = search(pack, "241")
    objects = objectsOf(pack)
    assert result.objects[0].objects == (pack, objects["submodel"], objects["info"],
                                         objects["phone"])


def test_include_fields_with_wildcards(pack) -> None:
    phone = objectsOf(pack)["phone"]
    assert hitFields(search(pack, "phone", fields="id_short"), phone) == ["id_short"]
    assert hitFields(search(pack, "phone", fields="semantic*, value"), phone) == \
        ["value", "semantic_id › key › Key 0 › value"]


def test_case_whole_word_and_regex(pack) -> None:
    phone = objectsOf(pack)["phone"]
    assert search(pack, "PHONE", matchCase=True).count == 0
    # "phone" as a whole word: in the value, not inside "PhoneConcept"
    result = search(pack, "phone", wholeWord=True, fields="value, id_short")
    assert hitObjects(result) == [phone]
    assert search(pack, r"\+49 \d+", regExp=True).count == 1
    assert search(pack, r"\+49", regExp=False).count == 0


@pytest.mark.parametrize("pattern, count", [("100%", 1), ("C++", 1), ("10", 0)])
def test_whole_word_ending_in_a_sign(pack, pattern, count) -> None:
    objectsOf(pack)["phone"].value = "100% C++"
    assert search(pack, pattern, wholeWord=True, fields="value").count == count


def test_invalid_regex_raises_value_error(pack) -> None:
    with pytest.raises(ValueError):
        search(pack, "(", regExp=True)


def test_empty_pattern_finds_nothing(pack) -> None:
    assert search(pack, "").count == 0


def test_stops_at_limit(pack) -> None:
    result = search(pack, "e", limit=3)
    assert result.count == 3
    assert result.truncated
    assert not search(pack, "e").truncated


def test_counts_objects_and_fields(pack) -> None:
    result = search(pack, "phone")
    assert result.count == sum(len(o.fields) for o in result.objects)
    assert len(result.objects) == 2  # phone (3 fields) and the concept description


class TestIndexInFileTree:
    """A search result's object path finds its row in the file tree."""

    @pytest.fixture
    def view(self, pack):
        from aas_editor_test.test_performance import newPackTreeView

        view = newPackTreeView()
        view.add_pack_to_tree(pack)
        return view

    @pytest.mark.parametrize("pattern, name", [("241", "phone"), ("PhoneConcept", "cd"),
                                               ("Office", "email")])
    def test_finds_row_of_found_object(self, view, pack, pattern, name) -> None:
        from aas_editor.settings.app_settings import OBJECT_ROLE

        [objHits] = search(pack, pattern).objects
        index = view.indexOfObjects(objHits.objects)
        assert index.model() is view.model()  # proxy index, ready for the view
        assert index.data(OBJECT_ROLE) is objectsOf(pack)[name]

    def test_row_hidden_by_filter_gives_invalid_index(self, view, pack) -> None:
        [objHits] = search(pack, "241").objects
        view.model().search("Email", filterColumns=[0], filter=True)
        assert not view.indexOfObjects(objHits.objects).isValid()

    def test_object_not_in_tree_gives_invalid_index(self, view, pack) -> None:
        from basyx.aas import model

        lost = model.Property("Lost", model.datatypes.String)
        assert not view.indexOfObjects((pack, lost)).isValid()
