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
import bisect
import difflib
import functools
import json
import re
from dataclasses import dataclass, field
from json.decoder import scanstring
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple, Union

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
    duplicates: List[Tuple[JsonPath, Span]] = field(
        default_factory=list
    )  # later key of a pair


@dataclass
class Fix:
    title: str
    start: int  # replace text[start:end] with replacement
    end: int
    replacement: str


@dataclass
class Problem:
    path: JsonPath
    message: str
    start: int
    end: int
    line: int  # 1-based
    fix: Optional[Fix] = None


@dataclass
class Completion:
    kind: str  # "key", "value" or "" (nothing to offer)
    items: List[str]
    start: int  # the typed part to replace: text[start:offset]


def locate(text: str) -> Located:
    """Parse JSON and remember where each key and value is.

    :raise json.JSONDecodeError for invalid JSON, also NaN and Infinity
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
        number = NUMBER.match(text, pos)
        if number is None:  # NaN, Infinity: Python reads them, JSON has none
            raise json.JSONDecodeError("Expecting value", text, pos)
        end = number.end()
    located.values[path] = (pos, end)
    return end


def _object(text: str, pos: int, path: JsonPath, located: Located) -> int:
    pos = WHITESPACE.match(text, pos + 1).end()
    while text[pos] != "}":
        key, keyEnd = scanstring(text, pos + 1)
        if (*path, key) in located.keys:  # JSON readers keep only the last one
            located.duplicates.append(((*path, key), (pos, keyEnd)))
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
    def walk(node: Any) -> None:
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
    if not isinstance(modelType, str) or modelType not in _definitions():
        span = located.values.get(("modelType",), located.values[()])
        message = f"Unknown modelType '{modelType}'" if modelType \
            else "'modelType' is required"
        return [_problem(text, ("modelType",), message, span)]
    return _problemsOf(text, located, _validator(modelType), modelType)


def checkEnvironment(text: str) -> List[Problem]:
    """Problems of a whole AAS JSON file (environment), in text order."""
    try:
        located = locate(text)
    except json.JSONDecodeError as e:
        return [Problem((), f"Invalid JSON: {e.msg}", e.pos, e.pos + 1, e.lineno)]
    return _problemsOf(text, located, _validator("Environment"), "Environment")


def _problemsOf(text: str, located: Located, validator: Draft201909Validator,
                rootType: str) -> List[Problem]:
    problems: Dict[Tuple[JsonPath, str], Problem] = {}
    for error in validator.iter_errors(located.data):
        for leaf in _leafErrors(error):
            if leaf.validator == "pattern" and leaf.instance == "":
                continue  # empty: reported once, by its minimum length
            path = tuple(leaf.absolute_path)
            message = _message(leaf, path)
            span = located.values.get(path, located.values[()])
            if leaf.validator == "required":
                span = (span[0], span[0] + 1)  # the object's opening brace
            problem = _problem(text, path, message, span)
            problem.fix = _fixFor(leaf, path, text, located, rootType)
            problems.setdefault((path, message), problem)
    for path, span in located.duplicates:
        message = f"{path[-1]}: given twice, only the last value is kept"
        problems.setdefault(
            (path, f"{message}{span[0]}"), _problem(text, path, message, span)
        )
    for path, name, objType in _unknownFields(located.data, ()):
        message = f"{name}: not a field of {objType}, it would be dropped"
        span = located.keys[(*path, name)]
        problem = _problem(text, (*path, name), message, span)
        problem.fix = _renameFix(name, objType, span)
        problems.setdefault(((*path, name), message), problem)
    return sorted(problems.values(), key=lambda p: p.start)


def _unknownFields(data: Any, path: JsonPath) -> Iterator[Tuple[JsonPath, str, str]]:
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
    line = bisect.bisect_left(_newlines(text), span[0]) + 1
    return Problem(path, message, span[0], span[1], line)


@functools.lru_cache(maxsize=1)
def _newlines(text: str) -> List[int]:
    """Once per text: counting per problem is slow for many problems in big files"""
    return [match.start() for match in re.finditer("\n", text)]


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
    if not isinstance(modelType, str) or modelType not in _definitions():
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


def _get(data: Any, path: JsonPath) -> Any:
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


# Schema along a path

def _refName(schema: dict, modelType: Optional[str]) -> Optional[str]:
    """Definition of an object schema; for a choice, the object's modelType."""
    ref = schema.get("$ref", "")
    if not ref:
        return None
    name = ref.rsplit("/", 1)[-1]
    if name.endswith("_choice"):
        return modelType if modelType in _choiceTypes(name) else None
    return name


def _choiceTypes(choice: str) -> List[str]:
    return _choices().get(choice, [])


@functools.lru_cache(maxsize=None)
def _choices() -> Dict[str, List[str]]:
    """Types of each choice, e.g. SubmodelElement_choice: Property, Range...
    From the file: the loaded schema has them as a modelType dispatch."""
    raw = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))["definitions"]
    return {name: [ref["$ref"].rsplit("/", 1)[-1] for ref in d["oneOf"]]
            for name, d in raw.items() if name.endswith("_choice")}


def _schemaAt(rootType: str, path: JsonPath,
              modelTypes: Dict[JsonPath, str]) -> Tuple[dict, Optional[str]]:
    """Schema of the value at path and, for an object, its definition name."""
    schema: dict = {"$ref": f"#/definitions/{rootType}"}
    for i, part in enumerate(path):
        if isinstance(part, int):
            schema = schema.get("items", {})
            continue
        name = _refName(schema, modelTypes.get(path[:i]))
        if name is None or name not in _definitions():
            return {}, None
        schema = _properties(name)[0].get(part, {})
    return schema, _refName(schema, modelTypes.get(path))


def _choiceAt(rootType: str, path: JsonPath,
              modelTypes: Dict[JsonPath, str]) -> Optional[str]:
    """The choice (e.g. any submodel element) an object at path is one of."""
    schema, _ = _schemaAt(rootType, path, modelTypes)
    name = schema.get("$ref", "").rsplit("/", 1)[-1]
    return name if name.endswith("_choice") else None


def _enum(schema: dict) -> List[str]:
    while "$ref" in schema:
        schema = _definitions().get(schema["$ref"].rsplit("/", 1)[-1], {})
    if "enum" in schema:
        return list(schema["enum"])
    return [schema["const"]] if "const" in schema else []


# Completion

@dataclass
class _Frame:
    kind: str  # "obj" or "arr"
    start: int
    key: Optional[str] = None
    index: int = 0
    expect: str = "key"  # obj: key, colon, value, comma; arr: value, comma


def completions(text: str, offset: int, rootType: str) -> Completion:
    """What may be typed at offset: field names or listed values.
    Works on half-written JSON: only the text before offset is parsed."""
    frames, stringStart = _scan(text, offset)
    nothing = Completion("", [], offset)
    if not frames:
        return nothing
    frame = frames[-1]
    path = tuple(f.key if f.kind == "obj" else f.index for f in frames[:-1])
    modelTypes = {}
    for depth, f in enumerate(frames):
        if f.kind == "obj":
            prefixPath = tuple(g.key if g.kind == "obj" else g.index
                               for g in frames[:depth])
            found = _objectFields(text, f.start).get("modelType")
            if found:
                modelTypes[prefixPath] = found
    start = stringStart if stringStart is not None else offset
    typed = text[stringStart + 1:offset] if stringStart is not None else ""
    if frame.kind == "obj" and frame.expect == "key":
        _, name = _schemaAt(rootType, path, modelTypes)
        if name is None:
            return nothing
        properties, required = _properties(name)
        present = set(_objectFields(text, frame.start))
        names = [n for n in properties if n not in present]
        names = sorted(names, key=lambda n: n not in required)  # stable: schema order
        return Completion("key", _matching(names, typed), start)
    if frame.expect != "value":
        return nothing
    valuePath = (*path, frame.key) if frame.kind == "obj" else (*path, frame.index)
    if frame.kind == "obj" and frame.key == "modelType":
        choice = _choiceAt(rootType, path, modelTypes)
        if choice:
            return Completion("value", _matching(_choiceTypes(choice), typed), start)
    schema, _ = _schemaAt(rootType, valuePath, modelTypes)
    return Completion("value", _matching(_enum(schema), typed), start)


def _matching(names: List[str], typed: str) -> List[str]:
    """Names starting with the typed text first, then containing it."""
    typed = typed.lower()
    first = [n for n in names if n.lower().startswith(typed)]
    return first + [n for n in names if typed in n.lower() and n not in first]


def _scan(text: str, offset: int) -> Tuple[List[_Frame], Optional[int]]:
    """Containers open at offset; and the start of the string offset is in."""
    frames: List[_Frame] = []
    i = 0
    while i < offset:
        char = text[i]
        if char == '"':
            end = _stringEnd(text, i)
            if end is None or end > offset:  # the cursor is in this string
                return frames, i
            if frames:
                frame = frames[-1]
                if frame.kind == "obj" and frame.expect == "key":
                    frame.key, frame.expect = _stringValue(text[i:end]), "colon"
                else:
                    frame.expect = "comma"
            i = end
            continue
        if char in "{[":
            frames.append(_Frame("obj" if char == "{" else "arr", i,
                                 expect="key" if char == "{" else "value"))
        elif char in "}]":
            if frames:
                frames.pop()
            if frames:
                frames[-1].expect = "comma"
        elif char == ":" and frames:
            frames[-1].expect = "value"
        elif char == "," and frames:
            frame = frames[-1]
            if frame.kind == "obj":
                frame.expect = "key"
            else:
                frame.index += 1
                frame.expect = "value"
        elif not char.isspace() and frames:  # number, true, false, null
            match = re.compile(r"[^\s,}\]]+").match(text, i)
            i = min(match.end(), offset)
            frames[-1].expect = "comma"
            continue
        i += 1
    return frames, None


def _stringEnd(text: str, start: int) -> Optional[int]:
    i = start + 1
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == '"':
            return i + 1
        if text[i] == "\n":
            return None  # unterminated on this line
        i += 1
    return None


def _stringValue(literal: str) -> Optional[str]:
    """None for a half-written string, e.g. with a wrong escape."""
    try:
        return json.loads(literal)
    except ValueError:
        return None


def _objectFields(text: str, start: int) -> Dict[str, Optional[str]]:
    """Field names of the object starting at start; string values kept."""
    fields: Dict[str, Optional[str]] = {}
    depth, i, key, expectKey = 0, start, None, False
    while i < len(text):
        char = text[i]
        if char == '"':
            end = _stringEnd(text, i)
            if end is None:
                break
            if depth == 1:
                value = _stringValue(text[i:end])
                if expectKey:
                    key, expectKey = value, False
                    fields[key] = None
                elif key is not None:
                    fields[key] = value
            i = end
            continue
        if char in "{[":
            depth += 1
            if depth == 1:
                expectKey = True
        elif char in "}]":
            depth -= 1
            if depth == 0:
                break
        elif char == "," and depth == 1:
            expectKey, key = True, None
        i += 1
    return fields


# Fixes

def _fixFor(error: ValidationError, path: JsonPath, text: str, located: Located,
            rootType: str) -> Optional[Fix]:
    if error.validator == "required":
        return _insertFix(error, path, text, located, rootType)
    if error.validator == "enum" and path in located.values:
        close = difflib.get_close_matches(str(error.instance), error.validator_value,
                                          n=1, cutoff=0.4)
        if close:
            start, end = located.values[path]
            return Fix(f"Change to '{close[0]}'", start, end, json.dumps(close[0]))
    if error.validator == "pattern" and path and path[-1] == "idShort" \
            and isinstance(error.instance, str) and path in located.values:
        idShort = re.sub(r"[^a-zA-Z0-9_-]", "_", error.instance).rstrip("-") or "x"
        idShort = idShort if idShort[0].isalpha() else f"x{idShort}"
        start, end = located.values[path]
        return Fix(f"Change to '{idShort}'", start, end, json.dumps(idShort))
    return None


def _insertFix(error: ValidationError, path: JsonPath, text: str, located: Located,
               rootType: str) -> Optional[Fix]:
    missing = re.match(r"'(.+?)' is a required property", error.message)
    if not missing or path not in located.values:
        return None
    name = missing.group(1)
    modelTypes = {p: d["modelType"] for p, d in _objectsWithModelType(located.data, ())}
    _, objType = _schemaAt(rootType, path, modelTypes)
    if objType is None:
        return None
    value = _default(_properties(objType)[0].get(name, {}))
    children = [span for key, span in located.keys.items()
                if key[:-1] == path and len(key) == len(path) + 1]
    field = f'"{name}": {json.dumps(value, ensure_ascii=False)}'
    if not children:
        start = located.values[path][0] + 1
        return Fix(f"Add '{name}'", start, start, field)
    first = min(start for start, _ in children)
    lineStart = text.rfind("\n", 0, first) + 1
    indent = text[lineStart:first]
    separator = f",\n{indent}" if not indent.strip() and lineStart else ", "
    return Fix(f"Add '{name}'", first, first, f"{field}{separator}")


def _objectsWithModelType(data: Any,
                          path: JsonPath) -> Iterator[Tuple[JsonPath, dict]]:
    if isinstance(data, dict):
        if isinstance(data.get("modelType"), str):
            yield path, data
        for key, value in data.items():
            yield from _objectsWithModelType(value, (*path, key))
    elif isinstance(data, list):
        for index, value in enumerate(data):
            yield from _objectsWithModelType(value, (*path, index))


def _default(schema: dict) -> Any:
    """An empty or typical value for a newly added field."""
    values = _enum(schema)
    if values:
        return "xs:string" if "xs:string" in values else values[0]
    while "$ref" in schema:
        schema = _definitions().get(schema["$ref"].rsplit("/", 1)[-1], {})
        if "properties" in schema or "allOf" in schema and \
                any("properties" in part for part in schema["allOf"]):
            return {}
    if schema.get("type") == "array":
        return []
    return ""


def _renameFix(name: str, objType: str, span: Span) -> Optional[Fix]:
    known = list(_properties(objType)[0])
    byLower = {n.lower(): n for n in known}
    close = byLower.get(name.lower()) or next(
        iter(difflib.get_close_matches(name, known, n=1, cutoff=0.7)), None)
    if close is None:
        return None
    return Fix(f"Rename to '{close}'", span[0], span[1], json.dumps(close))


# Rules for text fields of the edit dialog

@dataclass
class FieldRule:
    description: str
    minLength: int
    maxLength: Optional[int]
    patterns: List[str]

    def check(self, text: str) -> Optional[str]:
        """What is wrong with the text, or None."""
        if len(text) < self.minLength:
            return "must not be empty"
        if self.maxLength is not None and len(text) > self.maxLength:
            return f"at most {self.maxLength} characters"
        for pattern in self.patterns:
            if not re.search(pattern, text):
                if pattern == ID_SHORT:
                    return ID_SHORT_RULE
                if pattern == XML_CHARS:
                    return "contains a character that is not allowed"
                return "has a format that is not allowed"
        return None


@functools.lru_cache(maxsize=None)
def fieldRule(definition: str, param: str) -> Optional[FieldRule]:
    """Schema rule of a text field, by class and init parameter (id_short)."""
    if definition not in _definitions():
        return None
    name = re.sub(r"_([a-z])", lambda m: m.group(1).upper(), param.strip("_"))
    schema = _properties(definition)[0].get(name)
    if schema is None:
        return None
    constraints = {"type": None, "minLength": 0, "maxLength": None, "patterns": []}

    def collect(part: dict) -> bool:
        """False for fields that are not free text (lists, objects)."""
        if "enum" in part or "const" in part or "properties" in part:
            return False
        if "$ref" in part:
            if not collect(_definitions()[part["$ref"].rsplit("/", 1)[-1]]):
                return False
        constraints["type"] = part.get("type", constraints["type"])
        constraints["minLength"] = max(constraints["minLength"],
                                       part.get("minLength", 0))
        if "maxLength" in part:
            constraints["maxLength"] = part["maxLength"]
        if "pattern" in part:
            constraints["patterns"].append(part["pattern"])
        return all(collect(p) for p in part.get("allOf", []))

    if not collect(schema) or constraints["type"] != "string":
        return None
    patterns = constraints["patterns"]
    if ID_SHORT in patterns:
        description = f"Format: {ID_SHORT_RULE}"
    elif constraints["maxLength"]:
        description = f"{constraints['minLength']} to {constraints['maxLength']} " \
                      f"characters"
    else:
        description = ""
    return FieldRule(description, constraints["minLength"], constraints["maxLength"],
                     patterns)
