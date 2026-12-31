"""Regression contracts for RC3. Only synthetic, repository-local fixtures."""

import ast
import hashlib
import json
import sys
from time import perf_counter

import pytest

from scopeaudit import portfolio, replay_profile, slicing
from scopeaudit._effects import BITS
from scopeaudit._local_effects import LocalEffects
from scopeaudit.automatic import Options, verify_pair
from scopeaudit.edits import mutation
from scopeaudit.expansion import Offer, choose
from scopeaudit.gitdiff import compare_contents
from scopeaudit.gitio import InputError
from scopeaudit.prove import Plan, ReplayPair, _execute, compare_mutants, validate


def config(opts):
    return {"pytest.ini": ("[pytest]\naddopts = " + opts + "\n").encode()}


@pytest.mark.parametrize(
    "option",
    [
        "--cov=foo",
        "--cov foo",
        "--cov-report=html:abc",
        "--cov-report term",
        "--cov-branch",
        "--cov-fail-under=99",
        "--junitxml=private/answer.xml",
        "--flake8",
        "--cov -v",
    ],
)
def test_closed_reporting_flags(option):
    before = config("--strict-markers " + option)
    out = replay_profile.resolve(before, "auto")
    assert out["effective"] == "isolated"
    assert out["addopts"].startswith("--strict-markers")
    assert "private" not in json.dumps(replay_profile.public(out))
    assert replay_profile.resolve(before, "native")["effective"] == "native"
    assert replay_profile.resolve(before, "auto", ("plugin",))["effective"] == "native"
    assert replay_profile.pair(before, {}, "auto", ())["reason"] == "different_config"


@pytest.mark.parametrize(
    "option",
    [
        "--maxfail=1",
        "-k not_x",
        "-m smoke",
        "--ignore=bad.py",
        "--strict-foo",
        "--cov-report",
        "-p hi",
        "--collect-only",
        "--cov-invalid=1",
        "--cov-report -s",
        "@tests.txt",
        "-z",
        "'bad",
    ],
)
def test_selector_or_uncertain_config_never_rewritten(option):
    assert replay_profile.resolve(config("--cov=a " + option), "auto")["effective"] == "native"


def test_toml_and_multiple_configs():
    files = {
        "pyproject.toml": b'[tool.pytest.ini_options]\naddopts=["--strict-config","--cov=core"]',
        "tox.ini": b"[tox]",
    }
    assert replay_profile.resolve(files, "auto")["addopts"] == "--strict-config"
    files["nested/pytest.ini"] = b"[pytest]"
    assert replay_profile.resolve(files, "auto")["reason"] == "ambiguous_config"
    assert (
        replay_profile.resolve({"setup.cfg": b"[tool:pytest]\naddopts=--mypy"}, "auto")[
            "effective"
        ]
        == "isolated"
    )


@pytest.mark.parametrize(
    "case", ["../outside", "-testing", "@secret", "/abs", "a/../b", ".", ""]
)
def test_unsafe_import_roots(case):
    with pytest.raises(InputError):
        validate(Plan("a.py", import_roots=(case,)))


def test_branch_delta_alignment_and_cap():
    loc = ["mod.py", "price", 4, 11, 14]
    a = {"local_effects": [[*loc, 3, 2, {"test": 2}]]}
    b = {"local_effects": [[*loc, 3, 1, {}]]}
    assert portfolio.changes(a, b)[("test", ("mod.py", "price"))] == [(4, 11, 14, 2)]
    assert not portfolio.changes(a, {**b, "local_limit": True})
    assert not portfolio.changes(a, a)
    b["local_effects"][0][4] = 18
    assert not portfolio.changes(a, b)


def test_expression_pin_and_columns():
    text = b"def f(a):\n    return a+a\n"
    fn = ast.parse(text).body[0]
    points = [(2, 13, 14, BITS["absolute"])]
    out = list(portfolio.probes(fn, "price.py", text, points, slicing.Footprint()))
    assert len(out) == 1
    edit = out[0][0]
    actual = mutation("price.py", text, edit).apply(text)
    assert b"return a+(abs(a))" in actual
    assert not list(
        portfolio.probes(fn, "price.py", text, [(2, 12, 13, 1)], slicing.Footprint())
    )


def test_trace_does_not_export_names_or_values():
    trace = LocalEffects()
    private_amount = -817163
    trace.sample(sys._getframe(), ("calc", "f"), 4, (("private_amount", 3, 17),), "t")
    encoded = json.dumps(trace.export())
    assert (
        trace.export()
        and str(private_amount) not in encoded
        and "private_amount" not in encoded
    )
    trace.remaining = 0
    trace.sample(sys._getframe(), ("calc", "f"), 4, (("private_amount", 3, 17),), "t")
    assert trace.limited and not trace.export()


def test_global_choice_with_failed_or_ambiguous_first_probe():
    items = [
        Offer("1", "A", "same", 2, 1, True),
        Offer("2", "A", "same", 3, 2, True),
        Offer("3", "A", "other", 6, 3, True),
        Offer("4", "B", "same", 2, 4, True),
    ]
    assert choose(items, {}, "adaptive") == items[0]
    history = {"1": "OTHER_TEST_CAUGHT"}
    assert choose(items, history, "ranked") == items[1]
    assert choose(items, history, "adaptive") == items[3]
    history["4"] = "PROJECT_LOSS"
    assert choose(items, history, "adaptive") == items[2]
    history["3"] = "PARTIAL_LOSS"
    assert choose(items, history, "adaptive") == items[1]
    history["3"] = "PROJECT_LOSS"
    assert choose(items, history, "adaptive") is None


def test_witness_strength_breaks_ties_before_rank():
    items = [Offer("1", "A", "same", 2, 1, False), Offer("2", "A", "other", 3, 2, True)]
    assert choose(items, {}, "adaptive") == items[1]


def example():
    product = b"def fee(x):\n    return x+1\n"
    left = {
        "price.py": product,
        "test_fee.py": b"from price import fee\ndef test_fee():assert fee(1)==2\n",
        "test_extra.py": b"from price import fee\ndef test_elsewhere():assert fee(1)!=3\n",
    }
    right = {**left, "test_fee.py": left["test_fee.py"].replace(b"==2", b">0")}

    def fault(n):
        return {
            "target": "price.py",
            "operator": "step-" + str(n),
            "site": 2,
            "before": "x+1",
            "after": "x+" + str(n),
            "source_sha256": hashlib.sha256(product).hexdigest(),
        }

    plan = Plan(
        "price.py",
        tests=("test_fee.py",),
        project_limit=3,
        limit=3,
        batch=tuple(fault(k) for k in (2, 3, 4)),
    )
    return left, right, plan


@pytest.mark.integration
def test_adaptive_retries_and_stops_at_default_scope():
    out = compare_mutants(*example())
    assert out["status"] == "LOSS" and out["counts"] == {"loss": 3}
    summary = out["project"]
    assert [x["status"] for x in summary["steps"]] == ["OTHER_TEST_CAUGHT", "PROJECT_LOSS"]
    assert summary["unused"] == 1 and summary["runs"] == 16
    assert out["runs"] == 2 + 3 * 6 + 16
    assert out["results"][2]["project_skipped"] == "scope_confirmed"


@pytest.mark.integration
def test_options_control_and_nested_package():
    files = {
        **config("--cov=items --strict-markers"),
        "sub/items.py": b"def cost():return 2",
        "test_items.py": b"from items import cost\ndef test_it(): assert cost()==2\n",
    }
    plan = Plan("sub/items.py", import_roots=("sub",))
    assert _execute(files, plan, 0)["valid"]
    assert not _execute(
        files, Plan("sub/items.py", replay_profile="native", import_roots=("sub",)), 0
    )["valid"]
    assert (
        _execute(files, Plan("sub/items.py", import_roots=("bogus",)), 0)["problem"]
        == "missing_import_root"
    )
    failure = _execute(
        {"test_it.py": b"import no_such_scopeaudit_dep\n", "items.py": b"x=1"},
        Plan("items.py"),
        0,
    )
    assert failure.get("missing") == ["no_such_scopeaudit_dep"]


def test_preview_never_expands(tmp_path):
    a, b, _ = example()
    out = verify_pair(
        tmp_path,
        compare_contents(a, b, "a", "b"),
        ReplayPair("a", "b", a, b, 1, set()),
        (),
        Options(trace=True, project_limit=3),
        False,
        perf_counter(),
    )
    assert out["runs"] == 0 and out["auto"]["replay_profile"]["effective"] == "preview"
    assert "project" not in out


@pytest.mark.parametrize(
    "module,expected",
    [
        ("my_module.extra", {"my_module"}),
        ("../private", set()),
        ("secret@example", set()),
        ("", set()),
    ],
)
def test_only_safe_import_names_survive_wrapping(module, expected):
    from types import SimpleNamespace

    from scopeaudit._probe import Recorder

    probe = Recorder.__new__(Recorder)
    probe.missing = set()
    inner = ModuleNotFoundError("unrelated non-public error", name=module)
    outer = ValueError("wrapped")
    outer.__cause__ = inner
    inner.__context__ = outer
    call = SimpleNamespace(when="collect", excinfo=SimpleNamespace(value=outer))
    probe.pytest_exception_interact(None, call, None)
    assert probe.missing == set(expected)
