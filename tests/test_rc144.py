"""Acceptance tests using only generated, repository-local code."""

import ast
import dis
import hashlib
import json
import sys
import time
from dataclasses import replace

import pytest

from scopeaudit import diagnostics, doctor, portfolio, prove, runtime, slicing
from scopeaudit.__main__ import main
from scopeaudit._effects import BITS
from scopeaudit._local_effects import _reads
from scopeaudit.automatic import Options, check_options, verify_pair
from scopeaudit.gitdiff import compare_contents
from scopeaudit.gitio import InputError
from scopeaudit.launcher import Session, active
from scopeaudit.prove import Plan, ReplayPair, compare_mutants, validate

from .test_git_review import git


def sample():
    product = b"def fee(n):\n    return n+1\n"
    strong = {
        "price.py": product,
        "test_api.py": b"from price import fee\ndef test_total():assert fee(1)==2\n",
    }
    weak = {**strong, "test_api.py": strong["test_api.py"].replace(b"==2", b">0")}

    def edit(op, after):
        return {
            "target": "price.py",
            "source_sha256": hashlib.sha256(product).hexdigest(),
            "site": 2,
            "before": "n+1",
            "after": after,
            "operator": op,
        }

    slow = edit("slow-expression", "(__import__('time').sleep(15) or n+1)")
    hit = edit("offset", "n+2")
    return strong, weak, Plan("price.py", tests=("test_api.py",), limit=2, batch=(slow, hit))


@pytest.mark.parametrize(
    "seconds", [float("nan"), float("inf"), float("-inf"), False, 0, 0.05, 86401]
)
def test_non_finite_and_out_of_range(seconds):
    with pytest.raises(InputError):
        validate(Plan("app.py", total_timeout=seconds))
    with pytest.raises(InputError):
        check_options(Options(total_timeout=seconds))


def test_nested_deadlines_never_reset_and_restore(monkeypatch):
    clock = [10.0]
    monkeypatch.setattr(runtime.time, "perf_counter", lambda: clock[0])
    with runtime.scope(20, "auto") as a:
        with runtime.mutation("mutate", 0.01):
            assert runtime.limits(10) == (3.0, "operator_timeout")
            assert runtime.limits(1) == (1, "timeout")
        clock[0] = 28
        with runtime.scope(300, "off") as b:
            assert a is b
            assert runtime.limits(500) == (2, "total_timeout")
            clock[0] = 32
            assert runtime.expired()
            assert runtime.expired() and b.stops == 1
            assert runtime.limits(10)[0] == 0
    assert runtime.current.get() is None
    with runtime.scope(300, "off"), runtime.mutation("slow", 0.002):
        assert runtime.limits(30) == (30, "timeout")


def test_elapsed_before_materialization_does_not_fake_a_launch(monkeypatch):
    a, b, plan = sample()
    with runtime.scope(1, "auto") as budget:
        budget.deadline = time.perf_counter() - 2
        d = compare_mutants(a, b, plan)
        assert d["status"] == "INCONCLUSIVE" and d["reason"] == "total_timeout"
        assert d["runs"] == 0 and d["tested"] == 0 and d["unfinished"] == 2
        assert not d["results"] and d["budget"]["stops"] == 1


@pytest.mark.parametrize(
    "expr",
    [
        "values.pop()",
        "values.sort()",
        "values.clear()",
        "values[0]=1",
        "del values[0]",
        "values[0]+=1",
        "values.reverse()",
        "values.extend([1])",
        "next(values)",
        "heapq.heappop(values)",
        "values[0].append(4)",
    ],
)
def test_no_copy_of_progress_receivers(expr):
    data = ("def f(values):\n    " + expr + "\n").encode()
    fn = ast.parse(data).body[0]
    pos = data.splitlines()[1].index(b"values")
    assert not list(
        portfolio.probes(
            fn, "data.py", data, [(2, pos, pos + 6, BITS["sort"])], slicing.Footprint()
        )
    )


def test_filter_is_only_for_the_specific_read():
    data = b"def f(items):\n    items.pop()\n    return len(items)\n"
    fn = ast.parse(data).body[0]
    edits = list(
        portfolio.probes(
            fn,
            "m.py",
            data,
            [(2, 4, 9, BITS["sort"]), (3, 15, 20, BITS["sort"])],
            slicing.Footprint(),
        )
    )
    assert [(x["site"], x["operator"]) for x, _ in edits] == [(3, "local-sort")]


@pytest.mark.parametrize("size", [3, 260, 600])
def test_fast_variable_positions_match_disassembly(size):
    text = (
        "def f(n):\n"
        + "".join(f"    name{i}=n+{i}\n" for i in range(size))
        + f"    return n+name{size - 1}\n"
    )
    code = compile(text, "<generated>", "exec").co_consts[0]
    expected = []
    for op in dis.get_instructions(code):
        if op.opname in {"LOAD_FAST", "LOAD_FAST_CHECK", "LOAD_FAST_BORROW"}:
            p = op.positions
            if (
                p
                and p.lineno
                and p.lineno == p.end_lineno
                and p.col_offset is not None
                and p.end_col_offset is not None
            ):
                expected.append((op.argval, p.lineno, p.col_offset, p.end_col_offset))
    assert list(_reads(code)) == expected


@pytest.mark.integration
@pytest.mark.parametrize("parallel", [True, False])
def test_bound_across_clean_controls(tmp_path, parallel):
    a, b, plan = sample()
    for files in (a, b):
        files["test_api.py"] = b"import time\ntime.sleep(10)\n" + files["test_api.py"]
    start = time.perf_counter()
    d = compare_mutants(a, b, replace(plan, parallel=parallel, total_timeout=0.55))
    assert time.perf_counter() - start < 5
    assert d["status"] == "INCONCLUSIVE" and d["budget"]["exhausted"]
    assert d["tested"] == 0 and d["runs"] in ({1, 2} if parallel else {1})
    assert runtime.current.get() is None


@pytest.mark.integration
def test_operator_timeout_keeps_following_valid_loss():
    a, b, plan = sample()
    d = compare_mutants(a, b, plan)
    assert d["status"] == "LOSS" and not d["budget"]["exhausted"]
    assert d["runs"] == 9
    aborted, valid = d["results"]
    assert aborted["outcome"] == "inconclusive"
    assert (
        aborted["stopped"] == "operator_timeout"
        and aborted["new_run"]["problem"] == "peer_aborted"
    )
    assert valid["confirmed"] and valid["outcome"] == "loss"
    assert d["interrupted"] == 1 and d["unfinished"] == 0


@pytest.mark.integration
def test_trusted_discovery_uses_same_deadline(tmp_path):
    a, b, _ = sample()
    for group in (a, b):
        group["test_api.py"] = b"import time\ntime.sleep(20)\n" + group["test_api.py"]
    report = compare_contents(a, b, "a", "b")
    pair = ReplayPair("a", "b", a, b, 1, set())
    start = time.perf_counter()
    result = verify_pair(
        tmp_path, report, pair, (), Options(total_timeout=0.7, trace=True), True, start
    )
    assert time.perf_counter() - start < 6
    assert result["status"] == "INCONCLUSIVE" and result["budget"]["exhausted"]
    assert result["budget"]["events"][0]["phase"] == "discovery" and result["tested"] == 0
    assert not result["groups"] and active.get() is None


def test_verified_loss_survives_later_exhaustion(monkeypatch):
    from scopeaudit import project_check

    a, b, plan = sample()
    plan = replace(plan, batch=plan.batch[1:], project_limit=1)

    def expire(*args):
        runtime.current.get().deadline = time.perf_counter() - 1
        return (
            {
                "status": "INCONCLUSIVE",
                "runs": 0,
                "case_reports": 0,
                "attempts": [{"reason": "total_timeout"}],
            }
            if runtime.expired()
            else {}
        )

    monkeypatch.setattr(project_check, "expand", expire)
    d = compare_mutants(a, b, plan)
    assert d["status"] == "LOSS" and d["budget"]["exhausted"]
    assert d["project"]["counts"] == {"INCONCLUSIVE": 1}


@pytest.mark.skipif(sys.platform != "linux", reason="Linux warm supervisor")
def test_killed_supervisor_is_not_reused():
    p = Plan("a.py", timeout=2)
    bad = {"a.py": b"import time;time.sleep(10)", "test_a.py": b"import a\ndef test_a():pass"}
    worker = Session("fork")
    mark = active.set(worker)
    try:
        with runtime.scope(1, "auto"):
            assert prove._execute(bad, p, 0)["problem"] == "total_timeout"
        assert worker.proc is None
        assert prove._execute({**bad, "a.py": b"x=1"}, p, 0)["valid"]
    finally:
        active.reset(mark)
        worker.close()


def test_diagnostics_does_not_import_or_print_raw_config(tmp_path, monkeypatch, capsys):
    import shutil

    if not shutil.which("git"):
        pytest.skip("git missing")
    git(tmp_path, "init", "-q")
    (tmp_path / "test_a.py").write_text(
        "from acme_hq.stuff import run\nimport missing_external\nimport os\nraise RuntimeError('never run')\n"
    )
    folder = tmp_path / "packages/widget/src/acme_hq"
    folder.mkdir(parents=True)
    (folder / "__init__.py").write_text("raise RuntimeError('never import')")
    (tmp_path / "pyproject.toml").write_text("""[project]
name="toy"
dependencies=["no-such-distribution>=10","requests @ https://host.invalid/private-secret"]
[project.optional-dependencies]
test=["pytest-cov"]
[tool.pytest.ini_options]
addopts="--cov=private-secret --strict-markers"
""")
    monkeypatch.setattr(
        diagnostics, "installed", lambda: ({"pytest-cov"}, {"os"}, {"pytest-cov"})
    )
    d, rc = doctor.diagnose(tmp_path, "zh", replay=True)
    assert rc == 0 and d["replay"]["state"] == "REVIEW"
    assert "private-secret" not in json.dumps(d)
    assert d["replay"]["profile"]["removed"] == ["--cov"]
    assert d["replay"]["declared_unavailable"] == [
        {"distribution": "no-such-distribution", "groups": ["project"]}
    ]
    assert d["replay"]["unresolved"][0]["roots"] == ["packages/widget/src"]
    assert not d["replay"]["executed"] and "未运行任何测试" in doctor.render(d)
    assert (
        main(
            [
                "doctor",
                "--repo",
                str(tmp_path),
                "--replay",
                "--import-root",
                "packages/widget/src",
                "--json",
            ]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert [x["module"] for x in payload["replay"]["unresolved"]] == ["missing_external"]


def test_config_restrictions():
    assert diagnostics._declarations(
        {"requirements-test.txt": b"-r hidden.txt\npytest==9\nlocal @ https://token.invalid/\n"}
    ) == {"pytest": ["requirements-test.txt"]}
    assert diagnostics._names(b"try:\n import dependency\nexcept ImportError:pass") == set()


def test_timeout_option_validation(tmp_path, capsys):
    assert (
        main(["guard", "status", "--repo", str(tmp_path), "--json", "--total-timeout", "1"])
        == 2
    )
    assert "error" in json.loads(capsys.readouterr().out)
    assert main(["doctor", "--head", "HEAD", "--repo", str(tmp_path), "--json"]) == 2
    assert "error" in json.loads(capsys.readouterr().out)


@pytest.mark.parametrize("where", ["fresh", "fork"])
def test_consistent_runtime_events(where):
    if where == "fork" and sys.platform != "linux":
        pytest.skip("fork is Linux only")
    a, b, plan = sample()
    worker = Session(where)
    token = active.set(worker)
    try:
        with runtime.scope(1.0, "auto") as budget, runtime.phase("compensation"):
            budget.deadline = time.perf_counter() - 1
            verdict = prove._execute(a, plan, 0)
            assert verdict["problem"] == "total_timeout" and verdict["not_launched"]
            assert budget.report()["events"] == [
                {"reason": "total_timeout", "phase": "compensation"}
            ]
            assert worker.started == worker.forks == 0
    finally:
        active.reset(token)
        worker.close()


def test_failure_limit_is_acknowledged_in_both_languages():
    budget = runtime.Budget(20, "auto")
    with runtime.mutation("test-op", 0.25), runtime.phase("audit"):
        budget.stop("operator_timeout", 13)
    budget.stop("total_timeout")
    report = {"status": "NO_LOSS_OBSERVED"}
    budget.finalize(report)
    assert report["status"] == "INCONCLUSIVE" and report["limited"]
    assert "test-op" in str(runtime.notes(report))
    assert "总时间预算" in str(runtime.notes({**report, "lang": "zh"}))


def test_untrusted_preview_starts_no_budget_or_clock(tmp_path, monkeypatch):
    a, b, _ = sample()

    def bad(*args, **kwargs):
        pytest.fail("should not spawn")

    monkeypatch.setattr(Session, "run", bad)
    report = verify_pair(
        tmp_path,
        compare_contents(a, b, "old", "new"),
        ReplayPair("old", "new", a, b, 1, set()),
        (),
        Options(trace=True, total_timeout=0.2),
        False,
        time.perf_counter(),
    )
    assert (
        report["runs"] == 0
        and report["auto"]["total_timeout"] == 0.2
        and "budget" not in report
    )


def test_diagnostic_input_boundaries():
    assert diagnostics._declarations(
        {
            "setup.cfg": b"[options]\ninstall_requires=\n   cloud-thing>=2\n[options.extras_require]\ndev=\n    optional_x\n"
        }
    ) == {"cloud-thing": ["project"], "optional-x": ["dev"]}
    assert (
        diagnostics._declarations({"pyproject.toml": b"[project\ndependencies = secret"}) == {}
    )


def test_refuse_invalid_guard_settings():
    for bad in ("", "none", "slow"):
        with pytest.raises(InputError):
            validate(Plan("price.py", operator_guard=bad))
        with pytest.raises(InputError):
            check_options(Options(operator_guard=bad))


def test_doctor_git_revision_ignores_changed_worktree(tmp_path):
    import shutil

    if not shutil.which("git"):
        pytest.skip("Git required")
    git(tmp_path, "init", "-q")
    code = tmp_path / "test_x.py"
    code.write_text("import no_such_historical_package\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-m", "one", "-q")
    code.write_text("import no_such_worktree_package\n")
    d, _ = doctor.diagnose(tmp_path, replay=True, head="HEAD")
    assert d["replay"]["unresolved"][0]["module"] == "no_such_historical_package"
    d, _ = doctor.diagnose(tmp_path, replay=True)
    assert d["replay"]["unresolved"][0]["module"] == "no_such_worktree_package"


def test_long_budget_clipping_and_caps():
    with runtime.scope(300, "auto") as b, runtime.mutation("sort", 7.0):
        assert runtime.limits(100) == (42.5, "operator_timeout")
        for _ in range(120):
            b.stop("timeout")
        assert len(b.events) == runtime.MAX_STOPS and b.stops == 120
    assert not runtime.abort_reason({"valid": False, "rc": 3})
    with runtime.scope(300, "auto"):
        assert runtime.abort_reason({"valid": False, "rc": 3}) == "operator_error"
        assert runtime.abort_reason({"valid": True, "rc": 1}) is None
    with runtime.scope(300, "off"):
        assert runtime.abort_reason({"valid": False, "rc": 3}) is None
