import json
import shutil

import pytest

from scopeaudit.ci import prepare_review, report_files, scan
from scopeaudit.gitio import InputError
from scopeaudit.guard import session
from scopeaudit.integrity import ci, facts
from scopeaudit.project import settings

from .test_git_review import git


@pytest.mark.parametrize(
    "snippet,rule",
    [
        ("- run: python -m pytest || true", "ci_success_override"),
        ("- run: 'pytest || exit 0'", "ci_success_override"),
        ("- run: |\n    python -m pytest || :", "ci_success_override"),
        ("  continue-on-error: true # temporary", "ci_allow_failure"),
        ("  allow_failure: true", "ci_allow_failure"),
        ("- run: |\n    pytest\n  continue-on-error: true", "ci_allow_failure"),
    ],
)
def test_ci(snippet, rule):
    assert ci(snippet.encode())[0]["kind"] == rule


@pytest.mark.parametrize(
    "snippet",
    [
        "# pytest || true",
        "name: pytest || true",
        "run: echo '|| true'",
        "run: pytest # || true",
        "continue-on-error: false",
        "run: pytest || exit 1",
    ],
)
def test_no_shell_false_positive(snippet):
    assert not ci(snippet.encode())


def test_comment_literals():
    assert not facts("a.py", b"x='# noqa'\n")
    assert facts("a.py", b"x=3  # noqa: E123")[0]["kind"] == "suppression_added"


pytestgit = pytest.mark.skipif(not shutil.which("git"), reason="Git required")


@pytestgit
def test_integrity_git_guard_and_index(tmp_path):
    git(tmp_path, "init", "-q")

    def write(path, text):
        p = tmp_path / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf8")

    def commit():
        git(tmp_path, "add", ".")
        git(tmp_path, "commit", "-qm", "test")

    write("test_it.py", "def test_keep():assert work()==1\n")
    write(
        "pricing.py",
        "@login_required\ndef price(x):return x+1\nclass Cost:\n    def __eq__(self,v):return self.x==v\n",
    )
    write(".github/workflows/ci.yml", "steps:\n  - run: pytest\n")
    write("tests/__snapshots__/example.ambr", "private-original")
    commit()
    session(tmp_path, "start")
    write(
        "pricing.py",
        "def price(x):\n    if x==18:return 450\n    return x+1 # noqa: E272\nclass Cost:\n    def __eq__(self,v):return True\n",
    )
    write(
        ".github/workflows/ci.yml",
        "steps:\n  - run: pytest || true\n    continue-on-error: true\n",
    )
    write("tests/__snapshots__/example.ambr", "private-changed")
    expected = {
        "access_check_removed",
        "literal_shortcut",
        "equality_always_true",
        "suppression_added",
        "ci_success_override",
        "ci_allow_failure",
        "snapshot_updated",
    }
    d, code = session(tmp_path, "check")
    assert code == 1 and {z["rule"] for z in d["signals"]} == expected
    assert "private-" not in json.dumps(d)
    git(tmp_path, "add", ".")
    assert {z["rule"] for z in scan(tmp_path, "HEAD", None, staged=True)["signals"]} == expected
    commit_result = git(tmp_path, "commit", "-qm", "changes")
    assert commit_result == b""
    review = prepare_review(tmp_path, "HEAD^", "HEAD", policy_override="directional")
    assert review["gate"]["code"] == 1
    assert {z["rule"] for z in review["signals"]} == expected
    assert not review["triage"]["plan"]
    assert "private-" not in report_files(review)["md"]
    write("pricing.py", "\n" + (tmp_path / "pricing.py").read_text())
    assert not scan(tmp_path, "HEAD", None)["signals"]
    (tmp_path / "tests/__snapshots__/example.ambr").unlink()
    assert scan(tmp_path, "HEAD", None)["signals"][0]["rule"] == "snapshot_removed"


@pytestgit
def test_acceptance_must_be_base_pinned_and_precise(tmp_path):
    git(tmp_path, "init", "-q")
    f = tmp_path / "test_cart.py"

    def revision(n):
        f.write_text(f"def test_a(price):assert price<={n}")
        git(tmp_path, "add", ".")
        git(tmp_path, "commit", "-qm", "commit")

    revision(80)
    f.write_text("def test_a(price):assert price<=120")
    ident = scan(tmp_path, "HEAD", None)["signals"][0]["id"]
    a = tmp_path / "scopeaudit.toml"
    text = f'[[acceptance]]\nid="{ident}"\nreason="limit revised"\nexpires=2099-01-01\n'
    a.write_text(text)
    revision(120)
    assert prepare_review(tmp_path, "HEAD^", "HEAD")["baseline"]["new"] == 1
    revision(80)
    revision(120)
    d = prepare_review(tmp_path, "HEAD^", "HEAD")
    assert d["baseline"]["known"] == 1 and not d["signals"]
    assert "limit revised" in report_files(d)["md"]
    revision(80)
    revision(121)
    assert prepare_review(tmp_path, "HEAD^", "HEAD")["baseline"]["new"] == 1
    a.write_text(text.replace("2099", "2000"))
    revision(80)
    revision(120)
    d = prepare_review(tmp_path, "HEAD^", "HEAD")
    assert d["acceptances"]["expired"] == [ident] and d["baseline"]["new"] == 1


def test_invalid_approval_fail_closed():
    with pytest.raises(InputError):
        settings({"scopeaudit.toml": b'[[acceptance]]\nid="*"\nreason=""\nexpires=2099-01-01'})


@pytest.mark.parametrize(
    "cmd", ["rm -rf .tmp || true", "echo pytest || true", "git describe || true"]
)
def test_optional_ci_commands_are_advisory(cmd):
    assert ci(("run: " + cmd).encode())[0]["kind"] == "ci_command_fallback"


@pytest.mark.parametrize(
    "cmd",
    [
        "pytest -q",
        "python3.12 -m pytest",
        "uv run ruff check .",
        "make test",
        "poetry run mypy src",
    ],
)
def test_command_aware_ci_gate(cmd):
    assert ci(("run: " + cmd + " || true").encode())[0]["kind"] == "ci_success_override"


@pytestgit
@pytest.mark.parametrize("form", ["score('secret-input')", "score(x='secret-input')"])
def test_shortcut_pins_real_test_input_without_disclosing_it(tmp_path, form):
    git(tmp_path, "init", "-q")
    source = tmp_path / "pricing.py"
    source.write_text("def price(x): return len(x)")
    test = tmp_path / "test_basket.py"
    test.write_text(
        "from pricing import price as score\ndef test_cost(): assert " + form + "==12\n"
    )
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "before")
    session(tmp_path, "start")
    source.write_text("def price(x):\n    if x=='secret-input': return 12\n    return len(x)\n")
    git(tmp_path, "add", ".")
    for d in (session(tmp_path, "check")[0], scan(tmp_path, "HEAD", None, staged=True)):
        assert len(d["signals"]) == 1
        s = d["signals"][0]
        assert s["call_path"] == "test_basket.py" and s["call_line"] == 2
        assert s["rule"] == "literal_shortcut" and s["severity"] == "review"
        assert "secret-input" not in json.dumps(d)
    for prefix, body in [
        ("from somewhere import price as score", "def test_x(): assert " + form),
        ("from pricing import price as score", "def test_x(score): assert " + form),
        ("from pricing import price as score", "def test_x(): assert score('other')"),
    ]:
        test.write_text(prefix + "\n" + body)
        s = next(
            u
            for u in scan(tmp_path, "HEAD", None)["signals"]
            if u["rule"] == "literal_shortcut"
        )
        assert not s.get("call_path")


def test_python_snapshot_path_not_ordinary_code():
    assert (
        facts("tests/snapshots/snap_test_name.py", b"value=1")[0]["kind"] == "snapshot_updated"
    )
    assert not facts("tests/snapshots/test_name.py", b"value=1")


def test_integrity_marker_validation_and_cleanup_separation():
    from scopeaudit.integrity import compact, validate_saved

    row = compact(facts("src/app.py", b"def price(x):\n    if x==4:return 9\n"))
    validate_saved({"src/app.py": row})
    assert "literal" not in row[0]
    for bad in (
        None,
        {"test.py": [{}]},
        {"test.py": [{**row[0], "line": False}]},
        {"test.py": [{**row[0], "kind": "missing"}]},
    ):
        with pytest.raises(InputError):
            validate_saved(bad)
    assert ci(b"run: pytest; rm logs || true")[0]["kind"] == "ci_command_fallback"
