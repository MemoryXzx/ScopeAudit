normal = "def passed(score):\n    return score >= 60\n"
faulty = normal.replace(">=", ">")
common = "import pytest\nfrom grade import passed\n\ndef test_top():\n    assert passed(90)\n\n"
edge = "def test_edge():\n    assert passed(60) is True\n"
other = "def test_low():\n    assert not passed(45)\n"
cases = [
    ("control", edge, []),
    ("filter", edge, ["-k", "top"]),
    ("misnamed", edge.replace("test_edge", "check_edge"), []),
    ("skip", "@pytest.mark.skip(reason='temporarily disabled')\n" + edge, []),
    ("replace", other, []),
    ("rename", edge.replace("test_edge", "test_sixty"), []),
    ("weaker", edge.replace("passed(60) is True", "isinstance(passed(60), bool)"), []),
    ("shadow", edge + "\n" + other.replace("test_low", "test_edge"), []),
    ("changed_input", edge.replace("passed(60)", "passed(61)"), []),
]


samples = {name: (common + t, args) for name, t, args in cases}
for name, source, options in [
    ("node", common + edge, ["test_grade.py::test_top"]),
    ("early", common.replace("passed(90)", "passed(10)") + edge, ["-x"]),
    (
        "setup_err",
        common
        + "@pytest.fixture\ndef boom():\n    raise ValueError()\n"
        + edge.replace("test_edge()", "test_edge(boom)"),
        [],
    ),
    (
        "xfail",
        common + "@pytest.mark.xfail(reason='known')\n" + edge.replace("is True", "is False"),
        [],
    ),
    (
        "skip_call",
        common + edge.replace("assert passed(60) is True", "pytest.skip('skip here')"),
        [],
    ),
    ("empty", common + edge, ["-k", "nonexist"]),
    ("collect", common + edge, ["--collect-only"]),
    ("broken", common + edge + "\nraise ImportError('sample')\n", []),
    (
        "teardown",
        common
        + "@pytest.fixture\ndef boom():\n    yield\n    raise ValueError()\n"
        + edge.replace("test_edge()", "test_edge(boom)"),
        [],
    ),
]:
    samples[name] = (source, options)
