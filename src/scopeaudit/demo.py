"""Build two tiny Git commits and review a PR locally. No remote, account or pytest required."""

import os
import subprocess
import tempfile
from pathlib import Path

from . import issues
from .ci import prepare_review, scan
from .facts import Fact
from .gitio import InputError

POLICY = """version = 1
fail_on = "directional"
test_roots = ["qa"]
baseline = "auto"
max_annotations = 3
[per_file_ignores]
"tests/generated/**" = ["unused_comparison"]
"""
BASE = """def in_budget(cost):
    return cost <= 80


def test_checkout(total):
    assert in_budget(total)


def test_invoice(items):
    assert items == ["book", "pen"]
"""
PROPOSED = BASE.replace("80", "120").replace(
    'items == ["book", "pen"]', 'set(items) == {"book", "pen"}'
)


def env() -> dict[str, str]:
    return {
        **{
            k: v
            for k, v in os.environ.items()
            if not k.upper().startswith(("GIT_", "GITHUB_", "SA_", "PYTHON"))
        },
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "PYTHONUTF8": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def make(repo: Path) -> tuple[str, str]:
    repo.mkdir(exist_ok=False, parents=True)

    def git(*args: str) -> str:
        return (
            subprocess.check_output(
                [
                    "git",
                    "-c",
                    "user.name=ScopeAudit Demo",
                    "-c",
                    "user.email=demo@example.invalid",
                    "-c",
                    "core.autocrlf=false",
                    "-c",
                    "core.hooksPath=" + os.devnull,
                    *args,
                ],
                cwd=repo,
                env=env(),
            )
            .decode()
            .strip()
        )

    def write(path: str, src: str) -> None:
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(src, encoding="utf-8", newline="\n")

    git("init", "-q")
    write("qa/shop.py", BASE)
    write(
        "tests/test_names.py",
        "def test_names(words):\n    assert (w in words for w in words)\n",
    )
    write("tests/generated/test_compat.py", "def test_legacy(x):\n    x == 10\n")
    write("scopeaudit.toml", POLICY)
    git("add", ".")
    git("commit", "-qm", "Add tests and advisory policy")

    record = issues.save(
        repo, scan(repo, "HEAD", None, snapshot=True, no_baseline=True), force=False
    )
    if record["issues"] != 1:
        raise RuntimeError("Unexpected inventory")
    git("add", "scopeaudit-baseline.json")
    git("commit", "-qm", "Record one existing issue")
    git("tag", "base")
    write("qa/shop.py", PROPOSED)
    write("scopeaudit.toml", 'fail_on = "never"\nexclude = ["**"]\n')
    git("add", ".")
    git("commit", "-qm", "Change two checks and attempt to skip the policy")
    return git("rev-parse", "base"), git("rev-parse", "HEAD")


def run(lang: str | None = None) -> Fact:
    try:
        with tempfile.TemporaryDirectory(prefix="scopeaudit-demo-") as tmp:
            repo = Path(tmp) / "source"
            base, head = make(repo)
            review = prepare_review(repo, base, head, lang=lang)
    except subprocess.CalledProcessError as exc:
        raise InputError(
            "Could not build the temporary Git demo. Check Git and the temporary directory."
        ) from exc
    b = review["baseline"]
    if (b["new"], b["known"], b["ignored"], review["gate"]["code"]) != (2, 1, 1, 1):
        raise InputError("Demo self-check did not match the expected result")
    review["demo"] = True
    review["triage"]["plan"] = None
    return review
