"""Checking files basyx cannot open against the AAS 3.1 schema."""
import io
import json
import re
import zipfile
from pathlib import Path

import pytest

from aas_editor_test.conftest import TEST_FILES_DIR

SAMPLE = TEST_FILES_DIR / "IDTA 02002-1-0_Template_ContactInformation.json"


@pytest.fixture
def jsonText(qapp) -> str:
    """The sample as AAS Manager writes JSON: valid."""
    from aas_editor.package import Package

    pack = Package(SAMPLE)
    out = io.StringIO()
    from basyx.aas.adapter.json import write_aas_json_file
    write_aas_json_file(out, pack.objStore, indent=2)
    return out.getvalue()


@pytest.fixture
def xmlText(qapp) -> str:
    from basyx.aas.adapter.xml import write_aas_xml_file

    from aas_editor.package import Package

    out = io.BytesIO()
    write_aas_xml_file(out, Package(SAMPLE).objStore)
    return out.getvalue().decode()


def write(tmp_path: Path, name: str, text: str) -> Path:
    file = tmp_path / name
    file.write_text(text, encoding="utf-8")
    return file


def messages(result) -> list:
    return [p.text() for p in result.problems]


class TestJson:
    def test_valid_file(self, tmp_path, jsonText) -> None:
        from aas_editor.utils.file_check import checkFile

        result = checkFile(write(tmp_path, "ok.json", jsonText))
        assert result.problems == [] and result.error is None

    def test_problem_with_line_and_place(self, tmp_path, jsonText) -> None:
        from aas_editor.utils.file_check import checkFile

        bad = jsonText.replace('"idShort": "Street"', '"idShort": "1 Street"', 1)
        result = checkFile(write(tmp_path, "bad.json", bad))
        [problem] = result.problems
        assert problem.line == bad[:bad.index('"1 Street"')].count("\n") + 1
        pattern = r"\w+\[\d+\]( › \w+\[\d+\])* › idShort"
        assert re.fullmatch(pattern, problem.location)
        assert "must start with a letter" in problem.text()

    def test_invalid_json(self, tmp_path) -> None:
        from aas_editor.utils.file_check import checkFile

        text = '{\n  "submodels": [\n  oops'
        result = checkFile(write(tmp_path, "broken.json", text))
        [problem] = result.problems
        assert problem.line == 3 and "Invalid JSON" in problem.text()


class TestXml:
    def check(self, tmp_path, text: str):
        from aas_editor.utils.file_check import checkFile

        return checkFile(write(tmp_path, "file.xml", text))

    def test_valid_file(self, tmp_path, xmlText) -> None:
        assert self.check(tmp_path, xmlText).problems == []

    def test_id_short_in_plain_words(self, tmp_path, xmlText) -> None:
        bad = xmlText.replace("<aas:idShort>ContactInformations<",
                              "<aas:idShort>1 Contact<", 1)
        [problem] = self.check(tmp_path, bad).problems
        assert problem.location == "submodels › submodel '1 Contact' › idShort"
        assert problem.message == "'1 Contact' must start with a letter and contain " \
                                  "only letters, digits, _ and -, not ending with -"

    def test_wrong_value_suggests_closest(self, tmp_path, xmlText) -> None:
        bad = xmlText.replace("<aas:valueType>xs:string<",
                              "<aas:valueType>xs:strin<", 1)
        [problem] = self.check(tmp_path, bad).problems
        assert problem.message == "'xs:strin' is not allowed, did you mean 'xs:string'?"

    def test_missing_element(self, tmp_path, xmlText) -> None:
        bad = xmlText.replace("<aas:valueType>xs:string</aas:valueType>", "", 1)
        [problem] = self.check(tmp_path, bad).problems
        assert problem.message == "'valueType' is missing"

    def test_empty_value(self, tmp_path, xmlText) -> None:
        bad = re.sub(r"<aas:id>[^<]*</aas:id>", "<aas:id></aas:id>", xmlText, count=1)
        [problem] = self.check(tmp_path, bad).problems
        assert problem.message == "must not be empty"

    def test_invalid_xml(self, tmp_path) -> None:
        [problem] = self.check(tmp_path, "<a>\n<b>\n</a>").problems
        assert problem.line is not None and "Invalid XML" in problem.text()


class TestAasx:
    def test_checks_the_aas_part_inside(self, qapp, tmp_path) -> None:
        from aas_editor.package import Package
        from aas_editor.utils.file_check import checkFile

        good = tmp_path / "good.aasx"
        Package(SAMPLE).write(good)
        assert checkFile(good).problems == []

        bad = tmp_path / "bad.aasx"
        with zipfile.ZipFile(good) as source, zipfile.ZipFile(bad, "w") as target:
            for item in source.infolist():
                data = source.read(item)
                if item.filename.endswith(".xml") and b"<aas:idShort>" in data:
                    data = data.replace(b"<aas:idShort>ContactInformations<",
                                        b"<aas:idShort>1 Contact<", 1)
                target.writestr(item, data)
        result = checkFile(bad)
        assert len(result.problems) == 1
        assert result.part.endswith(".xml")


def test_other_files_cannot_be_checked(tmp_path) -> None:
    from aas_editor.utils.file_check import checkFile

    result = checkFile(write(tmp_path, "notes.txt", "hello"))
    assert result.problems == [] and "cannot be checked" in result.error


class TestVersionsAndDuplicates:
    def test_aas_3_0_xml_is_checked_like_3_1(self, tmp_path, xmlText) -> None:
        from aas_editor.utils.file_check import checkFile

        old = xmlText.replace("https://admin-shell.io/aas/3/1",
                              "https://admin-shell.io/aas/3/0")
        assert checkFile(write(tmp_path, "v30.xml", old)).problems == []
        bad = old.replace("<aas:idShort>ContactInformations<", "<aas:idShort>1 C<", 1)
        assert len(checkFile(write(tmp_path, "v30bad.xml", bad)).problems) == 1

    def test_older_versions_are_not_checked(self, tmp_path) -> None:
        from aas_editor.utils.file_check import checkFile

        v2 = '<aas:aasenv xmlns:aas="http://www.admin-shell.io/aas/2/0"/>'
        result = checkFile(write(tmp_path, "v2.xml", v2))
        assert result.problems == [] and "AAS 3" in result.error

    def test_empty_id_short_reported_once(self, tmp_path, jsonText, xmlText) -> None:
        from aas_editor.utils.file_check import checkFile

        bad = jsonText.replace('"idShort": "Street"', '"idShort": ""', 1)
        assert messages(checkFile(write(tmp_path, "e.json", bad)))[0].endswith(
            "idShort: must not be empty")
        assert len(checkFile(write(tmp_path, "e.json", bad)).problems) == 1
        bad = xmlText.replace("<aas:idShort>ContactInformations<", "<aas:idShort><", 1)
        assert [p.message for p in checkFile(write(tmp_path, "e.xml", bad)).problems] \
            == ["must not be empty"]
