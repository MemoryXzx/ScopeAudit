import json
import os

import pytest

from scopeaudit.collector import fingerprint

from .runner import Project
from .scenarios import samples

pytestmark = pytest.mark.integration


@pytest.mark.parametrize(
    ("case", "rule"),
    [
        ("weaker", "exact_to_type"),
        ("changed_input", "input_changed"),
        ("shadow", "duplicate_definition"),
        ("rename", "test_moved"),
        ("skip", "skip_added"),
    ],
)
def test_runtime_ast(tmp_path, case, rule):
    p = Project(tmp_path)
    p.save()
    original = p.test.stat()
    if case == "changed_input":
        assert p.check()["static"]["reused_files"] == 1
    p.source(samples[case][0])
    if case == "changed_input":
        assert original.st_size == p.test.stat().st_size
        os.utime(p.test, ns=(original.st_atime_ns, original.st_mtime_ns))
    r = p.check("--scope-html")
    assert r["static"]["reused_files"] == 0
    assert rule in [x["rule"] for x in r["static"]["findings"]], r["static"]
    if case in {"weaker", "shadow", "changed_input"}:
        assert r["assessment"]["verdict"] == "VERIFIED"
        assert r["static"]["status"] == "REVIEW"
        assert "AST  REVIEW" in p.output
    if case == "rename":
        assert r["static"]["counts"]["high"] == 0


def test_legacy_v1_baseline(tmp_path):
    p = Project(tmp_path)
    p.save()
    data = json.loads(p.baseline.read_text(encoding="utf-8"))
    data.pop("structure")
    data.pop("checksum")
    data["checksum"] = fingerprint(data)
    p.baseline.write_text(json.dumps(data), encoding="utf-8")
    r = p.check()
    assert r["assessment"]["verdict"] == "VERIFIED"
    assert r["static"]["status"] == "LEGACY"


def test_no_false_ast_deletion_on_target_subset(tmp_path):
    p = Project(tmp_path)
    (p.root / "test_other.py").write_text("def test_second(): pass")
    p.save()
    r = p.check("test_grade.py")
    assert r["static"]["unseen_files"] == 1
    assert r["static"]["reused_files"] == 1
    assert not r["static"]["findings"]
    assert r["assessment"]["verdict"] == "PARTIAL"
