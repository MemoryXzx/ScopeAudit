"""Only the return value contrast can isolate this fault. No operator in the function body."""

import ast
import shutil

import pytest

from scopeaudit.automatic import Options, auto_prove
from scopeaudit.targeted import class_factory, return_sites, values

from .test_auto import pair

CODE = """class Reader:
    @classmethod
    def open(cls):
        created = cls()
        return created

    def read(self):
        x = 1
        return x
"""
TEST = """from grade import Reader
def test_read():
    client=Reader.open()
    assert client.read() == 1
"""


@pytest.mark.parametrize(
    "bounds,expected",
    [
        (["== 1", "!= 0"], (1, 2)),
        (["<= 40", "<= 60"], (40, 41)),
        (["< 4", "<= 4"], (3, 4)),
        (["> -2", "> -7"], (-1, -2)),
        (["== 1", "== 2"], None),
        (["<= 3.5", "<= 5.0"], None),
        (["== __import__('bad')", "<= 5"], None),
        (["== 1"], None),
    ],
)
def test_controlled_value(bounds, expected):
    assert values(bounds) == expected


@pytest.mark.parametrize(
    "body", ["return True", "yield v", "return (\n        v\n    )", "return None"]
)
def test_exclude_non_applicable_returns(body):
    raw = ("def f(v):\n    " + body).encode()
    assert not list(return_sites(ast.parse(raw).body[0], "a.py", raw, ["== 1", "!= 0"]))


def test_unresolved_or_reassigned_factory():
    for body in ("return other()", "a=cls()\n    a=x\n    return a"):
        f = ast.parse("@classmethod\ndef build(cls):\n    " + body).body[0]
        assert not class_factory(f)


@pytest.mark.skipif(shutil.which("git") is None, reason="Requires Git")
def test_paired_replay_for_newly_accepted_integer(tmp_path):
    root = pair(tmp_path, TEST, TEST.replace("== 1", "!= 0"), code=CODE)
    plan = auto_prove(root, "HEAD^", options=Options(limit=1))
    (choice,) = plan["auto"]["selected"]
    assert choice["return_values"] == [1, 2]
    assert choice["function"] == "Reader.read" and choice["operator"] == "integer-return"
    assert choice["index"] is None and "lambda" not in str(plan)
    assert (
        auto_prove(root, "HEAD^", options=Options(limit=1, operator="arithmetic"))["status"]
        == "INCONCLUSIVE"
    )
    d = auto_prove(root, "HEAD^", options=Options(limit=1), trust=True)
    assert d["counts"] == {"loss": 1} and d["runs"] == 8
    assert d["groups"][0]["results"][0]["confirmed"]
    assert d["groups"][0]["results"][0]["old_witnesses"] == ["test_grade.py::test_read"]
