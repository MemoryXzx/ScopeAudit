"""Preserve acceptance predicates while translating supported source idioms."""

import ast

import pytest

from scopeaudit.check_forms import equivalent, normalized, unittest_methods


def stmt(text):
    return ast.parse(text).body[0]


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("self.assertEqual(total, 3)", "assert total == 3"),
        ("self.assertNotEqual(first=3, second=a, msg='bad')", "assert a != 3"),
        ("self.assertIsNone(x)", "assert None is x"),
        ("self.assertIsNotNone(obj=row.id)", "assert not (row.id is None)"),
        ("self.assertTrue(is_ready())", "assert is_ready()"),
        ("self.assertFalse(response.frozen)", "assert not response.frozen"),
        ("self.assertIs(x, True)", "assert x is True"),
        ("self.assertIsNot(a, b)", "assert not (a is b)"),
        ("self.assertFalse(obj is None)", "assert obj is not None"),
        ("self.assertIn(item, order)", "assert not (item not in order)"),
        ("self.assertNotIn('key', record)", "assert not ('key' in record)"),
        ("self.assertFalse(needle in haystack)", "assert needle not in haystack"),
        ("self.assertGreater(x, 5)", "assert 5 < x"),
        ("self.assertGreaterEqual(-3, quantity)", "assert quantity <= -3"),
        ("self.assertLess(a=x, b=limit)", "assert x < limit"),
        ("self.assertLessEqual(x, y, 'overflow')", "assert x <= y, 'bound'"),
        ("self.assertTrue(1 <= score <= 3)", "assert 1 <= score <= 3"),
        ("self.failUnlessEqual(value, 1)", "assert value == 1"),
        ("self.assertEquals(a[0], 1)", "self.assertEqual(a[0], 1)"),
    ],
)
def test_equivalent_forms_are_symmetric(before, after):
    a, b = stmt(before), stmt(after)
    assert equivalent(a, b) and equivalent(b, a)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("self.assertEqual(value, True)", "assert value"),
        ("self.assertIs(value, True)", "assert value"),
        ("self.assertIs(value, False)", "assert not value"),
        ("self.assertIs(value, expected)", "assert value == expected"),
        ("self.assertIsNone(x)", "assert x == None"),
        ("self.assertEqual(items, expected)", "assert set(items) == set(expected)"),
        ("self.assertEqual(items, expected)", "assert sorted(items) == sorted(expected)"),
        ("self.assertEqual(f(), 9)", "assert f() >= 9"),
        ("self.assertEqual(1, x)", "assert x == True"),
        ("self.assertEqual(1, x)", "assert x == 1.0"),
        ("self.assertEqual(x, 0)", "assert x == -0.0"),
        ("self.assertNotEqual(x, 5)", "assert not (x == 5)"),
        ("self.assertLess(total, limit)", "assert total <= limit"),
        ("self.assertLess(1, next(it))", "assert next(it) >= 1"),
        ("self.assertGreater(consume(), pop())", "assert pop() < consume()"),
        ("self.assertEqual(f(), g())", "assert g() == f()"),
        ("self.assertTrue(a in b)", "assert b in a"),
        ("self.assertFalse(x >= 3)", "assert x < 3"),
        ("assert a == 1 or b", "assert a == 1"),
        ("assert 1 < a < 5", "assert a < 5"),
    ],
)
def test_different_predicates_remain_distinct(before, after):
    assert not equivalent(stmt(before), stmt(after))


@pytest.mark.parametrize(
    "unsupported",
    [
        "self.other.assertEqual(x, 1)",
        "obj.assertEqual(x, 1)",
        "self.assertListEqual(x, [1])",
        "self.assertDictEqual(x, {})",
        "self.assertCountEqual(x, [1])",
        "self.assertSetEqual(x, values)",
        "self.assertAlmostEqual(x, y)",
        "self.assertRegex(x, pattern)",
        "self.assertRaises(Exception, fn)",
        "self.assertEqual(*args)",
        "self.assertEqual(x, **kwargs)",
        "self.assertEqual(x, y, places=3)",
        "self.assertEqual(x)",
        "self.assertEqual(x, y, None, None)",
        "self.assertTrue(x, 'msg', msg='second')",
        "self.assertTrue(x, message())",
        "self.assertEqual(second=f(), first=g())",
        "assert value, message()",
        "assert (x := f())",
        "value == expected",
    ],
)
def test_decline_unsupported_shapes(unsupported):
    source = stmt(unsupported)
    assert normalized(source) is None
    assert not equivalent(source, source)


def test_preserve_locations_and_raw_tree_without_creating_aliases():
    source = stmt("\n\nself.assertGreater(\n    left(),\n    2,\n)")
    original = ast.dump(source, include_attributes=True)
    result = normalized(source)
    assert isinstance(result, ast.Assert) and isinstance(result.test, ast.Compare)
    assert (result.lineno, result.end_lineno, result.test.left.lineno) == (3, 6, 4)
    result.test.left.lineno = 1000
    assert ast.dump(source, include_attributes=True) == original


@pytest.mark.parametrize(
    ("prefix", "base"),
    [
        ("import unittest", "unittest.TestCase"),
        ("from unittest import TestCase as Base", "Base"),
        ("import unittest as ut", "ut.IsolatedAsyncioTestCase"),
        ("from unittest.case import TestCase", "TestCase"),
    ],
)
def test_standard_receiver(prefix, base):
    module = ast.parse(
        f"{prefix}\nclass TestInvoice({base}):\n"
        "    async def test_amount(self, /): self.assertEqual(x, 1)\n"
    )
    assert unittest_methods(module) == {module.body[1].body[0]}


@pytest.mark.parametrize(
    "content",
    [
        "class TestA: defn = None",
        "class TestA(Other):\n    def test_a(self): pass",
        "class TestA(unittest.TestCase, Mixin):\n    def test_a(self): pass",
        "class TestA(unittest.TestCase):\n    def test_a(other): pass",
        "class TestA(unittest.TestCase):\n    @classmethod\n    def test_a(self): pass",
        "class TestA(unittest.TestCase):\n    def test_a(self): self = something",
        "class TestA(unittest.TestCase):\n    assertEqual = helper\n    def test_a(self): pass",
        "class TestA(unittest.TestCase):\n"
        "    def assertEqual(self,x,y): pass\n    def test_a(self): pass",
        "class TestA(unittest.TestCase):\n    def test_a(self): self.assertTrue = other",
        "class TestA(unittest.TestCase):\n    def test_a(self): self.addTypeEqualityFunc(X, f)",
        "class TestA(unittest.TestCase):\n    def test_a(self): self.__dict__['assertEqual'] = helper",
        "class TestA(unittest.TestCase):\n    def test_a(self): self.__setattr__('assertEqual', f)",
        "class TestA(unittest.TestCase):\n    def test_a(self): patch('tests.TestA.assertEqual')",
        "class TestA(unittest.TestCase):\n    def test_a(self): mock.patch.object(TestA, 'assertTrue', f)",
        "class TestA(unittest.TestCase):\n    assertListEqual = helper\n    def test_a(self): pass",
        "class TestA(unittest.TestCase):\n    def test_a(self): pass\nTestA.assertIs = other",
        "class TestA(unittest.TestCase):\n"
        "    def test_a(self): pass\nsetattr(TestA, 'assertEqual', other)",
        "unittest = other\nclass TestA(unittest.TestCase):\n    def test_a(self): pass",
        "from other import *\nclass TestA(unittest.TestCase):\n    def test_a(self): pass",
    ],
)
def test_unresolved_receivers(content):
    assert not unittest_methods(ast.parse("import unittest\n" + content))
