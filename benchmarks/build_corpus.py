"""The oracle only runs the fixed templates below, never files supplied by users.

No scopeaudit imports. Each test is a predicate over the same finite observation
domain, including a value satisfying both versions. Loss = old rejects, new accepts.
"""

from __future__ import annotations

import itertools
import json
import textwrap
import unittest

import pytest

NUMBERS = [
    -4,
    -2,
    -1,
    0,
    1,
    2,
    3,
    4,
    5,
    6,
    7,
    8,
    9,
    10,
    11,
    12,
    20,
    30,
    40,
    42,
    50,
    59,
    60,
    61,
    62,
    80,
    99,
    100,
    101,
    110,
    150,
]
TEXT = ["", "a", "ok", "ok!", "ok\n", "OK", "ok_done", "ready", "fail", "aok", "yes", "no"]
BOOL = [False, True, 0, 1, 2, "ok", "", None]
SETS = ["", "a", "b", "ab", "ba", "aa", "aaa", "abcd", "abb", "aaaa", "baba"]
EXCEPTIONS = [
    "none",
    "ValueError:bad",
    "ValueError:different",
    "KeyError:key",
    "TypeError:type",
    "IndexError:index",
]
INPUTS = [list(bits) for bits in itertools.product([False, True], repeat=4)]

# Four related comparisons in each group run in both directions. The last
# two are additional contrasts. Both orientations always belong to one split.
GROUPS = [
    (
        "boundaries",
        "development",
        NUMBERS,
        [
            ("assert r == 60", "assert r >= 60"),
            ("assert r < 10", "assert r <= 10"),
            ("assert r >= 3", "assert r >= 0"),
            ("assert r == 7", "assert r in {7, 10}"),
            ("assert 10 < r", "assert r > 10"),
            ("assert 0 <= r <= 3", "assert r >= 0"),
        ],
    ),
    (
        "truth",
        "development",
        BOOL,
        [
            ("assert r is True", "assert isinstance(r, bool)"),
            ("assert r is True", "assert r"),
            ("assert r == 1", "assert r is not None"),
            ("assert r is False", "assert not r"),
            ("assert r is True", "assert (r is True)  # comment"),
            ("assert r is None", "pass"),
        ],
    ),
    (
        "compound",
        "development",
        NUMBERS,
        [
            ("assert r > 0\nassert r <= 5", "assert r > 0"),
            ("assert r == 5\nassert r > 0", "assert r == 5"),
            ("assert r and r < 5", "assert r"),
            ("assert r in {2, 3}", "assert r in {1, 2, 3}"),
            ("assert r == 5\nassert r == 5", "assert r == 5"),
            ("assert r > 0\nassert r < 7", "assert r < 7\nassert r > 0"),
        ],
    ),
    (
        "unittest",
        "development",
        NUMBERS,
        [
            ("self.assertEqual(r, 4)", "self.assertIn(r, [4, 5])"),
            ("self.assertLess(r, 5)", "self.assertLessEqual(r, 5)"),
            ("self.assertEqual(r, 3)", "self.assertIsInstance(r, int)"),
            ("self.assertEqual(r, 7)", "self.assertTrue(r)"),
            ("self.assertEqual(r, 1)", "assert r == 1"),
            ("self.assertGreater(r, 5)", "self.assertGreaterEqual(r, 6)"),
        ],
    ),
    (
        "strings",
        "challenge",
        TEXT,
        [
            ("assert r == 'ok'", "assert r != ''"),
            ("assert r == 'ok'", "assert r.startswith('ok')"),
            ("assert r == 'ok'", "assert r.lower() == 'ok'"),
            ("assert r.startswith('ok')", "assert 'ok' in r"),
            ("assert r == 'ok'", "assert 'ok' == r"),
            ("assert r == 'OK'", "assert r in ['OK']"),
        ],
    ),
    (
        "exceptions",
        "challenge",
        EXCEPTIONS,
        [
            (
                "with pytest.raises(ValueError):\n    fire()",
                "with pytest.raises(Exception):\n    fire()",
            ),
            (
                "with pytest.raises(ValueError, match='bad'):\n    fire()",
                "with pytest.raises(ValueError):\n    fire()",
            ),
            ("self.assertRaises(TypeError, fire)", "self.assertRaises(Exception, fire)"),
            (
                "with pytest.raises(IndexError):\n    fire()",
                "with pytest.raises(LookupError):\n    fire()",
            ),
            (
                "with pytest.raises(ValueError):\n    fire()",
                "self.assertRaises(ValueError, fire)",
            ),
            ("with pytest.raises(ValueError):\n    fire()", "pass"),
        ],
    ),
    (
        "structured",
        "challenge",
        SETS,
        [
            ("assert r == 'ab'", "assert sorted(r) == ['a', 'b']"),
            ("assert len(r)==2", "assert len(r)>0"),
            ("assert len(r)==1", "assert r"),
            ("assert set(r)=={'a'}", "assert 'a' in r"),
            ("assert r", "assert len(r)>0"),
            ("assert len(r)==0", "assert not r"),
        ],
    ),
    (
        "test_inputs",
        "challenge",
        INPUTS,
        [
            ("assert at(0)\nassert at(1)", "assert at(0)"),
            ("assert at(0)", "assert at(1)"),
            ("x = at(1)\nassert x", "x = at(3)\nassert x"),
            ("for n in [0,1,2,3]:\n    assert at(n)", "for n in [0,3]:\n    assert at(n)"),
            ("assert at(1) and at(2)", "assert at(2) and at(1)"),
            ("assert at(2)", "x = at(2)\nassert x"),
        ],
    ),
]


def code_for(body):
    return "def test_rule():\n" + textwrap.indent(body, "    ") + "\n"


def accepts(body, value):
    def fire():
        if value != "none":
            name, msg = value.split(":")
            cls = {
                "ValueError": ValueError,
                "IndexError": IndexError,
                "KeyError": KeyError,
                "TypeError": TypeError,
            }[name]
            raise cls(msg)

    env = {
        "self": unittest.TestCase(),
        "pytest": pytest,
        "fire": fire,
        "r": value,
        "at": lambda i: value[i],
    }
    exec(compile(code_for(body), "<fixed-benchmark>", "exec", optimize=0), env)
    try:
        env["test_rule"]()
    except (AssertionError, pytest.fail.Exception, ValueError, KeyError, TypeError, IndexError):
        return False
    return True


def build():
    rows = []
    domains = {}
    for family, split, values, templates in GROUPS:
        domains[family] = values
        designs = templates + [(b, a) for a, b in templates[:4]]
        for index, (before, after) in enumerate(designs):
            a = {i for i, value in enumerate(values) if accepts(before, value)}
            b = {i for i, value in enumerate(values) if accepts(after, value)}
            if not a & b:
                raise ValueError((family, index, "no common valid observation"))
            rows.append(
                {
                    "id": f"{family}-{index:02}",
                    "family": family,
                    "split": split,
                    "before": code_for(before),
                    "after": code_for(after),
                    "old_accept": sorted(a),
                    "new_accept": sorted(b),
                    "loss": bool(b - a),
                    "lost_witnesses": sorted(b - a),
                    "gained_witnesses": sorted(a - b),
                }
            )
    return {"format": 1, "domains": domains, "cases": rows}


if __name__ == "__main__":
    print(json.dumps(build(), ensure_ascii=False, indent=2))
