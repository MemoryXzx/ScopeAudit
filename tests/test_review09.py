"""Check static review reuse and input freshness end to end."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scopeaudit.__main__ import main
from scopeaudit.ci import scan
from scopeaudit.file_review import FileCache
from scopeaudit.gitdiff import review
from scopeaudit.gitio import InputError

from .test_git_review import git

pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="requires git")
A = "tests/test_样例.py"
B = "tests/test_b.py"


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "with space"
    root.mkdir()
    git(root, "init", "-q")
    (root / "tests").mkdir()
    for name, src in [
        (A, "def test_first(): assert n < scale + 2\n"),
        (B, "def test_next(): assert ok\n"),
    ]:
        (root / name).write_text(src, encoding="utf8", newline="\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "start")
    return root


def test_saved_and_index_are_independent(project):
    cache = FileCache()
    f = project / A
    f.write_bytes(f.read_bytes().replace(b"+ 2", b"+ 9"))
    git(project, "add", "--", A)
    (project / B).write_text("def test_next(): assert True\n")
    first = scan(project, "HEAD", None, cache=cache)
    assert first["cache"] == {"hits": 0, "misses": 2}
    assert first["directional_priority"] and any(
        x["direction"] == "offset" for x in first["signals"]
    )
    again = scan(project, "HEAD", None, cache=cache)
    assert again["cache"] == {"hits": 2, "misses": 0}
    assert again["signals"] == first["signals"] and again["run_id"] != first["run_id"]
    saved = f.stat()
    f.write_bytes(f.read_bytes().replace(b"+ 9", b"+ 1"))
    os.utime(f, ns=(saved.st_atime_ns, saved.st_mtime_ns))
    latest = scan(project, "HEAD", None, cache=cache)
    assert latest["cache"] == {"hits": 1, "misses": 1}
    assert latest["predicate_changes"][0]["relation"] == "narrower"
    scoped = scan(project, "HEAD", None, cache=cache, focus=A)
    assert (
        scoped["focus"] == A
        and len(scoped["files"]) == 1
        and not scoped["directional_priority"]
    )
    staged = scan(project, "HEAD", None, cache=cache, staged=True)
    assert len(staged["files"]) == 1 and staged["directional_priority"]
    assert not (project / ".scopeaudit").exists()


def test_fresh_move_after_reuse(project):
    cache = FileCache()
    body = (project / A).read_bytes()
    (project / A).unlink()
    assert review(project, "HEAD", None, cache=cache)["counts"]["high"] == 1
    (project / "tests/test_moved.py").write_bytes(body)
    new = review(project, "HEAD", None, cache=cache)
    assert new["cache"]["hits"] == 1
    assert new["matched_moves"] == 1 and not new["counts"]["high"]


def test_dirty_no_signal_untracked_and_crlf(project):
    f = project / A
    f.write_bytes(f.read_bytes().replace(b"\n", b"\r\n"))
    assert review(project, "HEAD", None)["status"] == "NO_CHANGES"
    (project / "tests/test_c.py").write_text("def test_one(): assert True\n")
    result = review(project, "HEAD", None)
    assert result["files"] == [{"path": "tests/test_c.py", "change": "added"}]


def test_narrowing_is_explicit(project, tmp_path, capsys):
    (project / A).write_bytes((project / A).read_bytes().replace(b"+ 2", b"+ 5"))
    out = tmp_path / "report"
    assert (
        main(
            [
                "diff",
                "--repo",
                str(project),
                "--file",
                A,
                "--json",
                "--lang",
                "zh",
                "--out",
                str(out),
            ]
        )
        == 0
    )
    result = json.loads(capsys.readouterr().out)
    assert result["focus"] == A and result["directional_priority"]
    assert "witnesses" not in result
    assert "差值上界" in next(out.glob("*.html")).read_text(encoding="utf8")
    assert main(["diff", "--repo", str(project), "--file", A, "--fail-on-directional"]) == 1


@pytest.mark.parametrize(
    "p",
    ["../escape.py", "missing/test_file.py", "not-a-test.py", "tests/../x.py", "tests/a.txt"],
)
def test_bad_focus_not_misreported_as_clean(project, p):
    with pytest.raises(InputError):
        review(project, "HEAD", None, focus=p)


def test_reused_snapshot_does_not_suppress_skips(project):
    (project / "test_added.py").write_text("@pytest.mark.skip\ndef test_skip(): assert ok\n")
    git(project, "add", ".")
    git(project, "commit", "-qm", "skip")
    cache = FileCache()
    assert review(project, "HEAD", None, snapshot=True, cache=cache)["status"] == "NO_SIGNAL"
    diff = review(project, "HEAD~1", "HEAD", cache=cache)
    assert diff["cache"]["hits"] == 1
    assert diff["findings"][0]["rule"] == "skip_added"


def test_cli_without_pytest_site(project):
    src = Path(__file__).resolve().parents[1] / "src"
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            "-B",
            "-c",
            "import sys;sys.path.insert(0,sys.argv.pop(1));from scopeaudit.__main__ import main; assert 'pytest' not in sys.modules; raise SystemExit(main())",
            str(src),
            "diff",
            "--repo",
            str(project),
            "--json",
        ],
        capture_output=True,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["status"] == "NO_CHANGES"


def test_oversize_pair_budget_independent(project, monkeypatch):
    (project / A).write_text("def test_first(): assert n < scale + 3\n")
    git(project, "add", ".")
    git(project, "commit", "-qm", "updated")
    monkeypatch.setattr("scopeaudit.gitio.MAX_BYTES", 44)
    assert review(project, "HEAD~1", "HEAD")["directional_priority"]
    monkeypatch.setattr("scopeaudit.gitio.MAX_BYTES", 10)
    with pytest.raises(InputError):
        review(project, "HEAD~1", "HEAD")
