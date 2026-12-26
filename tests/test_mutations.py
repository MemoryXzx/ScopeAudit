import pytest

from scopeaudit.gitio import InputError
from scopeaudit.mutations import generate
from scopeaudit.prove import Plan, classify, compare_mutants, validate


@pytest.mark.parametrize(
    ("code", "op", "result"),
    [
        ("x = a >= 60", "boundary", "x = a > 60"),
        ("x = 0 < a < 10", "boundary", "x = 0 <= a < 10"),
        ("x = (a) > (3)", "boundary", "x = (a) >= (3)"),
        ("变量 = (分数 >= 60) # 中文", "boundary", "变量 = (分数 > 60) # 中文"),
        ("x = (a # > here\n > 5)", "boundary", "x = (a # > here\n >= 5)"),
        ("x = 1 == a", "equality", "x = 1 != a"),
        ("x = n + 2", "arithmetic", "x = n - 2"),
        ("x = True", "boolean", "x = False"),
        ("if a: pass", "condition", "if not (a): pass"),
        ("x = 1 if a else 0", "condition", "x = 1 if not (a) else 0"),
    ],
)
def test_operator(code, op, result):
    data = code.encode()
    mutant = generate(data, operator=op)[0]
    assert mutant.apply(data).decode() == result
    compile(mutant.apply(data), "m.py", "exec")


def test_range_and_bom():
    data = b"\xef\xbb\xbfx = 3 < 4\r\ny = 4 >= 8\r\n"
    (m,) = generate(data, lines=(2, 2))
    assert m.apply(data) == data.replace(b">=", b">")


def test_duplicate_stream_is_opt_in():
    data = b"x = list(zip([1,2]))"
    assert not generate(data)
    (m,) = generate(data, operator="duplicate-items")
    assert b"_sa_y" in m.apply(data)


@pytest.mark.parametrize(
    "plan",
    [
        Plan("../file.py"),
        Plan("tests/a.py"),
        Plan("a.py", timeout=-1),
        Plan("a.py", limit=1000),
        Plan("a.py", (2, 1)),
        Plan("a.py", tests=("-k",)),
        Plan("a.py", plugins=("-p",)),
    ],
)
def test_invalid_plan(plan):
    with pytest.raises(InputError):
        validate(plan)


@pytest.mark.parametrize(
    ("updated", "expected"),
    [
        ({"valid": False}, "invalid"),
        ({"hit": False}, "not_exercised"),
        ({"passed": [], "failed": ["b"]}, "inventory_changed"),
        ({"skipped": ["x"]}, "inventory_changed"),
        ({}, "survived"),
        ({"rc": 1, "passed": [], "failed": ["a"]}, "killed"),
    ],
)
def test_classification(updated, expected):
    clean = {"valid": True, "rc": 0, "passed": ["a"], "failed": [], "skipped": [], "hit": True}
    assert classify(clean, {**clean, **updated}) == expected


def test_inconsistent_replay(monkeypatch):
    ok = {"valid": True, "rc": 0, "passed": ["a"], "failed": [], "skipped": [], "hit": True}
    bad = {**ok, "rc": 1, "passed": [], "failed": ["a"]}
    results = iter([ok, ok, bad, ok, ok, ok, ok, ok])
    monkeypatch.setattr("scopeaudit.prove._execute", lambda *a: next(results))
    result = compare_mutants({"mod.py": b"a=1>2"}, {"mod.py": b"a=1>2"}, Plan("mod.py"))
    assert result["status"] == "INCONCLUSIVE" and result["counts"] == {"unstable": 1}
