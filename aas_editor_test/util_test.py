#  Copyright (C) 2021  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/

import datetime
import decimal
import typing
from enum import Enum
from typing import List, Optional, Set, Type, Union, Dict, TypeVar
from unittest import TestCase

import basyx.aas as aas
import dateutil
from basyx.aas.model import ModelReference, Reference, Submodel, Referable

from aas_editor.utils.util_type import checkType, issubtype, isoftype


class TestUtilFuncs(TestCase):
    def test_isoftype_logs_no_errors_for_tuples_and_classes(self):
        # Tuples and plain classes are normal arguments, not errors to log
        with self.assertNoLogs(level="ERROR"):
            self.assertTrue(isoftype(1, (str, int)))
            self.assertFalse(isoftype(1.5, (str, int)))
            self.assertTrue(isoftype(1, int))
            self.assertFalse(isoftype("a", int))

    def test_issubtype(self):
        self.assertTrue(issubtype(int, int))
        self.assertTrue(issubtype(ModelReference, ModelReference))
        self.assertTrue(issubtype(ModelReference, Reference))
        self.assertTrue(issubtype(ModelReference, ModelReference[str]))
        self.assertTrue(issubtype(list, List[int]))
        self.assertTrue(issubtype(list, Optional[List[int]]))
        self.assertTrue(issubtype(Type, Type))
        self.assertTrue(issubtype(str, Type[str]))
        self.assertTrue(issubtype(str, Type[Union[int, float, str]]))
        self.assertTrue(issubtype(float, Union[int, float, str]))

        self.assertTrue(issubtype(int, (int, str)))
        self.assertTrue(issubtype(list, (set, List[int])))
        # The value of a Property: None or one of many types
        self.assertFalse(issubtype(Optional[Union[int, float, str]], typing.Iterable))
        self.assertTrue(issubtype(list, Optional[List[int]]))
        self.assertTrue(issubtype(str, typing.Type[typing.Union[
            dateutil.relativedelta.relativedelta, datetime.datetime, aas.model.datatypes.Date,
            datetime.time, aas.model.datatypes.GYearMonth, aas.model.datatypes.GYear,
            aas.model.datatypes.GMonthDay, aas.model.datatypes.GMonth, aas.model.datatypes.GDay,
            bool, aas.model.datatypes.Base64Binary, aas.model.datatypes.HexBinary,
            aas.model.datatypes.Float, float, decimal.Decimal, int, aas.model.datatypes.Long,
            aas.model.datatypes.Int, aas.model.datatypes.Short, aas.model.datatypes.Byte,
            aas.model.datatypes.NonPositiveInteger, aas.model.datatypes.NegativeInteger,
            aas.model.datatypes.NonNegativeInteger, aas.model.datatypes.PositiveInteger,
            aas.model.datatypes.UnsignedLong, aas.model.datatypes.UnsignedInt,
            aas.model.datatypes.UnsignedShort, aas.model.datatypes.UnsignedByte,
            aas.model.datatypes.AnyURI, str, aas.model.datatypes.NormalizedString]]))

        self.assertFalse(issubtype(list, Set[str]))
        self.assertFalse(issubtype(ModelReference, Submodel))
        self.assertFalse(issubtype(Submodel, ModelReference[str]))
        self.assertFalse(issubtype(Submodel, Union[int, float, str]))
        self.assertFalse(issubtype(str, Union))
        self.assertFalse(issubtype(str, Type))

        self.assertFalse(issubtype(int, (float, str)))

    def test_isoftype(self):
        self.assertTrue(isoftype(2, int))
        self.assertTrue(isoftype([1,2], List))
        self.assertTrue(isoftype([1,2], List[int]))
        self.assertTrue(isoftype({1:2}, Dict[int, str]))
        self.assertTrue(isoftype({1:2}, Dict))
        self.assertTrue(isoftype(str, Type[str]))
        self.assertTrue(isoftype(float, Type[Union[int, float, str]]))
        _RT = TypeVar('_RT', bound=Referable)
        self.assertTrue(isoftype(Submodel, _RT))

        self.assertFalse(isoftype("gfvds", Set[str]))
        self.assertFalse(isoftype({1,2}, Union[int, float, str]))
        self.assertFalse(isoftype("xsdgvfdv", Type[str]))
        self.assertFalse(isoftype(45.3, Type[Union[int, float, str]]))

    def test_model_reference_fits_only_references(self):
        key = aas.model.Key(aas.model.KeyTypes.SUBMODEL, "urn:x")
        ref = ModelReference((key,), Submodel)
        for hint in (Reference, ModelReference, ModelReference[Submodel],
                     Optional[Reference]):
            self.assertTrue(checkType(ref, hint), hint)
        for hint in (str, Optional[str], aas.model.MultiLanguageTextType,
                     typing.Tuple[Submodel], ModelReference[aas.model.Property]):
            self.assertFalse(checkType(ref, hint), hint)

    def test_checkType(self):
        Nonetype = type(None)
        test_cases = [
            ("dsgf", str),
            (None, Union[str, Nonetype]),
            ({2: 3}, Union[Dict[str, str], Nonetype]),
        ]
        for obj, typeHint in test_cases:
            print("Check", obj, typeHint)
            self.assertTrue(checkType(obj, typeHint))