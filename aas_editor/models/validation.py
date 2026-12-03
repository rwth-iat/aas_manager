#  Copyright (C) 2026  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
"""Check whole files against the AAS 3.1 schema; problems per tree object.

Pure Python on the object model: safe in a worker thread.
"""
import json
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Tuple

from basyx.aas import model
from basyx.aas.adapter.json import AASToJsonEncoder

from aas_editor.utils.json_check import JsonPath, check, pathLabel

# JSON fields holding child elements, and the basyx attribute behind them
CHILD_FIELDS = {"submodelElements": "submodel_element", "statements": "statement",
                "annotations": "annotation", "inputVariables": "input_variable",
                "outputVariables": "output_variable",
                "inoutputVariables": "in_output_variable"}
OPERATION_VARIABLES = {"inputVariables", "outputVariables", "inoutputVariables"}
TREE_GROUPS = ("shells", "submodels", "concept_descriptions")  # file tree order


@dataclass
class ObjectProblems:
    objects: Tuple[object, ...]  # from the package down to the object
    problems: List[Tuple[JsonPath, str]] = field(default_factory=list)  # field, message


def validate(packs: Iterable, cancelled: Callable[[], bool] = lambda: False) \
        -> List[ObjectProblems]:
    """Schema problems of all AAS, submodels and concept descriptions, grouped
    by the tree object they are in, in tree order. Empty if cancelled."""
    found: Dict[Tuple[int, ...], ObjectProblems] = {}
    for pack in packs:
        for group in TREE_GROUPS:
            for identifiable in getattr(pack, group):
                if cancelled():
                    return []
                text = json.dumps(identifiable, cls=AASToJsonEncoder,
                                  ensure_ascii=False)
                for problem in check(text):
                    objects, rest = objectsAlong(identifiable, problem.path)
                    key = tuple(id(o) for o in (pack, *objects))
                    entry = found.setdefault(key, ObjectProblems((pack, *objects)))
                    entry.problems.append((rest, _relative(problem.message,
                                                           problem.path, rest)))
    return list(found.values())


def objectsAlong(identifiable: model.Identifiable,
                 path: JsonPath) -> Tuple[Tuple[object, ...], JsonPath]:
    """Tree objects a JSON path runs through, and the rest of the path inside
    the last one: ("submodelElements", 0, "value", 1, "idShort") gives
    (submodel, collection, element) and ("idShort",). Children are matched by
    their place in the list, which the JSON writer keeps."""
    objects = [identifiable]
    current, i = identifiable, 0
    while i + 1 < len(path) and isinstance(path[i + 1], int):
        name = path[i]
        if name in CHILD_FIELDS:
            children = getattr(current, CHILD_FIELDS[name], None)
        elif name == "value" and isinstance(current, (model.SubmodelElementCollection,
                                                      model.SubmodelElementList)):
            children = current.value
        else:
            break
        children = list(children or ())
        if path[i + 1] >= len(children):
            break
        current = children[path[i + 1]]
        objects.append(current)
        i += 2
        if name in OPERATION_VARIABLES and i < len(path) and path[i] == "value":
            i += 1  # JSON wraps operation variables: {"value": element}
    return tuple(objects), path[i:]


def _relative(message: str, path: JsonPath, rest: JsonPath) -> str:
    """Name the field from the object it is in, not from the submodel."""
    prefix = f"{pathLabel(path)}: "
    if path and message.startswith(prefix):
        inner = f"{pathLabel(rest)}: " if rest else ""
        return f"{inner}{message[len(prefix):]}"
    return message
