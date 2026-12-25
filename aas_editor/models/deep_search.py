#  Copyright (C) 2026  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
"""Search in all fields of all objects of opened files.

Objects are the rows of the file tree; fields are the rows of the detail tab,
with the same names. Pure Python on the object model: safe in a worker thread.
"""
import functools
import re
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from typing import Callable, Iterable, Iterator, List, Optional, Tuple

from basyx.aas.adapter.aasx import DictSupplementaryFileContainer
from basyx.aas.model import Referable

from aas_editor import settings
from aas_editor.additional.classes import DictItem
from aas_editor.package import StoredFile
from aas_editor.settings import DICT_TYPES
from aas_editor.utils.util import getAttrs4detailInfo, isSimpleIterableType
from aas_editor.utils.util_classes import ClassesInfo
from aas_editor.utils.util_type import getTypeName, isIterable

DEFAULT_LIMIT = 10_000
FieldPath = Tuple[str, ...]
# Per class: the type checks are slow and run for every field
_isSimpleIterableClass = functools.lru_cache(maxsize=None)(isSimpleIterableType)


@dataclass
class FieldHit:
    field: FieldPath  # detail tab row names from the object down
    text: str
    spans: List[Tuple[int, int]]  # match positions in text


@dataclass
class ObjectHits:
    objects: Tuple[object, ...]  # from the package down to the found object
    fields: List[FieldHit] = field(default_factory=list)


@dataclass
class SearchResult:
    objects: List[ObjectHits] = field(default_factory=list)
    truncated: bool = False  # stopped at the limit

    @property
    def count(self) -> int:
        return sum(len(objHits.fields) for objHits in self.objects)


def deepSearch(packs: Iterable[object], pattern: str, *, matchCase: bool = False,
               wholeWord: bool = False, regExp: bool = False, fields: str = "",
               limit: int = DEFAULT_LIMIT,
               cancelled: Callable[[], bool] = lambda: False) -> SearchResult:
    """:raise ValueError if pattern is not a valid regular expression"""
    result = SearchResult()
    count = 0
    if not pattern:
        return result
    regex = _regex(pattern, matchCase, wholeWord, regExp)
    include = [f.strip().lower() for f in fields.split(",") if f.strip()]
    for pack in packs:
        for objects in _treeObjects(pack, ()):
            if cancelled():
                return result
            hits = ObjectHits(objects)
            for path, text in _fields(objects[-1], (), frozenset()):
                if include and not any(fnmatchcase(path[0].lower(), f)
                                       for f in include):
                    continue
                spans = [m.span() for m in regex.finditer(text) if m.end() > m.start()]
                if not spans:
                    continue
                if count == limit:
                    result.truncated = True
                    if hits.fields:
                        result.objects.append(hits)
                    return result
                hits.fields.append(FieldHit(path, text, spans))
                count += 1
            if hits.fields:
                result.objects.append(hits)
    return result


def _regex(pattern: str, matchCase: bool, wholeWord: bool, regExp: bool) -> re.Pattern:
    if not regExp:
        pattern = re.escape(pattern)
    if wholeWord:
        # Not \b: after "%" or "+" it asks for a letter to follow
        pattern = rf"(?<!\w)(?:{pattern})(?!\w)"
    try:
        return re.compile(pattern, 0 if matchCase else re.IGNORECASE)
    except re.error as e:
        raise ValueError(f"Invalid regular expression: {e}") from e


def isGroupRow(obj: object) -> bool:
    """Tree rows that only group objects: shells, submodels, files..."""
    return not isinstance(obj, (Referable, StoredFile)) \
        and not ClassesInfo.hasPackViewAttrs(type(obj))


def _treeChildren(obj: object) -> list:
    """Children as the file tree shows them (see PackTreeViewItem.populate)."""
    if ClassesInfo.hasPackViewAttrs(type(obj)):
        return [getattr(obj, attr) for attr in ClassesInfo.packViewAttrs(type(obj))]
    if isinstance(obj, DictSupplementaryFileContainer):
        return [StoredFile(name, obj) for name in obj]
    if isIterable(obj):
        return list(obj)
    return []


def _treeObjects(obj: object,
                 objects: Tuple[object, ...]) -> Iterator[Tuple[object, ...]]:
    """Paths to all searchable tree objects, pre-order; groups are skipped."""
    if not isGroupRow(obj):
        objects = (*objects, obj)
        yield objects
    for child in _treeChildren(obj):
        yield from _treeObjects(child, objects)


def _fields(value: object, path: FieldPath,
            above: frozenset) -> Iterator[Tuple[FieldPath, str]]:
    """Leaf texts as the detail tab shows them (see DetailedInfoItem.populate).

    above: ids of the values around this one, to stop at a cycle."""
    if value is None or isinstance(value, (bytes, bytearray)):
        return
    if isinstance(value, settings.TYPES_WITH_INSTANCES_NOT_TO_POPULATE) \
            or type(value) in settings.TYPES_NOT_TO_POPULATE:
        if path and not isinstance(value, settings.TYPES_NOT_TO_POPULATE):
            yield path, str(value)
        return
    if path and isinstance(value, Referable):
        return  # a child object: searched as its own tree object
    if id(value) in above:
        return
    above |= {id(value)}
    if isinstance(value, DICT_TYPES):
        for i, key in enumerate(value):
            yield from _fields(DictItem(key, value[key]),
                               (*path, f"{getTypeName(DictItem)} {i}"), above)
    elif _isSimpleIterableClass(type(value)):
        for i, item in enumerate(value):
            name = f"{getTypeName(item.__class__)} {i}"
            yield from _fields(item, (*path, name), above)
    else:
        for attr in getAttrs4detailInfo(value):
            yield from _fields(getattr(value, attr), (*path, attr), above)
