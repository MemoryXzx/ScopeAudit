import pytest

from scopeaudit.gitdiff import compare_contents

from .test_planning12 import selection


def review(pre, a, b):
    def src(expr):
        return {"tests/test_d.py": (pre + "\n    " + expr).encode()}

    return compare_contents(src(a), src(b), "old", "new")


@pytest.mark.parametrize(
    "pre,expression",
    [
        ("from pathlib import Path\ndef test_x(p:Path):", "p.exists()"),
        ("from pathlib import Path\ndef test_x():", "Path('a').is_file()"),
        (
            "import pathlib as p\ndef test_x():\n    folder=p.Path('.')\n    x=folder/'a'",
            "x.is_dir()",
        ),
        ("from os.path import exists as check\ndef test_x():", "check('a')"),
        ("def check()->bool:return True\ndef test_x():", "check()"),
        (
            "class Flag:\n    def valid(self) -> bool:return True\ndef test_x(obj:Flag):",
            "obj.valid()",
        ),
    ],
)
def test_bool_types(pre, expression):
    d = review(pre, "assert " + expression + " == True", "assert " + expression)
    assert not d["directional_priority"] and not d["signals"]


@pytest.mark.parametrize(
    "pre,expression",
    [
        ("def test_x(p):", "p.exists()"),
        ("class Path:\n    pass\ndef test_x(p:Path):", "p.exists()"),
        ("def test_x():\n    from app import thing", "thing.check_hostname"),
        ("from pathlib import Path\ndef test_x(p:Path):\n    p=mock", "p.exists()"),
        ("def check()->bool:return True\ndef test_x(check):", "check()"),
        ("import pytest\ndef test_x():", "unknown()"),
    ],
)
def test_unknown_kept(pre, expression):
    assert review(pre, "assert " + expression + "==True", "assert " + expression)[
        "directional_priority"
    ]


def test_qualified_exception_and_typing():
    d = review(
        "import pytest, pickle\ndef test_x():",
        "with pytest.raises(TypeError): run()",
        "with pytest.raises((TypeError,pickle.PicklingError)): run()",
    )
    assert d["directional_priority"]
    assert not review(
        "import re\ndef test_x(v):",
        "assert re.search('a',v)",
        "assert re.search('a',v) is not None",
    )["directional_priority"]


@pytest.mark.parametrize(
    "mod,a,b",
    [
        (
            "from assertpy import assert_that",
            "assert_that(f()).is_equal_to(80)",
            "assert_that(f()).is_less_than_or_equal_to(120)",
        ),
        (
            "from hamcrest import assert_that as check, equal_to, less_than",
            "check(f(),equal_to(80))",
            "check(f(),less_than(120))",
        ),
    ],
)
def test_explicit_libraries(mod, a, b):
    assert review(mod + "\ndef test_x():", a, b)["directional_priority"]
    assert not review("def test_x():", a, b)["directional_priority"]


def test_mapping():
    a = "assert lookup()=={'a':1,'b':2}"
    for b in ("assert lookup()['a']==1", "assert 'a' in lookup()"):
        d = review("def test_x():", a, b)
        assert d["signals"][0]["direction"] == "mapping_subset"
    assert not review("def test_x():", a, "assert lookup()['a']==2")["directional_priority"]
    test = "from shop import lookup\ndef test_x():"
    top = selection(
        {"shop.py": "def lookup():return {'a':1,'b':2}"},
        test + a,
        test + "assert lookup()['a']==1",
    )[0]
    assert top["operator"] == "extra-field"


@pytest.mark.parametrize(
    "old,new",
    [
        ("[2,1]", "sorted(records())==[1,2]"),
        ("['a','a','b']", "['a','a','b']==sorted(records())"),
        ("[2,1,2]", "sorted(records())==[1,2,2]"),
    ],
)
def test_sorted_literal_with_same_multiplicity(old, new):
    d = review("def test_it():", "assert records()==" + old, "assert " + new)
    assert d["signals"][0]["direction"] == "sequence_order"


@pytest.mark.parametrize(
    "check",
    [
        "sorted(records())==[2,1]",
        "sorted(records())==[1,2,2]",
        "sorted(records())==[1,3]",
        "sorted(records())==[1,True]",
        "sorted(records())==[1,v]",
        "sorted(records(),reverse=True)==[1,2]",
        "sorted(records())==[1.0,2.0]",
    ],
)
def test_sorted_literal_does_not_invent_widening(check):
    for pre in ["def test_it():", "def test_it(sorted):"]:
        d = review(pre, "assert records()==[1,2]", "assert " + check)
        assert not any(s.get("direction") == "sequence_order" for s in d["signals"])


def test_property_access_under_exception_handler():
    code = "class K:\n    @property\n    def missing(self):raise KeyError('id')"
    test = "import pytest\nfrom shop import K\ndef test_lookup():\n    with pytest.raises(KeyError): K().missing"
    c = selection({"shop.py": code}, test, test.replace("KeyError", "Exception"))[0]
    assert c["function"] == "K.missing" and c["operator"] == "exception-kind"
