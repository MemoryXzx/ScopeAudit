"""Contract tests for local, editor and PR reviews."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scopeaudit.__main__ import main
from scopeaudit.ci import gate, sarif, scan, summary
from scopeaudit.file_review import FileCache
from scopeaudit.gitio import InputError
from scopeaudit.issues import decode
from scopeaudit.project import BASELINE, CONFIG, settings

from .test_git_review import git

requires_git = pytest.mark.skipif(not shutil.which("git"), reason="Git required")


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "示例 repo"
    r.mkdir()
    git(r, "init", "-q")
    for name, src in [
        ("qa/cart.py", "def test_money(): assert balance == 9\n"),
        ("tests/test_alpha.py", "def test_a(): assert True\n"),
        ("tests/test_beta.py", "def test_b(): assert total == 3\n"),
        ("tests/generated/test_response.py", "def test_a(): assert x\n"),
    ]:
        path = r / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(src, encoding="utf8")
    git(r, "add", ".")
    git(r, "commit", "-qm", "initial")
    return r


@pytest.mark.parametrize(
    "src",
    [
        "version = 2",
        "version = true",
        'ignore = "skip_added"',
        'ignore = ["parse_error"]',
        'test_roots = ["../qa"]',
        'test_roots = ["/qa"]',
        'test_roots = [""]',
        "test_roots = [42]",
        'exclude = ["tests/**bad"]',
        'exclude = ["../file"]',
        'ignore = ["no_such_rule"]',
        "per_file_ignores = true",
        "max_annotations = false",
        "max_annotations = 101",
        'fail_on = "every"',
        'baseline = "magic"',
        "trust = true",
        'plugins = ["untrusted"]',
        "arbitrary = true",
        "ignore = [",
    ],
)
def test_invalid_schema(src):
    with pytest.raises(InputError):
        settings({CONFIG: src.encode()})


def test_config_precedence_and_patterns():
    py = b'[tool.scopeaudit]\nfail_on="high"\n'
    c = settings({"pyproject.toml": py})
    assert c.fail_on == "high"
    config = b'fail_on="review"\nexclude=["**/generated/**","test_*"]\n[per_file_ignores]\n"tests/*.py"=["vacuous"]'
    c = settings({"pyproject.toml": py, CONFIG: config})
    assert c.source == CONFIG and c.fail_on == "review"
    assert c.excludes("generated/a.py") and c.excludes("tests/code/generated/data/q.py")
    assert c.excludes("test_file") and not c.excludes("dir/test_file")
    assert c.ignores("tests/a.py", "vacuous") and not c.ignores("tests/unit/a.py", "vacuous")


@pytest.mark.parametrize(
    "raw",
    [
        b"{}",
        b"invalid",
        b'{"schema":"scopeaudit.static/1","mode":"snapshot","counts":{"f":1}}',
        b'{"schema":"scopeaudit.static/1","mode":"snapshot","counts":{},"counts":{}}',
        b'{"schema":"scopeaudit.static/1","mode":"unknown","counts":{}}',
    ],
)
def test_broken_baseline(raw):
    with pytest.raises(InputError):
        decode(raw)


@requires_git
def test_init_config_and_no_overwrite(root, capsys):
    assert main(["init", "--repo", str(root)]) == 0
    raw = (root / CONFIG).read_bytes()
    assert main(["init", "--repo", str(root)]) == 2 and (root / CONFIG).read_bytes() == raw
    capsys.readouterr()
    assert main(["config", "--repo", str(root), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["settings"]["source"] == CONFIG


@requires_git
def test_project_diff_and_explicit_overrides(root, capsys):
    (root / CONFIG).write_text(
        'test_roots=["qa"]\nexclude=["tests/generated/**"]\nfail_on="directional"\n'
    )
    (root / "qa/cart.py").write_text("def test_money(): assert balance >= 9\n")
    (root / "tests/generated/test_response.py").write_text("def test_a(): assert True\n")
    args = ["diff", "--repo", str(root), "--json"]
    assert main(args) == 1
    r = json.loads(capsys.readouterr().out)
    assert [x["path"] for x in r["files"]] == ["qa/cart.py"]
    assert main([*args, "--fail-on", "never"]) == 0
    assert main([*args, "--no-config"]) == 0
    assert main([*args, "--file", "tests/generated/test_response.py"]) == 2


@requires_git
def test_ignore_widening_hides_corresponding_priority(root):
    (root / "tests/test_beta.py").write_text("def test_b(): assert total >= 3\n")
    c = FileCache()
    d = scan(root, "HEAD", None, cache=c)
    rule = d["signals"][0]["rule"]
    assert gate(d, "directional") == 1
    (root / CONFIG).write_text(f'[per_file_ignores]\n"tests/test_beta.py"=["{rule}"]\n')
    q = scan(root, "HEAD", None, cache=c)
    assert q["cache"]["hits"] == 1 and q["baseline"]["ignored"] == 1
    assert not q["signals"] and not q["directional_priority"] and gate(q, "review") == 0
    assert not q["predicate_changes"] and q["ignored"][0]["rule"] == rule
    (root / "tests/test_beta.py").write_text("def broken(:\n")
    q = scan(root, "HEAD", None)
    assert q["status"] == "PARTIAL" and gate(q, "never") == 2


def commit(root):
    git(root, "add", ".")
    git(root, "commit", "-qm", "updated")


@requires_git
def test_snapshot_multiset_reopen_and_force(root):
    args = ["baseline", "create", "--repo", str(root)]
    check = ["baseline", "check", "--repo", str(root)]
    assert main(args) == 0
    old = (root / BASELINE).read_bytes()
    assert b"test_alpha" not in old and b"assert True" not in old
    assert main(args) == 2 and (root / BASELINE).read_bytes() == old
    assert main(check) == 0
    path = root / "tests/test_alpha.py"
    path.write_text("\n\n# moved\ndef test_a():\n    assert True\n")
    commit(root)
    assert main(check) == 0
    path.write_text("def test_a():\n    assert True\n    assert True\n")
    commit(root)
    result = scan(root, "HEAD", "HEAD", snapshot=True)
    assert result["baseline"]["new"] == result["baseline"]["known"] == 1
    assert len(result["findings"]) == 1 and main(check) == 1
    assert main([*args, "--force"]) == 0 and main(check) == 0
    path.write_text("def test_a(): assert 3\n")
    commit(root)
    r = scan(root, "HEAD", None, snapshot=True)
    assert r["baseline"]["known"] == 0 and r["baseline"]["unmatched"] == 2 and main(check) == 1
    assert main([*args, "--force"]) == 0
    assert (
        main(["diff", "--snapshot", "--no-baseline", "--repo", str(root), "--fail-on", "high"])
        == 1
    )


@requires_git
def test_diff_baseline_scoped_and_new_change_kept(root):
    p = root / "tests/test_beta.py"
    p.write_text("def test_b(): assert total >= 3\n")
    args = ["baseline", "create", "--base", "HEAD", "--repo", str(root)]
    assert main(args) == 0
    d = scan(root, "HEAD", None)
    assert d["baseline"]["known"] == 1 and gate(d, "directional") == 0 and not d["signals"]
    p.write_text("\n# metadata\ndef test_b(): assert total >= 3\n")
    assert scan(root, "HEAD", None)["baseline"]["known"] == 1
    p.write_text("def test_b(): assert total >= 2\n")
    assert scan(root, "HEAD", None)["baseline"]["new"] == 1
    assert main(["baseline", "check", "--repo", str(root)]) == 2
    assert scan(root, "HEAD", None, snapshot=True)["baseline"]["state"] == "different_mode"


@requires_git
def test_partial_and_invalid_baseline_never_hide(root):
    args = ["baseline", "create", "--repo", str(root)]
    (root / BASELINE).write_text("not json")
    assert main([*args, "--force"]) == 2 and (root / BASELINE).read_text() == "not json"
    with pytest.raises(InputError):
        scan(root, "HEAD", None, snapshot=True)
    (root / BASELINE).unlink()
    (root / CONFIG).write_text('baseline="required"')
    assert main(["config", "--repo", str(root)]) == 2
    p = root / "tests/test_beta.py"
    p.write_text("def test_bad(:")
    commit(root)
    assert main(args) == 2 and not (root / BASELINE).exists()


@requires_git
def test_workflow_uses_base_not_proposed_policy(root, tmp_path):
    (root / CONFIG).write_text('fail_on="directional"\nmax_annotations=1\ntest_roots=["qa"]\n')
    commit(root)
    git(root, "tag", "trusted")
    (root / CONFIG).write_text('fail_on="never"\nexclude=["**"]')
    (root / BASELINE).write_text("invalid PR-controlled content")
    (root / "qa/cart.py").write_text("def test_money(): assert balance >= 9\n")
    commit(root)
    env = {
        **os.environ,
        "GITHUB_WORKSPACE": str(tmp_path),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
        "GITHUB_OUTPUT": str(tmp_path / "outputs"),
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_REPOSITORY": "example/repo",
        "SA_PATH": root.name,
        "SA_BASE": "trusted",
        "SA_HEAD": "HEAD",
        "SA_FAIL_ON": "",
        "SA_LIMIT": "",
    }
    script = Path(__file__).resolve().parents[1] / "tools/ci_review.py"
    run = subprocess.run(
        [sys.executable, "-I", "-S", "-B", "-X", "utf8", str(script), "--workflow"],
        env=env,
        cwd=root,
        capture_output=True,
    )
    assert run.returncode == 1, run.stderr
    output = dict(
        s.split("=", 1) for s in (tmp_path / "outputs").read_text(encoding="utf8").splitlines()
    )
    dest = Path(output["report-path"])
    r = json.loads((dest / "review.json").read_bytes())
    assert r["policy"]["fail_on"] == "directional" and output["new"] == "1"
    assert set(r["policy_files_changed"]) == {CONFIG, BASELINE}
    assert r["policy"]["revision"] == git(root, "rev-parse", "trusted").decode().strip()
    assert "https://github.com/example/repo/blob/" in (dest / "review.md").read_text(
        encoding="utf8"
    )
    assert len(json.loads((dest / "review.sarif").read_bytes())["runs"][0]["results"]) == 1
    assert not (root / "review.html").exists()


@requires_git
def test_links_and_sarif_for_removed_tests(root):
    (root / "tests/test_beta.py").unlink()
    d = scan(root, "HEAD", None)
    locations = sarif(d)["runs"][0]["results"][0].get("locations")
    assert locations is None
    assert d["base"] in summary(d, "never", "https://github.com", "org/repo")
    assert "https://" not in summary(d, "never", "https://bad.host/attack", "org/repo")


@requires_git
def test_helper_baseline_respects_bound_and_body(root):
    path = root / "tests/test_beta.py"
    src = "def valid(x):\n    return x <= 3\ndef test_b(value):\n    assert valid(value)\n"
    path.write_text(src)
    commit(root)
    path.write_text(src.replace("3", "5"))
    q = scan(root, "HEAD", None)
    assert q["directional_priority"]
    (notice,) = q["signals"]
    assert notice["helper"] == "valid" and notice["call_line"] == 4 and notice["line"] == 2
    assert main(["baseline", "create", "--base", "HEAD", "--repo", str(root)]) == 0
    path.write_text("\n" + src.replace("3", "5"))
    d = scan(root, "HEAD", None)
    assert d["baseline"]["known"] == 1 and gate(d, "directional") == 0
    path.write_text(src.replace("3", "8"))
    d = scan(root, "HEAD", None)
    assert d["baseline"]["known"] == 0 and gate(d, "directional") == 1


@requires_git
def test_local_bound_renews_alert(root):
    path = root / "tests/test_beta.py"
    src = "def test_num(n):\n    cap=3\n    assert n <= cap\n"
    path.write_text(src)
    commit(root)
    path.write_text(src.replace("3", "8"))
    assert main(["baseline", "create", "--base", "HEAD", "--repo", str(root)]) == 0
    d = scan(root, "HEAD", None)
    assert d["baseline"]["known"] == 1 and gate(d, "directional") == 0
    path.write_text(src.replace("3", "12"))
    d = scan(root, "HEAD", None)
    assert d["baseline"]["known"] == 0 and gate(d, "directional") == 1


@requires_git
@pytest.mark.parametrize("mode", ["auto", "required"])
def test_pr_combines_snapshot_and_diff(root, mode):
    from scopeaudit.ci import review_pr

    (root / CONFIG).write_text(f'baseline="{mode}"\nfail_on="directional"')
    assert main(["baseline", "create", "--repo", str(root)]) == 0
    commit(root)
    base = git(root, "rev-parse", "HEAD").decode().strip()
    (root / "tests/test_beta.py").write_text("def test_b(): assert total >= 3\n")
    (root / "tests/test_new.py").write_text("def test_fail(): assert (p for p in rows)\n")
    (root / CONFIG).write_text('exclude=["**"]')
    (root / BASELINE).write_text("not valid")
    commit(root)
    head = git(root, "rev-parse", "HEAD").decode().strip()
    d = review_pr(root, base, head, merge_base=True)
    assert d["inventory"]["files"] >= 3
    assert d["baseline"]["known"] == 1
    assert d["baseline"]["new"] == 2
    assert sum(s["rule"] == "generator_assert" for s in d["signals"]) == 1
    assert d["directional_priority"] and gate(d, "directional") == 1
    assert d["status"] == "REVIEW"
    assert "snapshot files" in summary(d, "directional")
    assert "额外比对快照" in summary(
        review_pr(root, base, head, merge_base=True, lang="zh"), "directional"
    )


@requires_git
def test_pr_snapshot_no_unexpected_changes(root):
    from scopeaudit.ci import review_pr

    assert main(["baseline", "create", "--repo", str(root)]) == 0
    commit(root)
    head = git(root, "rev-parse", "HEAD").decode().strip()
    result = review_pr(root, head, head, merge_base=True)
    assert result["baseline"]["known"] == 1 and result["baseline"]["new"] == 0
    assert result["status"] == "NO_CHANGES" and not result["signals"]
    assert gate(result, "review") == 0


def test_portable_baseline_shape():
    import ast

    from scopeaudit.facts import sig

    fn = ast.parse("def test_x(words): assert (w in words for w in words)").body[0]
    assert sig(fn) == "ec4703e8c00493a0d4678b93"
    assert sig(fn.body[0]) == "3253c2219c872d9ce0078bb0"
    assert sig(fn.args) == "b2728cba15bf1bb72794d1a9"
    assert sig(ast.parse("def f(*, x=3, y): pass")) != sig(ast.parse("def f(*, x, y=3): pass"))
    assert sig(ast.parse("assert x == True")) != sig(ast.parse("assert x == 1"))


@requires_git
def test_sarif_and_html_include_evidence_safely(root):
    from scopeaudit.review_report import html_report

    p = root / "tests/test_beta.py"
    p.write_text("def test_b(): assert total >= 3\n")
    q = scan(root, "HEAD", None)
    q["signals"][0]["message"] = "<input onfocus=alert(0)>"
    q["repository"] = "javascript:bad"
    raw = html_report(q)
    assert "<input" not in raw and 'javascript:bad" target' not in raw
    assert "&lt;input" in raw
    assert "default-src 'none'" in raw
    assert "scopeaudit/v1" in sarif(q)["runs"][0]["results"][0]["partialFingerprints"]
