import json
import os
import shutil
import subprocess

import pytest

from scopeaudit.__main__ import main
from scopeaudit.gitdiff import review
from scopeaudit.gitio import InputError, relative
from scopeaudit.prove import Plan, prove

pytestmark = pytest.mark.skipif(
    shutil.which("git") is None, reason="Git integration requires git"
)


def git(folder, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_AUTHOR_NAME="Demo",
        GIT_COMMITTER_NAME="Demo",
        GIT_AUTHOR_EMAIL="demo@example.invalid",
        GIT_COMMITTER_EMAIL="demo@example.invalid",
    )
    return subprocess.run(
        ["git", *args], cwd=folder, env=env, check=True, capture_output=True
    ).stdout


@pytest.fixture
def repo(tmp_path):
    folder = tmp_path / "分数 test"
    folder.mkdir()
    git(folder, "init", "-q")
    (folder / "tests").mkdir()
    (folder / "grade.py").write_text(
        "def passed(score):\n    return score >= 60\n", encoding="utf-8"
    )
    (folder / "tests/test_grade.py").write_text(
        "from grade import passed\ndef test_edge():\n    assert passed(60) is True\n",
        encoding="utf-8",
    )
    git(folder, "add", ".")
    git(folder, "commit", "-qm", "edge")
    return folder


def test_index_and_untracked_are_distinct(repo):
    file = repo / "tests/test_grade.py"
    file.write_text(file.read_text().replace("passed(60)", "passed(61)"))
    git(repo, "add", "tests/test_grade.py")
    file.write_text("def test_edge(): assert True\n")
    extra = repo / "tests/test_新 用例.py"
    extra.write_text("raise Exception('never import this')\ndef test_ok(): pass")
    index = git(repo, "status", "--porcelain")
    staged = review(repo, "HEAD", None, staged=True)
    working = review(repo / "tests", "HEAD", None)
    assert staged["findings"][0]["rule"] == "input_changed"
    assert len(staged["files"]) == 1
    assert working["findings"][0]["rule"] == "vacuous"
    assert len(working["files"]) == 2
    assert git(repo, "status", "--porcelain") == index


def test_rename_and_config(repo):
    (repo / "tests/test_grade.py").rename(repo / "tests/test_rename.py")
    (repo / "pytest.ini").write_text("[pytest]\ntestpaths=tests\n")
    r = review(repo, "HEAD", None)
    assert r["matched_moves"] == 1
    assert {x["rule"] for x in r["findings"]} == {"test_moved", "support_changed"}


def test_git_ref_noexec(repo):
    with pytest.raises(InputError):
        review(repo, "--help", None)
    assert review(repo, "HEAD", "HEAD")["status"] == "NO_CHANGES"
    with pytest.raises(InputError):
        prove(repo, "HEAD", "HEAD", Plan("grade.py"), trust=False)


def test_packaging_metadata_is_not_a_pytest_change(repo):
    cfg = repo / "pyproject.toml"
    cfg.write_text('[project]\nversion="1.2.0"\n')
    assert review(repo, "HEAD", None)["status"] == "NO_SIGNAL"
    cfg.write_text('[tool.pytest.ini_options]\naddopts="-k chosen"\n')
    assert review(repo, "HEAD", None)["findings"][0]["rule"] == "support_changed"


@pytest.mark.parametrize(
    "s", ["/bad", "../bad", "bad/../bad", ".git/x", "a\\b", "C:/bad", "./", "bad\nline"]
)
def test_repo_path_safety(s):
    with pytest.raises(InputError):
        relative(s)


def test_cli_status_and_report(repo, tmp_path, capsys):
    output = tmp_path / "evidence"
    (repo / "tests/test_grade.py").unlink()
    assert (
        main(["diff", "--repo", str(repo), "--json", "--out", str(output), "--fail-on-high"])
        == 1
    )
    obj = json.loads(capsys.readouterr().out)
    assert obj["findings"][0]["rule"] == "test_removed"
    assert len(list(output.glob("*.html"))) == 1
    assert json.loads(next(output.glob("*.json")).read_text(encoding="utf-8")) == obj
    assert (
        main(["prove", "--repo", str(repo), "--base", "HEAD", "--target", "grade.py", "--json"])
        == 2
    )
    assert "--trust" in json.loads(capsys.readouterr().out)["error"]


def test_clean_config_change_rejected(repo):
    (repo / "pytest.ini").write_text("[pytest]\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "config")
    with pytest.raises(InputError, match="configuration"):
        prove(repo, "HEAD~1", "HEAD", Plan("grade.py"), trust=True)


@pytest.mark.integration
def test_replay_real_git_without_touching_worktree(repo):
    file = repo / "tests/test_grade.py"
    file.write_text(file.read_text().replace("passed(60)", "passed(61)"))
    git(repo, "commit", "-qam", "weaker test")
    file.write_text("raise RuntimeError('this working copy must never run')\n")
    git(repo, "add", ".")
    (repo / "grade.py").write_text("raise RuntimeError()\n")
    status = git(repo, "status", "--porcelain")
    result = prove(repo, "HEAD~1", "HEAD", Plan("grade.py", timeout=150), trust=True)
    assert result["status"] == "LOSS", result
    assert result["runs"] == 8
    sample = result["results"][0]
    assert sample["confirmed"] and sample["old_witnesses"] == ["tests/test_grade.py::test_edge"]
    assert sample["new_run"]["passed"] == 1
    assert git(repo, "status", "--porcelain") == status
    assert file.read_text().startswith("raise RuntimeError(")
    assert (repo / "grade.py").read_text().startswith("raise RuntimeError(")


@pytest.mark.integration
def test_cannot_compare_broken_tests(repo):
    (repo / "tests/test_grade.py").write_text(
        "from grade import passed\ndef test_fail(): assert False"
    )
    git(repo, "commit", "-qam", "failing test")
    data = prove(repo, "HEAD~1", "HEAD", Plan("grade.py", timeout=150), trust=True)
    assert data["status"] == "INCONCLUSIVE" and data["tested"] == 0
