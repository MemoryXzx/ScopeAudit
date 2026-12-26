import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scopeaudit.ci import emit_annotations, escape_command, gate, md, scan
from scopeaudit.gitio import InputError

from .test_git_review import git

pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="requires git")
BOOT = Path(__file__).resolve().parents[1] / "tools" / "ci_review.py"


@pytest.fixture
def branches(tmp_path):
    p = tmp_path / "source"
    p.mkdir()
    git(p, "init", "-q")
    file = p / "test_中文,x%0A.py"
    file.write_text("def test_main():\n    assert score == 60\n", encoding="utf8")
    git(p, "add", ".")
    git(p, "commit", "-qm", "common")
    git(p, "tag", "base")
    file.write_text("def test_main():\n    assert score\n", encoding="utf8")
    (p / "sitecustomize.py").write_text("open('imported', 'w').close()\n")
    (p / "conftest.py").write_text("raise RuntimeError('must never import me')\n")
    (p / "scopeaudit.py").write_text("raise AssertionError\n")
    git(p, "add", ".")
    git(p, "commit", "-qm", "edit")
    git(p, "tag", "proposed")
    git(p, "checkout", "-q", "--detach", "base")
    (p / "test_extra.py").write_text("def test_new(): assert False\n")
    git(p, "add", ".")
    git(p, "commit", "-qm", "unrelated")
    git(p, "tag", "target")
    return p


def test_scan_uses_common_ancestor(branches):
    r = scan(branches, "target", "proposed", merge_base=True)
    assert r["base"] == git(branches, "rev-parse", "base").decode().strip()
    assert "test_extra.py" not in str(r)
    assert r["directional_priority"] and r["counts"]["high"] == 1
    assert gate(r, "never") == 0
    assert gate(r, "high") == gate(r, "directional") == gate(r, "review") == 1
    assert emit_annotations(r, "never", 0) == []
    assert (
        "%2C" in emit_annotations(r, "high", 1)[0]
        and "%250A" in emit_annotations(r, "high", 1)[0]
    )
    with pytest.raises(InputError):
        gate(r, "arbitrary")


def test_partial_even_when_default_is_advisory(branches):
    (branches / "test_broken.py").write_text("def test_invalid(:")
    assert gate(scan(branches, "HEAD", None), "never") == 2


def test_command_escapes():
    assert escape_command("%\r\n:,", property_value=True) == "%25%0D%0A%3A%2C"
    assert "\n" not in md("a\n# rogue|<code>\x60")
    assert "<code>" not in md("<code>")


@pytest.mark.parametrize(
    "policy,code", [("never", 0), ("high", 1), ("directional", 1), ("review", 1), ("fail", 2)]
)
def test_workflow_uses_stdlib_only(branches, policy, code):
    folder = branches.parent
    env = {
        **os.environ,
        "GITHUB_WORKSPACE": str(folder),
        "GITHUB_OUTPUT": str(folder / "outputs"),
        "GITHUB_STEP_SUMMARY": str(folder / "summary.md"),
        "RUNNER_TEMP": str(folder),
        "SA_PATH": "source",
        "SA_MERGE_BASE": "true",
        "SA_HEAD": "proposed",
        "SA_BASE": "target",
        "SA_FAIL_ON": policy,
        "SA_LIMIT": "10",
        "PYTHONPATH": str(branches),
    }
    git(branches, "checkout", "-q", "--detach", "proposed")
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-B", "-X", "utf8", str(BOOT), "--workflow"],
        cwd=branches,
        env=env,
        capture_output=True,
    )
    assert result.returncode == code, result.stderr
    assert not (branches / "imported").exists()
    if code != 2:
        rows = dict(
            k.split("=", 1)
            for k in (folder / "outputs").read_text(encoding="utf8").splitlines()
        )
        assert int(rows["gate"]) == code and rows["status"] == "REVIEW"
        dest = Path(rows["report-path"])
        assert dest.is_relative_to(folder)
        assert json.loads((dest / "review.json").read_bytes())["signals"]
        assert "REVIEW" in (folder / "summary.md").read_text(encoding="utf8")
        assert (dest / "review.html").is_file()


def test_removed_file_does_not_get_a_fake_current_line(branches):
    (branches / "test_extra.py").unlink()
    r = scan(branches, "HEAD", None)
    assert r["signals"][0]["deleted"]
    assert "file=" not in emit_annotations(r, "never")[0]
    assert r["signals"][0]["old_line"] == 1
