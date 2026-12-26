import json
from importlib.util import find_spec

import pytest

from .runner import Project
from .scenarios import common, edge

pytestmark = pytest.mark.integration


@pytest.fixture
def app(tmp_path):
    return Project(tmp_path)


def test_disabled_has_no_effect(app):
    original = app.invoke(audit=False)
    installed = app.invoke()
    assert "2 passed" in installed and "2 passed" in original
    assert "ScopeAudit" not in installed
    assert not app.state.exists()


@pytest.mark.parametrize(
    "flags",
    [
        ["--scope-focus"],
        ["--scope-save=unit", "--scope-check=unit"],
        ["--scope-check=../outside"],
        ["--scope-save="],
        ["--scope-save=unit", "--scope-focus"],
    ],
)
def test_bad_options_before_run(app, flags):
    app.source("raise RuntimeError('test collection should not run')")
    msg = app.invoke(*flags, code=4)
    assert "scope" in msg.lower()
    assert not app.state.exists()


@pytest.mark.parametrize(
    ("flags", "code", "reason"),
    [
        (["-k", "top"], 0, "filtered_save"),
        (["test_grade.py::test_edge"], 0, "filtered_save"),
        (["--collect-only"], 0, "collection_only"),
        (["-k", "unmatched"], 5, "no_tests"),
        (["--lf"], 0, "filtered_save"),
        (["--deselect=test_grade.py::test_top"], 0, "filtered_save"),
    ],
)
def test_unusable_save(app, flags, code, reason):
    report = app.run("--scope-save=unit", *flags, code=code)
    assert report["assessment"]["reason"] == reason
    assert not app.baseline.exists()


def test_failed_baseline(app):
    app.source("def test_bad(): assert False\n")
    data = app.run("--scope-save=unit", code=1)
    assert data["assessment"]["verdict"] == "NOT_SAVED"
    assert not app.baseline.exists()


def test_missing_then_corrupt_baseline(app):
    first = app.check()
    assert first["assessment"]["reason"] == "baseline_missing"
    assert not app.baseline.exists()
    app.save()
    body = json.loads(app.baseline.read_text(encoding="utf-8"))
    body["outcomes"].pop("test_grade.py::test_edge")
    app.baseline.write_text(json.dumps(body), encoding="utf-8")
    assert app.check()["assessment"]["reason"] == "baseline_invalid"
    app.baseline.write_text("{", encoding="utf-8")
    assert app.check()["assessment"]["reason"] == "baseline_invalid"
    assert app.baseline.read_bytes() == b"{"


def test_baseline_cannot_be_overwritten(app):
    app.save()
    before = app.baseline.read_bytes()
    app.source(common)
    r = app.run("--scope-save=unit")
    assert r["assessment"]["reason"] == "baseline_exists"
    assert app.baseline.read_bytes() == before
    assert not list(app.baseline.parent.glob(".tmp-*"))


def test_context_drift(app):
    app.save()
    app.root.joinpath("pytest.ini").write_text(
        "[pytest]\npython_functions=test*\n", encoding="utf-8"
    )
    result = app.check()["assessment"]
    assert result["verdict"] == "UNKNOWN"
    assert result["differences"] == ["collection"]
    assert not result["findings"]


def test_two_local_runs_are_never_combined(app):
    app.save()
    for keyword in ["top", "edge"]:
        result = app.check("--scope-focus", "-k", keyword)
        assert result["intent"] == "focus"
        a = result["assessment"]
        assert a["reason"] == "focus" and a["verdict"] == "PARTIAL"
        assert a["counts"] == {"passed": 1, "deselected": 1}
        assert "--scope-check=unit" in a["rerun"]
    app.source(common + edge.replace("is True", "is False"))
    assert app.check("--scope-focus", "-k", "edge", code=1)["assessment"]["verdict"] == "FAILED"


def test_new_failure_still_fails(app):
    app.save()
    app.source(common + edge + "\ndef test_new(): assert False\n")
    a = app.check(code=1)["assessment"]
    assert a["verdict"] == "FAILED" and a["counts"] == {"passed": 2}
    assert a["new"] == ["test_grade.py::test_new"]
    assert a["findings"][0]["category"] == "failed"


def test_selected_file_vs_mark(app):
    sub = app.root / "tests"
    sub.mkdir()
    app.test.rename(sub / "test_grade.py")
    (sub / "test_other.py").write_text(
        "import pytest\n@pytest.mark.small\ndef test_other(): assert True\n", encoding="utf-8"
    )
    app.save("tests")
    targeted = app.check("tests/test_grade.py")["assessment"]
    assert targeted["findings"][0]["category"] == "target_subset"
    assert targeted["rerun"] == "python -m pytest tests --scope-check=unit"
    filtered = app.check("tests", "-m", "small")
    assert filtered["assessment"]["counts"] == {"passed": 1, "deselected": 2}
    assert filtered["run"]["context"]["selectors"] == ["-m"]


def test_background_and_strict_xpass(app):
    app.source(
        common
        + "@pytest.mark.skip\n"
        + edge
        + "@pytest.mark.xfail\ndef test_other(): assert False\n"
    )
    app.save()
    a = app.check()["assessment"]
    assert a["verdict"] == "VERIFIED" and a["required_total"] == 1
    app.source(common + "@pytest.mark.xfail(strict=True)\n" + edge)
    strict = app.check(code=1)
    assert strict["assessment"]["verdict"] == "FAILED"
    assert strict["outcomes"]["test_grade.py::test_edge"] == "strict_xpass"


def test_non_strict_xpass(app):
    app.save()
    app.source(common + "@pytest.mark.xfail(strict=False)\n" + edge)
    a = app.check()["assessment"]
    assert a["verdict"] == "PARTIAL"
    assert a["counts"] == {"unexpected_pass": 1, "passed": 1}


def test_no_normal_pass_no_baseline(app):
    app.source("import pytest\n@pytest.mark.skip\ndef test_skip(): pass\n")
    assert app.run("--scope-save=unit")["assessment"]["reason"] == "no_passes"
    assert not app.baseline.exists()


def test_interrupt_even_when_exit_code_is_zero(app):
    app.save()
    app.source(common + "def test_edge(): pytest.exit('intentional',returncode=0)\n")
    assessment = app.check()["assessment"]
    assert assessment["verdict"] == "INCOMPLETE"
    assert assessment["reason"] == "interrupted"


def test_interrupted_process_does_not_publish_a_partial_report(app):
    app.save()
    previous = list(app.reports.glob("*.json"))
    app.source("import os\ndef test_exit(): os._exit(17)\n")
    app.invoke("--scope-check=unit", code=17)
    assert list(app.reports.glob("*.json")) == previous


def test_ids_and_privacy(app):
    app.source(r"""
import pytest
class TestSuite:
    @pytest.mark.parametrize("value", [1,2,3], ids=["alpha","beta","/private/hidden/home"])
    def test_one(self, value):
        print("SAMPLE_PRIVATE_LOG")
        assert value
""")
    app.save()
    r = app.check("-k", "alpha or SAMPLE_SELECTOR", env={"DEMO_SECRET": "SAMPLE_SECRET_ENV"})
    assert r["assessment"]["counts"] == {"passed": 1, "deselected": 2}
    assert r["run"]["selected"] == ["test_grade.py::TestSuite::test_one[alpha]"]
    assert any("redacted-" in i for i in r["run"]["deselected"])
    serialized = json.dumps(r) + app.baseline.read_text(encoding="utf-8")
    for secret in [
        "SAMPLE_SECRET_ENV",
        "SAMPLE_SELECTOR",
        "SAMPLE_PRIVATE_LOG",
        "/private/hidden",
        str(app.root),
    ]:
        assert secret not in serialized


def test_no_output_or_trace_in_json(app):
    app.save()
    app.source(common + "def test_bad(): raise RuntimeError('SENSITIVE_ERROR_VALUE')\n")
    assert "SENSITIVE_ERROR_VALUE" not in json.dumps(app.check(code=1))


def test_max_five_visible(app):
    app.source(common + "\n".join(f"def test_x{i}(): pass" for i in range(8)))
    app.save()
    result = app.check("-k", "top")["assessment"]
    assert len(result["findings"]) == 8
    assert app.output.count("pytest_deselected") == 5


def test_explicit_module_skip(app):
    app.save()
    (app.root / "test_optional.py").write_text(
        "import pytest\npytest.skip('no module',allow_module_level=True)\n", encoding="utf-8"
    )
    r = app.check()
    assert r["run"]["collection_skips"] == ["test_optional.py"]
    assert r["assessment"]["verdict"] == "INCOMPLETE"


def test_duplicate_ids(app):
    r = app.run("--scope-save=unit", "--keep-duplicates", "test_grade.py", "test_grade.py")
    assert "duplicate_id" in r["run"]["unsupported"]
    assert not app.baseline.exists()


def test_unannounced_selection(app):
    (app.root / "conftest.py").write_text(
        "def pytest_collection_modifyitems(items): items.pop()\n", encoding="utf-8"
    )
    r = app.run("--scope-save=unit")
    assert "silent_selection" in r["run"]["unsupported"]
    assert not app.baseline.exists()


def test_io_failure_does_not_break_pytest(app):
    app.state.write_text("leave me alone", encoding="utf-8")
    msg = app.invoke("--scope-save=unit")
    assert "NOT_SAVED" in msg
    assert app.state.read_text() == "leave me alone"


@pytest.mark.skipif(find_spec("xdist") is None, reason="optional xdist integration")
def test_real_parallel_run_is_not_verified(app):
    app.save()
    r = app.check("-p", "xdist.plugin", "-n", "2")
    assert r["assessment"]["verdict"] == "UNKNOWN"
    assert "parallel" in r["run"]["unsupported"]


@pytest.mark.skipif(
    find_spec("pytest_rerunfailures") is None, reason="optional rerun integration"
)
def test_configured_reruns_are_not_verified(app):
    app.save()
    r = app.check("-p", "pytest_rerunfailures", "--reruns", "1")
    assert r["assessment"]["verdict"] == "UNKNOWN"
    assert "reruns" in r["run"]["unsupported"]
