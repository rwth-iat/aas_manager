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

    @pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
    def test_python_only_constant_is_invalid_json(self, constant: str) -> None:
        source, problems = check(f'{{\n  "idShort": "x",\n  "value": {constant}\n}}')
        [problem] = problems
        assert problem.line == 3
        assert problem.message.startswith("Invalid JSON")

    def test_unknown_model_type(self) -> None:
        source, problems = check(dict(PROPERTY, modelType="Proprety"))
        [problem] = problems
        assert "Proprety" in problem.message

    @pytest.mark.parametrize("modelType", [[], {}, 5])
    def test_model_type_that_is_no_text(self, modelType) -> None:
        from aas_editor.utils.json_check import fieldInfo, locate

        source, problems = check(dict(PROPERTY, modelType=modelType))
        [problem] = problems
        assert "modelType" in problem.message
        assert fieldInfo(locate(source), ("value",)) == "value"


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


def complete(source: str, rootType: str = "Property"):
    """Completions at the "|" in source."""
    from aas_editor.utils.json_check import completions

    offset = source.index("|")
    return completions(source.replace("|", "", 1), offset, rootType)


class TestCompletions:
    def test_field_names_of_object_required_first(self) -> None:
        result = complete('{\n  "idShort": "x",\n  |\n}')
        assert result.kind == "key"
        assert set(result.items[:2]) == {"modelType", "valueType"}  # required
        assert "value" in result.items and "semanticId" in result.items
        assert "idShort" not in result.items  # already there

    def test_typed_prefix_inside_quotes(self) -> None:
        source = '{\n  "idShort": "x",\n  "val|\n}'
        result = complete(source)
        assert result.kind == "key"
        assert result.items[:2] == ["valueType", "value"]
        assert result.start == source.index('"val')  # replaces from the quote

    def test_values_of_listed_field(self) -> None:
        result = complete('{"idShort": "x", "valueType": "xs:st|"}')
        assert result.kind == "value"
        assert result.items[0] == "xs:string"

    def test_element_in_list_uses_its_model_type(self) -> None:
        source = '{"id": "urn:sm", "modelType": "Submodel", "submodelElements": [' \
                 '{"modelType": "Range", |}]}'
        result = complete(source, "Submodel")
        assert "min" in result.items and "max" in result.items
        assert "submodelElements" not in result.items

    def test_model_type_of_new_element(self) -> None:
        source = '{"modelType": "Submodel", "submodelElements": [{"modelType": "|'
        result = complete(source, "Submodel")
        assert result.kind == "value"
        assert {"Property", "Range", "SubmodelElementCollection"} <= set(result.items)
        assert "Submodel" not in result.items

    def test_nested_objects_without_model_type(self) -> None:
        source = '{"idShort": "x", "semanticId": {"type": "|'
        result = complete(source)
        assert result.items == ["ExternalReference", "ModelReference"]
        source = '{"idShort": "x", "semanticId": {"keys": [{|'
        result = complete(source)
        assert result.items[:2] == ["type", "value"]

    def test_nothing_after_a_value(self) -> None:
        assert complete('{"idShort": "x"|}').items == []

    @pytest.mark.parametrize("key", ["C:\\x", "a\tb"])
    def test_half_written_key_before_the_cursor(self, key: str) -> None:
        assert complete(f'{{"{key}": "|').items == []


def fixed(data) -> str:
    """Apply the fix of the only problem; return the new text."""
    source, problems = check(data)
    [problem] = problems
    fix = problem.fix
    assert fix is not None
    return source[:fix.start] + fix.replacement + source[fix.end:]


class TestFixes:
    def test_insert_missing_required_field(self) -> None:
        data = dict(PROPERTY)
        del data["valueType"]
        new = fixed(data)
        assert json.loads(new)["valueType"] == "xs:string"
        assert check(new)[1] == []

    def test_closest_allowed_value(self) -> None:
        new = fixed({"id": "urn:sm", "modelType": "Submodel", "kind": "Templat"})
        assert json.loads(new)["kind"] == "Template"

    def test_rename_unknown_field_to_closest(self) -> None:
        new = fixed(dict(PROPERTY, semanticID={"type": "ExternalReference",
                                               "keys": [{"type": "GlobalReference",
                                                         "value": "urn:x"}]}))
        assert "semanticId" in json.loads(new) and check(new)[1] == []

    def test_valid_id_short(self) -> None:
        new = fixed(dict(PROPERTY, idShort="1 bad-"))
        assert check(new)[1] == []

    def test_fix_in_empty_nested_object(self) -> None:
        submodel = {"id": "urn:sm", "modelType": "Submodel",
                    "submodelElements": [{"idShort": "p", "modelType": "Property"}]}
        new = fixed(submodel)
        assert json.loads(new)["submodelElements"][0]["valueType"] == "xs:string"


class TestFieldRule:
    def test_id_short(self) -> None:
        from aas_editor.utils.json_check import fieldRule

        rule = fieldRule("Property", "id_short")
        assert rule.check("Phone") is None
        assert "letter" in rule.check("1bad")
        assert rule.check("") == "must not be empty"
        assert "letter" in rule.description

    def test_length_limit(self) -> None:
        from aas_editor.utils.json_check import fieldRule

        rule = fieldRule("Property", "category")
        assert rule.check("x" * 128) is None
        assert rule.check("x" * 129) == "at most 128 characters"

    def test_not_allowed_characters(self) -> None:
        from aas_editor.utils.json_check import fieldRule

        assert "not allowed" in fieldRule("Submodel", "id").check("urn:\x01x")

    def test_no_rule_for_unknown_or_non_text_fields(self) -> None:
        from aas_editor.utils.json_check import fieldRule

        assert fieldRule("Property", "no_such_field") is None
        assert fieldRule("NoSuchType", "id_short") is None
        assert fieldRule("Property", "value_type") is None  # a list, not text


def test_empty_id_short_is_reported_once() -> None:
    # Empty also breaks the format rule; one problem, without a rename fix
    source, problems = check(dict(PROPERTY, idShort=""))
    [problem] = problems
    assert problem.message == "idShort: must not be empty"
    assert problem.fix is None


def test_duplicate_key_is_reported(qapp) -> None:
    from aas_editor.utils.json_check import check

    text = ('{"modelType": "Property", "idShort": "X", '
            '"valueType": "xs:string", "idShort": "Y"}')
    [problem] = [p for p in check(text) if "twice" in p.message]
    assert problem.path == ("idShort",)
    assert text[problem.start:problem.end] == '"idShort"'
    assert problem.start == text.rindex('"idShort"')
