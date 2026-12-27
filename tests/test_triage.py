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
