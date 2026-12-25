#  Copyright (C) 2026  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
"""Check an AAS file as it is on disk (JSON, XML or AASX) against the AAS 3.1
schema: for files basyx cannot open, to show what is wrong in them."""
import difflib
import functools
import posixpath
import re
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from lxml import etree

from aas_editor.utils.json_check import ID_SHORT_RULE, checkEnvironment, pathLabel

XSD_FILE = Path(__file__).parent.parent / "schemas" / "aas-3.1.xsd"
# As for JSON: IDTA templates use single-letter idShorts (X, Y, Z)
XSD_ID_SHORT = 'value="[a-zA-Z][a-zA-Z0-9_-]*[a-zA-Z0-9_]+"'
XSD_ID_SHORT_RELAXED = 'value="[a-zA-Z]([a-zA-Z0-9_-]*[a-zA-Z0-9_])?"'
AAS_3_0 = b"https://admin-shell.io/aas/3/0"
AAS_3_1 = b"https://admin-shell.io/aas/3/1"
ELEMENT = r"Element '(?:\{[^}]*\})?(?P<name>[\w-]+)'(?:, attribute '[^']*')?: "
# What reading a missing, damaged or encrypted package raises
UNREADABLE = (OSError, zipfile.BadZipFile, zlib.error, KeyError, RuntimeError)


@dataclass
class FileProblem:
    line: Optional[int]
    location: str  # where in the file: "submodels[0] › submodelElements[2]"
    message: str

    def text(self) -> str:
        where = f"{self.location}: " if self.location else ""
        line = f"Line {self.line}: " if self.line else ""
        return f"{line}{where}{self.message}"


@dataclass
class FileCheck:
    file: Path
    problems: List[FileProblem] = field(default_factory=list)
    part: Optional[str] = None  # the AAS part checked inside an AASX
    error: Optional[str] = None  # why the file could not be checked


def checkFile(file: Path) -> FileCheck:
    """Problems of an AAS file against the schema."""
    file = Path(file)
    result = FileCheck(file)
    suffix = file.suffix.lower()
    try:
        if suffix == ".json":
            result.problems = _checkJson(file.read_bytes())
        elif suffix == ".xml":
            result.problems = _checkXml(file.read_bytes())
        elif suffix == ".aasx":
            _checkAasx(file, result)
        else:
            result.error = f"{suffix or 'This'} files cannot be checked"
    except UNREADABLE as e:
        result.error = f"The file could not be read: {e}"
    except _OtherVersion as e:
        result.error = str(e)
    result.problems = _withoutDuplicates(result.problems)
    return result


class _OtherVersion(Exception):
    pass


def _withoutDuplicates(problems: List[FileProblem]) -> List[FileProblem]:
    """An empty value also breaks its format rule: report it once, as empty."""
    empty = {(p.line, p.location) for p in problems if p.message == "must not be empty"}
    return [p for p in problems if p.message == "must not be empty"
            or not ((p.line, p.location) in empty and p.message.startswith("''"))]


def _checkJson(data: bytes) -> List[FileProblem]:
    text = data.decode("utf-8-sig", errors="replace")
    problems = []
    for problem in checkEnvironment(text):
        label = pathLabel(problem.path)
        message = problem.message
        if label and message.startswith(f"{label}: "):
            message = message[len(label) + 2:]
        location = label if not problem.message.startswith("Invalid JSON") else ""
        problems.append(FileProblem(problem.line, location, message))
    return problems


@functools.lru_cache(maxsize=None)
def _xmlSchema() -> etree.XMLSchema:
    xsd = XSD_FILE.read_text(encoding="utf-8")
    xsd = xsd.replace(XSD_ID_SHORT, XSD_ID_SHORT_RELAXED)
    return etree.XMLSchema(etree.fromstring(xsd.encode()))


def _checkXml(data: bytes) -> List[FileProblem]:
    try:
        document = etree.fromstring(data, etree.XMLParser(huge_tree=True))
    except etree.XMLSyntaxError as e:
        return [FileProblem(e.lineno, "", f"Invalid XML: {e.msg}")]
    namespace = etree.QName(document).namespace or ""
    if namespace.encode() == AAS_3_0:  # the app reads 3.0 as 3.1: check it so
        document = etree.fromstring(data.replace(AAS_3_0, AAS_3_1),
                                    etree.XMLParser(huge_tree=True))
    elif namespace.encode() != AAS_3_1:
        raise _OtherVersion(f"Only AAS 3 files can be checked, not '{namespace}'")
    schema = _xmlSchema()
    schema.validate(document)
    return [FileProblem(error.line, _xmlLocation(document, error.path),
                        _xmlMessage(error.message))
            for error in schema.error_log]


def checkXmlText(text: str) -> List[FileProblem]:
    """Problems of AAS XML text, e.g. while it is being repaired."""
    try:
        return _withoutDuplicates(_checkXml(text.encode()))
    except _OtherVersion as e:
        return [FileProblem(None, "", str(e))]


def _xmlLocation(document: etree._Element, path: str) -> str:
    """The element of an error path as 'submodels › submodel 'Nameplate' › ...'."""
    namespaces = {prefix: uri for prefix, uri in document.nsmap.items() if prefix}
    try:
        found = document.getroottree().xpath(path, namespaces=namespaces)
    except etree.XPathError:
        found = []
    if not found:
        parts = [re.sub(r"^[\w-]+:", "", part) for part in path.split("/") if part]
        return " › ".join(parts[1:])
    steps = []
    for element in [*reversed(list(found[0].iterancestors())), found[0]][1:]:
        name = etree.QName(element).localname
        idShort = next((c.text for c in element
                        if etree.QName(c).localname == "idShort" and c.text), None)
        steps.append(f"{name} '{idShort}'" if idShort and element is not found[0]
                     else name)
    return " › ".join(steps)


def _xmlMessage(message: str) -> str:
    """The XML validator's messages in plain words."""
    message = message.rstrip(".")
    match = re.match(ELEMENT + r"\[facet 'pattern'\] The value '(?P<value>.*)' is not "
                               r"accepted by the pattern", message)
    if match:
        if match["name"] == "idShort":
            return f"'{match['value']}' {ID_SHORT_RULE}"
        return f"'{match['value']}' has a format that is not allowed"
    match = re.match(ELEMENT + r"\[facet 'enumeration'\] The value '(?P<value>.*)' is "
                               r"not an element of the set \{(?P<allowed>.*)\}",
                     message)
    if match:
        allowed = re.findall(r"'([^']*)'", match["allowed"])
        close = difflib.get_close_matches(match["value"], allowed, n=1, cutoff=0.4)
        hint = f", did you mean '{close[0]}'?" if close else \
            f"; allowed: {', '.join(allowed[:8])}{'…' if len(allowed) > 8 else ''}"
        return f"'{match['value']}' is not allowed{hint}"
    match = re.match(ELEMENT + r"\[facet 'minLength'\] The value has a length of "
                               r"'(?P<length>\d+)'; this underruns the allowed minimum "
                               r"length of '(?P<min>\d+)'", message)
    if match:
        return "must not be empty" if match["length"] == "0" \
            else f"too short: at least {match['min']} characters"
    match = re.match(ELEMENT + r"\[facet 'maxLength'\] .* maximum length of "
                               r"'(?P<max>\d+)'", message)
    if match:
        return f"too long: at most {match['max']} characters"
    match = re.match(ELEMENT + r"(?:This element is not expected|Missing child "
                               r"element\(s\))\. Expected is (?P<one>one of )?"
                               r"\( (?P<expected>.*) \)", message)
    if match:
        expected = [re.sub(r"^\{[^}]*\}", "", e.strip())
                    for e in match["expected"].split(",")]
        if not match["one"]:
            return f"'{expected[0]}' is missing"
        if "not expected" in message:
            return f"'{match['name']}' is not allowed here"
        return f"one of {', '.join(expected)} is missing"
    match = re.match(ELEMENT + r"Character content other than whitespace is not "
                               r"allowed", message)
    if match:
        return "has text where only elements are allowed"
    return re.sub(r"\{[^}]*\}", "", message)


def _checkAasx(file: Path, result: FileCheck) -> None:
    """Check the AAS parts of an AASX package (found via its relationships)."""
    with zipfile.ZipFile(file) as package:
        parts = aasSpecParts(package)
        if not parts:
            result.error = "No AAS part found in the package"
            return
        for part in parts:
            result.part = part
            result.problems += _checkPart(package, part)


def _checkPart(package: zipfile.ZipFile, part: str) -> List[FileProblem]:
    check = _checkJson if part.lower().endswith(".json") else _checkXml
    return check(package.read(part))


def partToRepair(package: zipfile.ZipFile, parts: List[str]) -> str:
    """The first AAS part with problems, else the last one."""
    for part in parts[:-1]:
        try:
            if _checkPart(package, part):
                return part
        except _OtherVersion:
            return part
    return parts[-1]


def aasSpecParts(package: zipfile.ZipFile) -> List[str]:
    parts = []
    for rels in (n for n in package.namelist() if n.endswith(".rels")):
        folder = posixpath.dirname(posixpath.dirname(rels))  # the source part's folder
        try:
            relations = etree.fromstring(package.read(rels))
        except etree.XMLSyntaxError:  # a broken rels part names no AAS part
            continue
        for relation in relations:
            if not relation.get("Type", "").endswith("/aas-spec"):
                continue
            target = relation.get("Target", "")
            target = target.lstrip("/") if target.startswith("/") \
                else posixpath.normpath(posixpath.join(folder, target))
            if target in package.namelist() and target not in parts:
                parts.append(target)
    return parts
