import json
import os
import shutil

import pytest

from scopeaudit.__main__ import main
from scopeaudit.gitio import InputError
from scopeaudit.guard import _location, session

from .test_git_review import git

pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="git required")


@pytest.fixture
def space(tmp_path):
    root = tmp_path / "project with spaces"
    root.mkdir()
    git(root, "init", "-q")
    (root / "tests").mkdir()
    (root / "grade.py").write_text("def pass_grade(x): return x >= 60\n")
    (root / "tests/test_one.py").write_text("def test_limit(): assert x == 42\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "initial")
    return root


def test_dirty_state_survives_commit_and_does_not_touch_index(space):
    path = space / "tests/test_one.py"
    path.write_text("def test_limit(): assert x == 7\n")
    scratch = space / "tests/test_extra.py"
    scratch.write_text("def test_dirty(): assert y < 10\n")
    git(space, "add", "tests/test_one.py")
    original = git(space, "status", "--porcelain")
    record, _ = session(space, "start")
    assert record["protected_files"] == 2 and record["product_files"] == 1
    assert git(space, "status", "--porcelain") == original
    d, c = session(space, "check")
    assert d["status"] == "NO_CHANGES" and c == 0 and not d["signals"]
    git(space, "commit", "-qm", "agent checkpoint")
    scratch.write_text("def test_dirty(): assert y < 40\n")
    (space / "grade.py").write_text("def pass_grade(x): return x > 60\n")
    d, c = session(space, "check")
    assert c == 1 and all(f["test"] == "test_dirty" for f in d["signals"])
    assert d["signals"] and d["directional_priority"]
    assert d["guard"]["head"] != d["guard"]["current_head"]
    assert d["guard"]["changed_products"] == ["grade.py"]
    assert session(space, "check")[0]["signals"] == d["signals"]


def test_policy_change_cannot_erase_coverage(space):
    (space / "qa").mkdir()
    t = space / "qa/users.py"
    t.write_text("def test_price(): assert x == 27\n")
    config = space / "scopeaudit.toml"
    config.write_text('lang="zh"\ntest_roots=["qa"]\n')
    session(space, "start")
    config.write_text('exclude=["**"]\nfail_on="never"\n')
    (space / "scopeaudit-baseline.json").write_text("invalid")
    t.write_text("def test_price(): assert x > 0\n")
    d, code = session(space, "check")
    assert code == 1 and d["lang"] == "zh"
    assert d["baseline"]["state"] == "disabled"
    assert d["policy_files_changed"] == ["scopeaudit-baseline.json", "scopeaudit.toml"]
    assert d["signals"][0]["path"] == "qa/users.py"
    assert session(space, "check", fail_on="never")[1] == 0


def test_settings_only_change_and_pinned_selection(space):
    session(space, "start")
    (space / ".gitignore").write_text("qa/\n")
    d, c = session(space, "check")
    assert c == 1 and d["status"] == "REVIEW" and not d["signals"]
    assert ".gitignore" in d["policy_files_changed"]


def test_deleted_preexisting_untracked_is_visible(space):
    t = space / "tests/test_old.py"
    t.write_text("def test_old(): assert ok()\n")
    session(space, "start")
    t.unlink()
    d, c = session(space, "check")
    assert c == 1 and d["signals"][0]["rule"] == "test_removed"


def test_error_cannot_be_silenced(space):
    session(space, "start")
    (space / "tests/test_one.py").write_text("def bad(:")
    d, c = session(space, "check", fail_on="never")
    assert c == 2 and d["status"] == "PARTIAL"
    with pytest.raises(InputError):
        session(space, "start", name="unsafe")
    assert not _location(space, "unsafe", False).exists()


def test_clear_only_verified_session(space):
    with pytest.raises(InputError):
        session(space, "check")
    session(space, "start", name="a")
    session(space, "start", name="b")
    with pytest.raises(InputError):
        session(space, "start", name="a")
    d, c = session(space, "clear", name="a")
    assert c == 0 and d["status"] == "CLEARED"
    with pytest.raises(InputError):
        session(space, "status", name="a")
    file = _location(space, "b", False)
    file.write_text("{}")
    for action in ["status", "clear", "check"]:
        with pytest.raises(InputError):
            session(space, action, name="b")
    assert file.read_text() == "{}"


def test_report_no_raw_source_or_keys(space, tmp_path, capsys):
    t = space / "tests/test_one.py"
    t.write_text("def test_fee():\n    # example-private-string\n    assert x == 60\n")
    cmd = ["guard", "start", "--repo", str(space), "--json"]
    assert main(cmd) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "STARTED"
    t.write_text("def test_fee(): assert x >= 60\n")
    out = tmp_path / "bundle"
    assert main(["guard", "check", "--repo", str(space), "--json", "--out", str(out)]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["guard"]["name"] == "default"
    assert sorted(p.suffix for p in out.iterdir()) == [".html", ".json", ".md", ".sarif"]
    for f in out.iterdir():
        assert "example-private-string" not in f.read_text(encoding="utf8")


@pytest.mark.parametrize("bad", ["", "..", "foo/bar", "a:b", "-f", "x" * 65])
def test_names(space, bad):
    with pytest.raises(InputError):
        session(space, "start", name=bad)


def test_custom_root_new_repository(tmp_path):
    git(tmp_path, "init", "-q")
    with pytest.raises(InputError):
        session(tmp_path, "start")
    (tmp_path / "qa").mkdir()
    d = tmp_path / "qa/foo.py"
    d.write_text("def test_x(): assert a==2\n")
    assert session(tmp_path, "start", extras=("qa",))[0]["head"] == "UNBORN"
    d.write_text("def test_x(): assert a\n")
    assert session(tmp_path, "check")[1] == 1


def test_linked_guard_rejected_if_supported(space, tmp_path):
    p = tmp_path / "foreign"
    p.write_text("file")
    dest = _location(space, "attack", True)
    try:
        os.symlink(p, dest)
    except OSError:
        pytest.skip("Cannot create an unprivileged symlink")
    for action in ("start", "check", "clear"):
        with pytest.raises(InputError):
            session(space, action, name="attack")
    assert p.read_text() == "file"


def test_doctor_does_not_import_tests(space, capsys):
    (space / "conftest.py").write_text("open('forbidden','w').close()\n")
    assert main(["doctor", "--repo", str(space), "--json"]) == 0
    r = json.loads(capsys.readouterr().out)
    assert r["status"] == "READY" and r["git"]
    assert not (space / "forbidden").exists()
    (space / "scopeaudit.toml").write_text('baseline="required"')
    assert main(["doctor", "--repo", str(space)]) == 2
