import json

import pytest

PROPERTY = {"idShort": "Phone", "modelType": "Property", "valueType": "xs:string",
            "value": "+49"}


def text(data) -> str:
    return json.dumps(data, indent=2)


def lineOf(source: str, needle: str) -> int:
    return source[:source.index(needle)].count("\n") + 1


def check(data):
    from aas_editor.utils.json_check import check as checkText

    source = text(data) if not isinstance(data, str) else data
    return source, checkText(source)


class TestLocate:
    def test_spans_of_keys_and_values(self) -> None:
        from aas_editor.utils.json_check import locate

        source = '{\n  "a": [1, {"b": "x"}]\n}'
        located = locate(source)
        assert located.data == {"a": [1, {"b": "x"}]}
        start, end = located.values[("a", 1, "b")]
        assert source[start:end] == '"x"'
        start, end = located.keys[("a",)]
        assert source[start:end] == '"a"'
        start, end = located.values[()]
        assert (start, end) == (0, len(source))

    def test_strings_with_escapes_and_unicode(self) -> None:
        from aas_editor.utils.json_check import locate

        source = '{"t": "a\\"b „ü“", "n": -1.5e3, "z": null}'
        located = locate(source)
        assert located.data == json.loads(source)
        start, end = located.values[("n",)]
        assert source[start:end] == "-1.5e3"

    def test_invalid_json_raises_with_line(self) -> None:
        from aas_editor.utils.json_check import locate

        with pytest.raises(json.JSONDecodeError):
            locate('{\n  "a": 1,\n  oops\n}')


class TestCheck:
    def test_valid_object_has_no_problems(self) -> None:
        assert check(PROPERTY)[1] == []

    def test_missing_required_field_at_object(self) -> None:
        data = dict(PROPERTY)
        del data["valueType"]
        source, problems = check(data)
        [problem] = problems
        assert problem.message == "'valueType' is required"
        assert problem.line == 1

    def test_bad_id_short_points_at_value(self) -> None:
        source, problems = check(dict(PROPERTY, idShort="1bad"))
        [problem] = problems
        assert problem.path == ("idShort",)
        assert "idShort" in problem.message and "letter" in problem.message
        assert problem.line == lineOf(source, '"1bad"')
        assert source[problem.start:problem.end] == '"1bad"'

    def test_wrong_enum_lists_allowed_values(self) -> None:
        submodel = {"id": "urn:sm", "modelType": "Submodel", "kind": "Templat"}
        source, problems = check(submodel)
        [problem] = problems
        assert problem.message == "kind: 'Templat' is not one of Instance, Template"

    def test_error_in_element_follows_its_model_type(self) -> None:
        bad = dict(PROPERTY)
        del bad["valueType"]
        submodel = {"id": "urn:sm", "modelType": "Submodel",
                    "submodelElements": [PROPERTY, bad]}
        source, problems = check(submodel)
        [problem] = problems
        assert problem.path == ("submodelElements", 1)
        assert problem.message == "'valueType' is required"

    def test_syntax_error_is_one_problem_with_line(self) -> None:
        source, problems = check('{\n  "idShort": "x",\n  oops\n}')
        [problem] = problems
        assert problem.line == 3
        assert problem.message.startswith("Invalid JSON")

    def test_unknown_model_type(self) -> None:
        source, problems = check(dict(PROPERTY, modelType="Proprety"))
        [problem] = problems
        assert "Proprety" in problem.message


class TestCursorAndHover:
    SUBMODEL = {"id": "urn:sm", "modelType": "Submodel", "kind": "Instance",
                "submodelElements": [PROPERTY, dict(PROPERTY, idShort="Fax")]}

    def test_path_at_cursor(self) -> None:
        from aas_editor.utils.json_check import locate, pathAt, pathLabel

        source = text(self.SUBMODEL)
        located = locate(source)
        offset = source.index('"Fax"') + 2
        assert pathLabel(pathAt(located, offset)) == "submodelElements[1] › idShort"
        assert pathAt(located, 0) == ()

    def test_hover_on_key_explains_field(self, qapp) -> None:  # basyx docs
        from aas_editor.utils.json_check import fieldInfo, locate, pathAt

        source = text(self.SUBMODEL)
        located = locate(source)
        info = fieldInfo(located, pathAt(located, source.index('"kind"') + 1))
        assert info.startswith("kind")
        assert "Instance, Template" in info
        info = fieldInfo(located, pathAt(located, source.index('"valueType"') + 1))
        assert "required" in info
        assert "xs:string" in info  # allowed values of the data type


def test_single_letter_id_short_is_valid() -> None:
    # The schema's regex wants 2 characters; IDTA templates use X, Y, Z
    assert check(dict(PROPERTY, idShort="X"))[1] == []
    assert check(dict(PROPERTY, idShort="ab-"))[1] != []  # must not end with -


def test_unknown_field_is_reported_at_its_key() -> None:
    # basyx drops unknown fields on Apply: a typo would vanish silently
    source, problems = check(dict(PROPERTY, semanticID={"type": "x"}))
    [problem] = problems
    assert problem.message == "semanticID: not a field of Property, it would be dropped"
    assert source[problem.start:problem.end] == '"semanticID"'


def test_unknown_field_in_nested_element() -> None:
    submodel = {"id": "urn:sm", "modelType": "Submodel",
                "submodelElements": [dict(PROPERTY, kind="Instance")]}
    source, problems = check(submodel)
    [problem] = problems
    assert problem.path == ("submodelElements", 0, "kind")
