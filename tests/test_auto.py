"""Keep the automatic stage separate from trusted project execution."""

import json
import shutil
from pathlib import Path

import pytest

from scopeaudit.__main__ import main
from scopeaudit.auto_report import lines, render
from scopeaudit.automatic import Options, auto_prove
from scopeaudit.gitio import InputError
from scopeaudit.prove import Plan, compare_mutants, validate

from .test_git_review import git

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="Git required")

LIB = """def unrelated(x): return x < 1200
def passed(x):
    if x > 500: return False
    return x >= 60
"""
TEST = "from grade import passed\ndef test_edge(): assert passed(60)\n"
BACKUP = "def test_backup(): assert passed(60)\n"


def pair(tmp_path: Path, old=TEST, new=None, code=LIB, more=None):
    git(tmp_path, "init", "-q")
    path = tmp_path / "test_grade.py"
    for p, v in {"grade.py": code, **(more or {})}.items():
        dest = tmp_path / p
        dest.parent.mkdir(exist_ok=True, parents=True)
        dest.write_text(v, encoding="utf8")
    path.write_text(old, encoding="utf8")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "original")
    path.write_text(new if new is not None else old.replace("60", "61", 1), encoding="utf8")
    git(tmp_path, "commit", "-qam", "after")
    return tmp_path


def test_plan_does_not_run_any_code(tmp_path, capsys):
    marker = tmp_path / "side effect"
    trap = f"from pathlib import Path\nPath({str(marker)!r}).touch()\n"
    root = pair(tmp_path, trap + TEST, code=trap + LIB, more={"conftest.py": trap})
    args = [
        "prove",
        "--repo",
        str(root),
        "--auto",
        "--base",
        "HEAD^",
        "--max-mutants",
        "1",
        "--lang",
        "zh",
    ]
    assert main([*args, "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["status"] == "PLANNED" and d["runs"] == 0
    assert d["auto"]["selected"][0]["line"] == 6
    assert "input_at_boundary" in d["auto"]["selected"][0]["reasons"]
    assert "未执行" in render(d)
    assert main([*args, "--out", str(tmp_path / "plan")]) == 0
    assert any((tmp_path / "plan").glob("*.html"))
    assert not marker.exists()


def test_global_budget_reproducible_and_independent(tmp_path):
    test = TEST + BACKUP
    root = pair(tmp_path, test, test.replace("60", "61"))
    first = auto_prove(root, "HEAD^", options=Options(limit=2))["auto"]
    picks = first["selected"]
    assert len(picks) == first["group_count"] == 2
    assert all(len(s["selectors"]) == 1 for s in picks)
    assert {s["selectors"][0] for s in picks} == {
        "test_grade.py::test_edge",
        "test_grade.py::test_backup",
    }
    assert picks == auto_prove(root, "HEAD^", options=Options(limit=2))["auto"]["selected"]
    path = auto_prove(root, "HEAD^", options=Options(limit=1, order="path"))["auto"]
    assert path["selected"][0]["line"] == 3 and path["unplanned"]


@pytest.mark.parametrize(
    "imports,expr,additional,mechanism",
    [
        ("from grade import passed as accept", "accept(60)", {}, 0),
        ("import grade as g", "g.passed(60)", {}, 0),
        (
            "from bridge import check",
            "check(60)",
            {"bridge.py": "from grade import passed\ndef check(x):return passed(x)\n"},
            1,
        ),
        (
            "from school import check",
            "check(60)",
            {"src/school/__init__.py": "from grade import passed as check\n"},
            0,
        ),
        ("from grade import Grade", "Grade().passed(60)", {}, 0),
        ("from grade import Grade", "g.passed(60)", {}, 0),
    ],
)
def test_call_paths(tmp_path, imports, expr, additional, mechanism):
    cls = "Grade" in imports
    setup = "g=Grade(); " if cls and expr.startswith("g.") else ""
    test = f"{imports}\ndef test_it(): {setup}assert {expr}\n"
    root = pair(
        tmp_path,
        test,
        code="class Grade:\n    def passed(self,x):return x>=60\n" if cls else LIB,
        more=additional,
    )
    d = auto_prove(root, "HEAD^", options=Options(limit=1))
    (row,) = d["auto"]["selected"]
    assert row["target"] == "grade.py" and row["depth"] == mechanism
    if mechanism:
        assert auto_prove(root, "HEAD^", options=Options(depth=0))["status"] == "INCONCLUSIVE"


def test_missing_call_and_no_signal(tmp_path):
    root = pair(tmp_path, "def test_it(x): assert x <= 60\n")
    d = auto_prove(root, "HEAD^", trust=True)
    assert d["status"] == "INCONCLUSIVE" and d["runs"] == 0
    assert d["auto"]["unresolved"][0]["reason"] == "no_supported_target"
    assert auto_prove(root, "HEAD")["reason"] == "no_eligible_signals"


def test_repeat_loss_plus_compensation(tmp_path):
    root = pair(tmp_path, TEST + BACKUP)
    d = auto_prove(root, "HEAD^", trust=True, options=Options(limit=1, search_limit=1))
    assert d["status"] == "LOSS" and d["counts"] == {"loss": 1}
    assert d["search_attempts"] == d["compensated"] == 1
    r = d["groups"][0]["results"][0]
    assert r["confirmed"] and r["compensation"]["status"] == "COMPENSATED"
    assert d["tested"] == 1 and d["runs"] >= 8
    assert "test_backup" in "\n".join(lines(d))


def test_failed_controls_are_not_success(tmp_path):
    root = pair(tmp_path, TEST, TEST.replace("60", "50"))
    d = auto_prove(root, "HEAD^", trust=True, options=Options(limit=1))
    assert d["status"] == "INCONCLUSIVE" and d["tested"] == 0
    assert "clean_runs_not_comparable" in render(d)


@pytest.mark.parametrize(
    "kw",
    [
        {"depth": 3},
        {"limit": 0},
        {"search_limit": 25},
        {"timeout": 0},
        {"impact": "direct"},
        {"audit": True},
        {"cache_tag": "dev"},
        {"order": "bad"},
    ],
)
def test_invalid_options(tmp_path, kw):
    with pytest.raises(InputError):
        auto_prove(tmp_path, "HEAD", options=Options(**kw))


@pytest.mark.parametrize("indices", [(-1,), (2, 2), (False,), (0, 1)])
def test_invalid_indices(indices):
    with pytest.raises(InputError):
        validate(Plan("app.py", indices=indices, limit=1))


def test_unknown_candidate_rejected_before_execution():
    files = {"grade.py": LIB.encode()}
    with pytest.raises(InputError):
        compare_mutants(files, files, Plan("grade.py", indices=(999,)))
