#  Copyright (C) 2022  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
import functools
from typing import NamedTuple, Any


class DictItem(NamedTuple):
    key: Any
    value: Any

    def __str__(self):
        return self.__repr__()

    def __repr__(self):
        return f"{self.key}: {self.value}"


@functools.cache
def typedDictItem(keyType: type, valueType: type) -> type:
    """DictItem whose fields have types, e.g. str for language strings.

    A subclass per type pair: changing DictItem's own annotations would
    leak into every other dict and into cached signatures."""
    def __new__(cls, key: keyType, value: valueType) -> DictItem:
        return DictItem.__new__(cls, key, value)
    return type("DictItem", (DictItem,), {"__new__": __new__, "__slots__": ()})
