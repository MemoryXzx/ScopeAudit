import shutil
from textwrap import indent

import pytest

from scopeaudit.ci import gate, scan
from scopeaudit.file_review import FileCache
from scopeaudit.gitdiff import compare_contents
from scopeaudit.guard import session

from .test_git_review import git


def changed(
    caller,
    old="def check(v): assert v <= 80",
    new="def check(v): assert v <= 120",
    path="tests/helpers.py",
    extra=None,
):
    a = {path: old.encode(), "tests/test_a.py": caller.encode(), **(extra or {})}
    b = {**a, path: new.encode()}
    return compare_contents(a, b, "base", "head")


@pytest.mark.parametrize(
    "prefix,call",
    [
        ("from .helpers import check", "check(cost)"),
        ("from tests.helpers import check as verify", "verify(cost)"),
        ("import tests.helpers as h", "h.check(cost)"),
        ("from tests import helpers", "helpers.check(cost)"),
        ("import tests.helpers", "tests.helpers.check(cost)"),
    ],
)
def test_imported_assertion(prefix, call):
    d = changed(prefix + "\ndef test_pay(cost): " + call)
    assert d["directional_priority"] and d["status"] == "REVIEW"
    (s,) = d["signals"]
    assert s["call_path"] == "tests/test_a.py" and s["caller"] == "test_pay"
    assert s["path"] == "tests/helpers.py" and s["example"]["value"] == 81


@pytest.mark.parametrize(
    "caller",
    [
        "from other import check\ndef test_pay(cost): check(cost)",
        "from .helpers import check\ndef test_pay(cost,check): check(cost)",
        "from .helpers import *\ndef test_pay(cost): check(cost)",
        "from .helpers import check\ncheck=local\ndef test_pay(cost): check(cost)",
        "from .helpers import check\ndef test_pay(cost): pass",
        "from .helpers import check\ndef test_pay(cost): check(cost);check(cost)",
        "import tests.helpers as h\nh.check=local\ndef test_pay(cost): h.check(cost)",
    ],
)
def test_unresolved_call_is_not_proof(caller):
    assert not changed(caller)["signals"]


def test_returns_and_multiple_callers():
    d = changed(
        "from .helpers import check\ndef test_one(x): assert check(x)\ndef test_two(y): assert check(y)",
        "def check(v): return v==3",
        "def check(v): return v>=3",
    )
    assert len(d["signals"]) == 2 and len({s["id"] for s in d["signals"]}) == 2


def test_decorated_or_multistatement_helper_not_expanded():
    for new in [
        "@decorate\ndef check(v): assert v<=120",
        "def check(v):\n    prepare()\n    assert v<=120",
    ]:
        assert not changed("from .helpers import check\ndef test_one(x): check(x)", new=new)[
            "signals"
        ]


@pytest.mark.skipif(not shutil.which("git"), reason="git required")
def test_live_git_and_guard_use_same_unchanged_caller(tmp_path):
    git(tmp_path, "init", "-q")
    folder = tmp_path / "tests"
    folder.mkdir()
    helper = folder / "helpers.py"
    helper.write_text("def check(v): assert v <= 80\n")
    caller = folder / "test_a.py"
    caller.write_text("from tests.helpers import check\ndef test_x(x): check(x)\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "base")
    session(tmp_path, "start")
    helper.write_text("def check(v): assert v <= 120\n")
    cache = FileCache()
    working = scan(tmp_path, "HEAD", None, cache=cache)
    d, c = session(tmp_path, "check")
    assert c == 1 and working["signals"] == d["signals"]
    assert working["signals"][0]["caller"] == "test_x"
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "wider")
    committed = scan(tmp_path, "HEAD~1", "HEAD", cache=cache)
    assert committed["signals"] == d["signals"] and gate(committed, "directional") == 1
    caller.write_text("def test_x(x): assert x==12\n")
    assert not any(
        r.get("caller") for r in scan(tmp_path, "HEAD~1", None, cache=cache)["signals"]
    )


def in_file(old, new):
    def make(s):
        return {"test_a.py": ("def test_x():\n" + indent(s, "    ") + "\n").encode()}

    return compare_contents(make(old), make(new), "old", "new")


@pytest.mark.parametrize(
    "handler", ["AssertionError", "Exception", "BaseException", "(AssertionError, ValueError)"]
)
def test_swallowed(handler):
    line = "assert fee() == 2"
    d = in_file(line, f"try:\n    {line}\nexcept {handler}:\n    pass")
    assert d["signals"][0]["rule"] == "assertion_swallowed"
    assert d["directional_priority"]


def test_suppress_context():
    assert in_file("assert x", "with contextlib.suppress(AssertionError):\n    assert x")[
        "directional_priority"
    ]


@pytest.mark.parametrize(
    "body",
    [
        "try:\n    assert fee()==2\nexcept ValueError:\n    pass",
        "try:\n    assert fee()==2\nexcept Exception:\n    raise",
        "with pytest.raises(AssertionError):\n    assert fee()==2",
        "try:\n    read()\nexcept Exception:\n    pass\nassert fee()==2",
    ],
)
def test_no_swallow(body):
    assert not any(
        s["rule"] == "assertion_swallowed" for s in in_file("assert fee()==2", body)["signals"]
    )


def test_only_direct_constant_double_is_suspicious():
    stub = "monkeypatch.setattr(api, 'quote', lambda: 42)\n"
    expr = "assert api.quote()==42"
    d = in_file(expr, stub + expr)
    assert [s["rule"] for s in d["signals"]] == ["fake_result_asserted"]
    assert not d["directional_priority"]
    assert not in_file("assert compute()==42", stub + "assert compute()==42")["signals"]
    assert not in_file(expr, stub.replace("lambda: 42", "lambda: calc()") + expr)["signals"]


@pytest.mark.parametrize(
    "old,new,flag",
    [
        ("assert items[0]==wanted", "assert wanted in items", True),
        ("assert wanted==items[1]", "assert wanted in items", True),
        ("assert items[0]==wanted", "assert other in items", False),
        ("items={0:2}\nassert items[0]==wanted", "items={0:2}\nassert wanted in items", False),
        (
            "self.assertGreater(client.call_count,0)",
            "self.assertTrue(client.call_count)",
            False,
        ),
        ("assert x > 0", "assert x", True),
        ("self.assertIs(0, x)", "assert 0==x", True),
        ("assert x is None", "assert x==None", False),
        ("assert a!=b\nassert c==d", "assert b!=a\nassert d==c", False),
    ],
)
def test_refinements(old, new, flag):
    assert in_file(old, new)["directional_priority"] == flag


@pytest.mark.parametrize(
    "patch",
    [
        "mocker.patch.object(api,'quote',return_value=42)",
        "mocker.patch('api.quote',return_value=42)",
    ],
)
def test_patch_result_direct(patch):
    expr = "assert api.quote()==42"
    assert in_file(expr, patch + "\n" + expr)["signals"][0]["rule"] == "fake_result_asserted"
    assert not in_file(expr, patch.replace("42", "0") + "\n" + expr)["signals"]


@pytest.mark.parametrize("change", ["return\nassert ok", "if False:\n    assert ok"])
def test_unreachable_check(change):
    assert in_file("assert ok", change)["signals"][0]["rule"] == "unreachable_check"
    assert not in_file("assert ok", "if not supported: return\nassert ok")["signals"]


@pytest.mark.parametrize(
    "a,b,wider",
    [
        ("called_once_with(42)", "called_with(42)", True),
        ("called_once_with(42)", "called_once()", True),
        ("awaited_once_with(x=True)", "awaited()", True),
        ("called_with('a')", "called_once_with('a')", False),
        ("called_with('a')", "called_with('b')", False),
        ("not_called()", "called()", False),
        ("called_once()", "awaited()", False),
    ],
)
def test_mock_contract(a, b, wider):
    d = in_file("client.assert_" + a, "client.assert_" + b)
    assert d["directional_priority"] == wider
    if wider:
        assert d["signals"][0]["rule"] == "mock_contract_relaxed"


@pytest.mark.parametrize(
    "a,b,wider",
    [
        ("ok", "ok or offline", True),
        ("ok and signed", "ok", True),
        ("ok and signed", "ok and signed and paid", False),
        ("ok", "ok or ok", False),
        ("code>5", "code>5 or code>10", False),
        ("ok", "ok or check()", False),
        ("ok", "other or offline", False),
    ],
)
def test_boolean_clause(a, b, wider):
    d = in_file("assert " + a, "assert " + b)
    assert d["directional_priority"] == wider


@pytest.mark.parametrize(
    "before,after,events",
    [
        ("called_once_with(7)", "called_with(7)", ["match", "match"]),
        ("called_once_with(7)", "any_call(7)", ["match", "match"]),
        ("called_with(7)", "any_call(7)", ["match", "different"]),
        ("called_once_with(7)", "called_once()", ["different"]),
        ("any_call(7)", "called()", ["different"]),
        ("awaited_with(7)", "any_await(7)", ["match", "different"]),
        ("awaited_once_with(7)", "awaited_once()", ["different"]),
    ],
)
def test_mock_history_is_a_real_conditional_witness(before, after, events):
    import asyncio
    from unittest.mock import AsyncMock, Mock

    d = in_file("m.assert_" + before, "m.assert_" + after)
    s = d["signals"][0]
    h = s["mock_history"]
    assert s["rule"] == "mock_contract_relaxed" and h["events"] == events
    mock = Mock() if h["operation"] == "call" else AsyncMock()
    for event in events:
        r = mock(7 if event == "match" else 9)
        if h["operation"] == "await":
            asyncio.run(r)
    with pytest.raises(AssertionError):
        getattr(mock, h["before"])(7)
    getattr(mock, h["after"])(*([7] if "(7)" in after else []))


def test_mock_different_args_not_order_relaxation():
    assert not in_file("m.assert_called_with(7)", "m.assert_any_call(9)")[
        "directional_priority"
    ]
    assert not in_file("m.assert_any_call(7)", "m.assert_called_with(7)")[
        "directional_priority"
    ]
