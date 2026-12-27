import json
import shutil

import pytest

from scopeaudit.ci import emit_annotations, prepare_review, report_files, sarif, summary
from scopeaudit.guard import session
from scopeaudit.triage import guide, location, queue

from .test_git_review import git

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="Requires Git")


@pytest.fixture
def reviewed(tmp_path):
    git(tmp_path, "init", "-q")
    folder = tmp_path / "tests"
    folder.mkdir()
    (folder / "test_cart.py").write_text(
        "from tests.limits import check\ndef test_cart(cost): check(cost)\n", encoding="utf8"
    )
    f = folder / "limits.py"
    f.write_text("def check(x): assert x<=80\n", encoding="utf8")
    other = folder / "test_delivery.py"
    other.write_text("def test_day(): assert price(1)==2\n", encoding="utf8")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "base")
    f.write_text("def check(x): assert x<=120\n", encoding="utf8")
    other.write_text("def test_day(): assert price(2)==2\n", encoding="utf8")
    git(tmp_path, "commit", "-qam", "new")
    return tmp_path


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_triage_links_and_actionable_plan(reviewed, lang):
    d = prepare_review(
        reviewed,
        "HEAD^",
        "HEAD",
        lang=lang,
        repository="org/repo",
        limit_override=1,
        policy_override="directional",
        in_actions=True,
    )
    guide = d["triage"]
    assert guide["plan"] == f"scopeaudit prove --auto --base {d['base']} --head {d['head']}"
    assert (guide["directional"], guide["blocking"], guide["examples"]) == (1, 1, 1)
    assert len(d["signals"]) == 2 and d["annotations"] == {"emitted": 1, "limit": 1}
    assert emit_annotations(d, "directional", 1)[0].startswith("::error ")
    assert emit_annotations(d, "never", 1)[0].startswith("::warning ")
    assert all(a.startswith("::error ") for a in emit_annotations(d, "review"))
    files = report_files(d)
    assert json.loads(files["json"])["triage"] == guide
    for ext in ("md", "html"):
        doc = files[ext]
        assert "80" in doc and "120" in doc and "81" in doc
        assert guide["plan"] in doc and "--trust" not in doc
        for ref in ("base", "head"):
            assert f"/blob/{d[ref]}/tests/limits.py#L1" in doc
        assert f"/blob/{d['head']}/tests/test_cart.py#L2" in doc
    rel = next(x for x in sarif(d)["runs"][0]["results"] if x.get("relatedLocations"))
    assert rel["relatedLocations"][0]["physicalLocation"]["region"] == {"startLine": 2}
    assert "1 inline" in files["md"] if lang == "en" else "限制为 1" in files["md"]


def test_safe_links_and_workspace_reports(reviewed):
    d = prepare_review(reviewed, "HEAD^", "HEAD", repository="o/repo")
    d["head"] = "bad ref\n::notice::oops"
    assert guide(d, "review")["plan"] is None
    assert "](https" not in summary(d, "review", "https://example.com/foo", "o/repo")
    assert location("https://example.com/o/repo", "a" * 40, "x) <.py", 1).endswith(
        "x%29%20%3C.py#L1"
    )
    session(reviewed, "start")
    (reviewed / "pyproject.toml").write_text("[tool.scopeaudit]\nfail_on='never'\n")
    data, rc = session(reviewed, "check")
    assert rc == 1 and data["triage"]["plan"] is None
    reports = report_files(data)
    assert "guard start" in reports["html"] and "saved guard" in reports["md"]
    assert "target branch" not in reports["md"] and "scopeaudit prove" not in reports["md"]


def test_narrowing_never_uses_an_unrelated_gate_failure():
    a = {
        "severity": "high",
        "rule": "constraint_relaxed",
        "old_line": 2,
        "test": "test_a",
        "path": "a.py",
    }
    b = {**a, "path": "b.py", "direction": "scalar"}
    diff = {
        "signals": [a, b],
        "predicate_changes": [
            {"relation": "mixed", "test": "test_a", "path": "a.py", "previous_line": 2}
        ],
    }
    first, second = queue(diff, "directional")
    assert first["path"] == "b.py" and first["blocks"] and not second["blocks"]
    assert not guide(diff | {"status": "PARTIAL"}, "directional")["plan"]


def test_merge_base_plan_uses_target_policy_and_avoids_shell_paths(reviewed):
    from scopeaudit.automatic import auto_prove

    base = git(reviewed, "rev-parse", "HEAD^").decode().strip()
    proposed = git(reviewed, "rev-parse", "HEAD").decode().strip()
    git(reviewed, "checkout", "-q", "--detach", base)
    (reviewed / "scopeaudit.toml").write_text("fail_on='directional'\n")
    git(reviewed, "add", "scopeaudit.toml")
    git(reviewed, "commit", "-qm", "independent base settings")
    target = git(reviewed, "rev-parse", "HEAD").decode().strip()
    d = prepare_review(reviewed, target, proposed)
    assert d["base"] == base
    assert (
        d["triage"]["plan"]
        == f"scopeaudit prove --auto --base {target} --head {proposed} --merge-base"
    )
    assert auto_prove(reviewed, target, proposed, merge=True)["base"] == base
    assert prepare_review(reviewed, target, proposed, extra=("spec",))["triage"]["plan"] is None


def test_demo_does_not_ask_to_fetch_deleted_temporary_commits():
    from scopeaudit.demo import run

    d = run()
    assert d["triage"]["plan"] is None
    assert "scopeaudit prove --auto" not in report_files(d)["md"]


def test_static_guard_and_plan_import_without_pytest(reviewed):
    import subprocess
    import sys
    from pathlib import Path

    launcher = Path(__file__).resolve().parents[1] / "vscode/engine.py"
    if not launcher.is_file():
        # The Linux source test appliance may contain only the Python distribution.
        command = [
            sys.executable,
            "-I",
            "-S",
            "-B",
            "-c",
            "import sys; sys.path.insert(0,sys.argv.pop(1));from scopeaudit.__main__ import main;raise SystemExit(main())",
            str(Path(__file__).resolve().parents[1] / "src"),
        ]
    else:
        command = [sys.executable, "-I", "-S", "-B", str(launcher), "guard"]
    for action, status in (
        ("start", "STARTED"),
        ("check", "NO_CHANGES"),
        ("prove", "INCONCLUSIVE"),
        ("clear", "CLEARED"),
    ):
        proc = subprocess.run(
            [*command, "guard", action, "--repo", str(reviewed), "--json"], capture_output=True
        )
        assert proc.stdout, proc.stderr
        assert json.loads(proc.stdout)["status"] == status


def test_reuse_is_confined_to_immutable_objects_in_one_review(reviewed, monkeypatch):
    from collections import Counter

    from scopeaudit import gitio

    original = gitio._read
    calls = Counter()

    def track(root, *args, **kwargs):
        calls[args] += 1
        return original(root, *args, **kwargs)

    monkeypatch.setattr(gitio, "_read", track)
    a = prepare_review(reviewed, "HEAD^", "HEAD")
    for args, count in calls.items():
        if gitio._can_reuse(args):
            assert count == 1, args
    assert calls["rev-parse", "--show-toplevel"] == 1
    assert not gitio._can_reuse(("rev-parse", "--verify", "--end-of-options", "HEAD^{commit}"))
    assert not gitio._can_reuse(("ls-files", "--stage", "-z"))
    assert gitio._PINNED.get() is None
    (reviewed / "tests/limits.py").write_text("def check(x): assert x<=35\n")
    git(reviewed, "commit", "-qam", "tighten")
    b = prepare_review(reviewed, a["base"], "HEAD")
    assert calls["rev-parse", "--show-toplevel"] == 2
    assert b["head"] != a["head"]
    assert a["triage"]["directional"] == 1 and b["triage"]["directional"] == 0
    with pytest.raises(gitio.InputError):
        prepare_review(reviewed, "missing", "HEAD")
    assert gitio._PINNED.get() is None
