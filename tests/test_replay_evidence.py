"""Tiny end-to-end cases for ambiguous child work and repeated call events."""

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from scopeaudit import _selection_probe

from .runner import Project


@pytest.mark.integration
@pytest.mark.skipif(not hasattr(pytest, "SubtestReport"), reason="native pytest subtests")
@pytest.mark.parametrize(("mode", "invalid"), [("pass", False), ("fail", True), ("skip", True)])
def test_replay_separates_native_subtests_from_duplicates(tmp_path, mode, invalid):
    action = {
        "pass": "self.assertTrue(True)",
        "fail": "self.fail()",
        "skip": "self.skipTest('x')",
    }[mode]
    test = tmp_path / "test_mix.py"
    test.write_text(f"""import unittest
class TestBatch(unittest.TestCase):
    def test_sub(self):
        for n in range(2):
            with self.subTest(n=n):
                {action}

def test_broken():
    assert 0
""")
    out = tmp_path / "probe.json"
    exe = Path(_selection_probe.__file__).resolve()
    p = subprocess.run(
        [sys.executable, "-B", exe, out, test.name],
        cwd=tmp_path,
        timeout=90,
        capture_output=True,
    )
    assert p.returncode == 1
    res = json.loads(out.read_bytes())
    assert res["invalid"] is invalid
    assert res["calls"]["test_mix.py::test_broken"] == "failed"
    assert set(res["selected"]) == set(res["calls"])


def test_duplicate_parent_report_still_invalid():
    listener = _selection_probe.Probe()
    report = SimpleNamespace(
        when="call", nodeid="test.py::test_x", outcome="passed", skipped=False
    )
    listener.pytest_runtest_logreport(report)
    assert not listener.invalid
    listener.pytest_runtest_logreport(report)
    assert listener.invalid


@pytest.mark.integration
@pytest.mark.parametrize("trace", [False, True])
def test_worker_execution_keeps_file_evidence(tmp_path, trace):
    app = Project(tmp_path)
    product = tmp_path / "grade.py"
    product.write_text("def cost():\n    return 1\n")
    app.source("""from concurrent.futures import ThreadPoolExecutor
from grade import cost

def test_direct():
    assert cost() > 0

def test_in_worker():
    with ThreadPoolExecutor(1) as ex:
        assert ex.submit(cost).result()==1

def test_unrelated():
    assert True
""")
    (tmp_path / "test_anchor.py").write_text("def test_anchor():pass\n")
    app.save(*(["--scope-trace"] if trace else []))
    product.write_text("def cost():\n    return 2\n")
    selection = app.check("-k", "test_anchor")["selection"]
    assert "test_grade.py::test_direct" in selection["candidates"]
    assert "test_grade.py::test_in_worker" in selection["candidates"]
    assert "test_grade.py::test_unrelated" in selection["deferred"]
