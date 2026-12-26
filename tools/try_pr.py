"""Build two tiny Git commits and review a PR locally. No remote, account or pytest required."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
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


def env():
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


def make(repo):
    repo.mkdir(exist_ok=False, parents=True)

    def git(*args):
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

    def write(path, src):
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
    sys.path.insert(0, str(ROOT / "src"))
    from scopeaudit import issues
    from scopeaudit.ci import scan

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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path(".scopeaudit/demo-pr"))
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Choose a new --out directory")
    with tempfile.TemporaryDirectory(prefix="scopeaudit-pr-") as tmp:
        parent = Path(tmp)
        base, head = make(parent / "source")
        fields = {
            "GITHUB_WORKSPACE": str(parent),
            "SA_PATH": "source",
            "SA_BASE": base,
            "SA_HEAD": head,
            "SA_MODE": "pr",
            "RUNNER_TEMP": str(parent),
            "GITHUB_STEP_SUMMARY": str(parent / "summary.md"),
            "GITHUB_OUTPUT": str(parent / "outputs"),
        }
        proc = subprocess.run(
            [
                sys.executable,
                "-I",
                "-S",
                "-B",
                "-X",
                "utf8",
                str(ROOT / "tools/ci_review.py"),
                "--workflow",
            ],
            cwd=parent,
            env={**env(), **fields},
        )
        if proc.returncode != 1 or not (parent / "outputs").exists():
            raise RuntimeError("Expected an advisory finding with a directional gate")
        values = dict(
            x.split("=", 1)
            for x in (parent / "outputs").read_text(encoding="utf-8").splitlines()
        )
        src = Path(values["report-path"])
        record = json.loads((src / "review.json").read_bytes())
        if (
            record["baseline"]["new"],
            record["baseline"]["known"],
            record["baseline"]["ignored"],
        ) != (2, 1, 1):
            raise RuntimeError("Unexpected PR summary")
        args.out.mkdir(parents=True, exist_ok=False)
        for ext in ("html", "json", "md", "sarif"):
            shutil.copyfile(src / ("review." + ext), args.out / ("review." + ext))
        print(
            "Demo successful. Gate 1 is intentional. Open", args.out.resolve() / "review.html"
        )


if __name__ == "__main__":
    main()
