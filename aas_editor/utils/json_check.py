#  Copyright (C) 2026  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
"""Check the JSON of one AAS object against the AAS 3.1 JSON schema, with
problems located in the text; also the field at a text position and its help."""
import functools
import json
import re
from dataclasses import dataclass, field
from json.decoder import scanstring
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Set, Tuple, Union

from jsonschema import Draft201909Validator
from jsonschema.exceptions import ValidationError

SCHEMA_FILE = Path(__file__).parent.parent / "schemas" / "aas-3.1.json"
JsonPath = Tuple[Union[str, int], ...]
Span = Tuple[int, int]  # character offsets, end exclusive
NUMBER = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][-+]?\d+)?")
WHITESPACE = re.compile(r"[ \t\n\r]*")
ID_SHORT_RULE = "must start with a letter and contain only letters, digits, _ and -, " \
                "not ending with -"


@dataclass
class Located:
    data: object
    values: Dict[JsonPath, Span] = field(default_factory=dict)
    keys: Dict[JsonPath, Span] = field(default_factory=dict)  # the key of the value


@dataclass
class Problem:
    path: JsonPath
    message: str
    start: int
    end: int
    line: int  # 1-based


def locate(text: str) -> Located:
    """Parse JSON and remember where each key and value is.

    :raise json.JSONDecodeError for invalid JSON
    """
    located = Located(json.loads(text))
    _value(text, WHITESPACE.match(text, 0).end(), (), located)
    located.values[()] = (0, len(text))  # the whole text belongs to the object
    return located


def _value(text: str, pos: int, path: JsonPath, located: Located) -> int:
    """Parse the value at pos (valid JSON); return the position after it."""
    char = text[pos]
    if char == "{":
        end = _object(text, pos, path, located)
    elif char == "[":
        end = _array(text, pos, path, located)
    elif char == '"':
        end = scanstring(text, pos + 1)[1]
    elif char in "tfn":
        end = pos + (4 if char in "tn" else 5)
    else:
        end = NUMBER.match(text, pos).end()
    located.values[path] = (pos, end)
    return end


def _object(text: str, pos: int, path: JsonPath, located: Located) -> int:
    pos = WHITESPACE.match(text, pos + 1).end()
    while text[pos] != "}":
        key, keyEnd = scanstring(text, pos + 1)
        located.keys[(*path, key)] = (pos, keyEnd)
        pos = WHITESPACE.match(text, keyEnd).end() + 1  # the ":"
        pos = WHITESPACE.match(text, pos).end()
        pos = WHITESPACE.match(text, _value(text, pos, (*path, key), located)).end()
        if text[pos] == ",":
            pos = WHITESPACE.match(text, pos + 1).end()
    return pos + 1


def _array(text: str, pos: int, path: JsonPath, located: Located) -> int:
    pos = WHITESPACE.match(text, pos + 1).end()
    index = 0
    while text[pos] != "]":
        pos = WHITESPACE.match(text, _value(text, pos, (*path, index), located)).end()
        index += 1
        if text[pos] == ",":
            pos = WHITESPACE.match(text, pos + 1).end()
    return pos + 1


# Schema

# The schema's rule for valid XML characters, written for UTF-16 code units:
# Python's re takes ages on it. Same rule over Python's code points:
XML_CHARS_UTF16 = "^([\\x09\\x0a\\x0d\\x20-\\ud7ff\\ue000-\\ufffd]|" \
                  "\\ud800[\\udc00-\\udfff]|" \
                  "[\\ud801-\\udbfe][\\udc00-\\udfff]|\\udbff[\\udc00-\\udfff])*$"
XML_CHARS = "^[\\x09\\x0a\\x0d\\x20-\\ud7ff\\ue000-\\ufffd\\U00010000-\\U0010ffff]*$"
# The schema's idShort rule needs 2 characters; IDTA templates use X, Y, Z and
# basyx accepts them: allow one letter
ID_SHORT_SCHEMA = "^[a-zA-Z][a-zA-Z0-9_-]*[a-zA-Z0-9_]+$"
ID_SHORT = "^[a-zA-Z]([a-zA-Z0-9_-]*[a-zA-Z0-9_])?$"


@functools.lru_cache(maxsize=None)
def _schema() -> dict:
    """The AAS schema in a form that checks fast: same rules, see _fast()."""
    return _fast(json.loads(SCHEMA_FILE.read_text(encoding="utf-8")))


def _fast(schema: dict) -> dict:
    """oneOf over types (e.g. any submodel element) checks an object against
    every type, recursively: dispatch on its modelType instead. And the XML
    character pattern gets its code point form."""
    def walk(node):
        if isinstance(node, dict):
            if node.get("pattern") == XML_CHARS_UTF16:
                node["pattern"] = XML_CHARS
            elif node.get("pattern") == ID_SHORT_SCHEMA:
                node["pattern"] = ID_SHORT
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(schema)
    for name, definition in schema["definitions"].items():
        if name.endswith("_choice"):
            types = [ref["$ref"].rsplit("/", 1)[-1] for ref in definition["oneOf"]]
            schema["definitions"][name] = {"allOf": [
                {"required": ["modelType"],
                 "properties": {"modelType": {"enum": types}}},
                *({"if": {"properties": {"modelType": {"const": t}},
                          "required": ["modelType"]},
                   "then": {"$ref": f"#/definitions/{t}"}} for t in types)]}
    return schema


def _definitions() -> dict:
    return _schema()["definitions"]


@functools.lru_cache(maxsize=None)
def _validator(modelType: str) -> Draft201909Validator:
    return Draft201909Validator({"$ref": f"#/definitions/{modelType}",
                                 "definitions": _definitions()})


def check(text: str) -> List[Problem]:
    """Problems of the JSON of one AAS object (with modelType), in text order."""
    try:
        located = locate(text)
    except json.JSONDecodeError as e:
        return [Problem((), f"Invalid JSON: {e.msg}", e.pos, e.pos + 1, e.lineno)]
    data = located.data
    modelType = data.get("modelType") if isinstance(data, dict) else None
    if modelType not in _definitions() or not isinstance(modelType, str):
        span = located.values.get(("modelType",), located.values[()])
        message = f"Unknown modelType '{modelType}'" if modelType \
            else "'modelType' is required"
        return [_problem(text, ("modelType",), message, span)]
    problems: Dict[Tuple[JsonPath, str], Problem] = {}
    for error in _validator(modelType).iter_errors(data):
        for leaf in _leafErrors(error):
            path = tuple(leaf.absolute_path)
            message = _message(leaf, path)
            span = located.values.get(path, located.values[()])
            if leaf.validator == "required":
                span = (span[0], span[0] + 1)  # the object's opening brace
            problems.setdefault((path, message), _problem(text, path, message, span))
    for path, name, modelType in _unknownFields(data, ()):
        message = f"{name}: not a field of {modelType}, it would be dropped"
        span = located.keys[(*path, name)]
        problems.setdefault(((*path, name), message),
                            _problem(text, (*path, name), message, span))
    return sorted(problems.values(), key=lambda p: p.start)


def _unknownFields(data, path: JsonPath) -> Iterator[Tuple[JsonPath, str, str]]:
    """Fields the schema does not know, in objects with a known modelType."""
    if isinstance(data, dict):
        modelType = data.get("modelType")
        if isinstance(modelType, str) and modelType in _definitions():
            known = _properties(modelType)[0]
            for name in data:
                if name not in known:
                    yield path, name, modelType
        for name, value in data.items():
            yield from _unknownFields(value, (*path, name))
    elif isinstance(data, list):
        for index, value in enumerate(data):
            yield from _unknownFields(value, (*path, index))


def _problem(text: str, path: JsonPath, message: str, span: Span) -> Problem:
    return Problem(path, message, span[0], span[1], text.count("\n", 0, span[0]) + 1)


def _leafErrors(error: ValidationError) -> Iterator[ValidationError]:
    """For oneOf (e.g. any submodel element): the errors of the branch of the
    object's own modelType, not "is not valid under any of the given schemas"."""
    if error.validator in ("oneOf", "anyOf") and error.context:
        modelType = error.instance.get("modelType") \
            if isinstance(error.instance, dict) else None
        branch = next((i for i, s in enumerate(error.validator_value)
                       if str(s.get("$ref", "")).endswith(f"/{modelType}")), None)
        branchErrors = [e for e in error.context if e.relative_schema_path
                        and e.relative_schema_path[0] == branch]
        if branchErrors:
            for e in branchErrors:
                yield from _leafErrors(e)
            return
    yield error


def _message(error: ValidationError, path: JsonPath) -> str:
    label = pathLabel(path)
    value = error.instance
    if error.validator == "required":
        missing = re.match(r"'(.+?)' is a required property", error.message)
        return f"'{missing.group(1) if missing else error.message}' is required"
    if error.validator == "enum":
        return f"{label}: {value!r} is not one of {', '.join(error.validator_value)}"
    if error.validator == "const":
        return f"{label}: must be {error.validator_value!r}"
    if error.validator == "pattern":
        if path and path[-1] == "idShort":
            return f"{label}: {value!r} {ID_SHORT_RULE}"
        return f"{label}: {value!r} has a format that is not allowed"
    if error.validator == "type":
        return f"{label}: must be of type {error.validator_value}"
    if error.validator in ("minLength", "minItems"):
        return f"{label}: must not be empty"
    if error.validator == "maxLength":
        return f"{label}: at most {error.validator_value} characters"
    return f"{label}: {error.message}"[:300]


# Cursor and hover

def pathAt(located: Located, offset: int) -> JsonPath:
    """Path of the innermost key or value at the text offset."""
    best, bestLength = (), None
    for spans in (located.values, located.keys):
        for path, (start, end) in spans.items():
            shorter = bestLength is None or end - start < bestLength
            if start <= offset < end and shorter:
                best, bestLength = path, end - start
    return best


def pathLabel(path: JsonPath) -> str:
    """'submodelElements[3] › value › [0] › idShort'"""
    label = ""
    for part in path:
        if isinstance(part, int):
            label = f"{label}[{part}]"
        else:
            label = f"{label} › {part}" if label else part
    return label


def fieldInfo(located: Located, path: JsonPath) -> str:
    """Help for the field at path: required or not, docs, allowed values."""
    if not path or not isinstance(path[-1], str):
        return pathLabel(path)
    name = path[-1]
    parent = _get(located.data, path[:-1])
    modelType = parent.get("modelType") if isinstance(parent, dict) else None
    if modelType not in _definitions():
        return name
    properties, required = _properties(modelType)
    lines = [f"{name} ({'required' if name in required else 'optional'})"]
    doc = _basyxDoc(modelType, name)
    if doc:
        lines.append(doc)
    allowed = _allowed(properties.get(name, {}))
    if allowed:
        lines.append(allowed)
    return "\n".join(lines)


def _get(data, path: JsonPath):
    for part in path:
        try:
            data = data[part]
        except (KeyError, IndexError, TypeError):
            return None
    return data


@functools.lru_cache(maxsize=None)
def _properties(definition: str) -> Tuple[Dict[str, dict], Set[str]]:
    """Properties and required names of a definition, with inherited ones."""
    properties, required = {}, set()

    def collect(schema: dict) -> None:
        if "$ref" in schema:
            name = schema["$ref"].rsplit("/", 1)[-1]
            inherited = _properties(name)
            properties.update(inherited[0])
            required.update(inherited[1])
        for part in schema.get("allOf", []):
            collect(part)
        properties.update(schema.get("properties", {}))
        required.update(schema.get("required", []))

    collect(_definitions()[definition])
    return properties, required


def _allowed(schema: dict) -> str:
    """Allowed values or format of a property schema, as one line."""
    while "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        schema = _definitions()[name]
        if "enum" not in schema and "const" not in schema and "allOf" in schema:
            return f"Type: {name}"
    if "enum" in schema:
        return f"Allowed values: {', '.join(schema['enum'])}"
    if "const" in schema:
        return f"Must be: {schema['const']}"
    if schema.get("type") == "array":
        items = schema.get("items", {}).get("$ref", "").rsplit("/", 1)[-1]
        return f"List of {items}" if items else "List"
    patterns = [p for p in schema.get("allOf", []) if "pattern" in p]
    if len(patterns) > 1:  # idShort: the second pattern is the naming rule
        return f"Format: {ID_SHORT_RULE}"
    return ""


def _basyxDoc(modelType: str, name: str) -> Optional[str]:
    """The field's doc from the basyx class, as the Detail tab shows it."""
    from basyx.aas import model

    from aas_editor.utils.util import getAttrDoc

    cls = getattr(model, modelType, None)
    if cls is None:
        return None
    attr = re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()
    for candidate in (attr, attr.removesuffix("s")):
        doc = getAttrDoc(candidate, cls)
        if doc:
            return doc
    return None
