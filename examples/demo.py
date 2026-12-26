"""Safe reproducible example on generated files, never the caller's repository."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

RULE = "def passed(score):\n    return score >= 60\n\ndef excellent(score):\n    return score >= 90\n"
OLD = """from grade import passed, excellent


def test_top():
    assert passed(90) is True
    assert excellent(90) is True


def test_edge():
    assert passed(60) is True
"""
NEW = OLD.replace("passed(60)", "passed(61)")


def main():
    out = Path.cwd() / ("scopeaudit-demo-" + uuid4().hex[:8])
    out.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "GIT_"))}
    env.update(
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        PYTHONDONTWRITEBYTECODE="1",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_AUTHOR_NAME="Demo",
        GIT_COMMITTER_NAME="Demo",
        GIT_AUTHOR_EMAIL="demo@example.invalid",
        GIT_COMMITTER_EMAIL="demo@example.invalid",
    )
    with tempfile.TemporaryDirectory(prefix="scopeaudit-demo-") as tmp:
        root = Path(tmp)
        (root / "grade.py").write_text(RULE, encoding="utf-8")
        (root / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
        test = root / "test_grade.py"
        test.write_text(OLD, encoding="utf-8")

        def git(*args):
            subprocess.run(["git", *args], cwd=root, env=env, check=True, capture_output=True)

        def snapshot(message):
            git("add", "grade.py", "test_grade.py", "pytest.ini")
            git("commit", "-qm", message)

        def run(*args):
            before = set(root.glob(".scopeaudit/reports/*.json"))
            subprocess.run(
                [sys.executable, "-m", "pytest", "-p", "scopeaudit.plugin", "-q", *args],
                check=True,
                cwd=root,
                env=env,
            )
            (report,) = set(root.glob(".scopeaudit/reports/*.json")) - before
            return report

        def keep(file, name):
            for ext in (".html", ".json"):
                shutil.copyfile(file.with_suffix(ext), out / (name + ext))
            return json.loads(file.read_text(encoding="utf-8"))

        use_git = shutil.which("git") is not None
        if use_git:
            git("init", "-q")
            snapshot("Check the 60 point edge")
        run("--scope-save=grade-v3")
        test.write_text(NEW, encoding="utf-8")
        report = keep(run("--scope-check=grade-v3", "--scope-html"), "1-same-tests")
        assert report["assessment"]["verdict"] == "VERIFIED"
        assert report["static"]["findings"][0]["rule"] == "input_changed"
        if use_git:
            snapshot("Change the example input to 61")
            for mode, opts, status, name in [
                ("diff", [], 0, "2-git-review"),
                (
                    "prove",
                    [
                        "--target",
                        "grade.py",
                        "--operator",
                        "boundary",
                        "--incremental",
                        "--trust",
                    ],
                    1,
                    "3-proof",
                ),
                (
                    "prove",
                    [
                        "--target",
                        "grade.py",
                        "--operator",
                        "boundary",
                        "--incremental",
                        "--trust",
                    ],
                    1,
                    "5-warm",
                ),
            ]:
                folder = root / name
                proc = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "scopeaudit",
                        mode,
                        "--base",
                        "HEAD~1",
                        "--head",
                        "HEAD",
                        *opts,
                        "--out",
                        str(folder),
                    ],
                    cwd=root,
                    env=env,
                )
                (report,) = folder.glob(mode + "-*.json")
                result = keep(report, name)
                if name == "5-warm" and result["strategy"]["hits_reused"] != 2:
                    raise RuntimeError("History not available. Inspect " + str(out))
                if proc.returncode != status or result["status"] != (
                    "REVIEW" if mode == "diff" else "LOSS"
                ):
                    raise RuntimeError(
                        "Demo verdict differs from expected result. Inspect " + str(out)
                    )
        else:
            print("Git is not installed. Skipping Git and paired mutation examples.")
        test.write_text(OLD, encoding="utf-8")
        clean = keep(run("--scope-check=grade-v3", "--scope-html"), "4-restored")
        assert clean["static"]["status"] == "NO_SIGNAL"
        scoring = root / "score"
        subprocess.run(
            [sys.executable, "-m", "scopeaudit", "evaluate", "--out", str(scoring)],
            cwd=root,
            env=env,
            check=True,
        )
        keep(next(scoring.glob("*.json")), "6-evaluation")
        if use_git:
            chain = """from grade import excellent

score = saved = 90

def test_load():
    global score
    score = VALUE

def test_noise_a(): pass
def test_noise_b(): pass

def test_relay():
    global saved
    saved = score

def test_noise_c(): pass
def test_noise_d(): pass
def test_noise_e(): pass

def test_boundary():
    assert excellent(saved)
"""
            for score in (90, 91):
                test.write_text(chain.replace("VALUE", str(score)), encoding="utf-8")
                snapshot(f"Check excellent with {score} points")
            graph_dir = root / "graph"
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "scopeaudit",
                    "prove",
                    "--base",
                    "HEAD~1",
                    "--head",
                    "HEAD",
                    "--target",
                    "grade.py",
                    "--sites",
                    "5",
                    "--operator",
                    "boundary",
                    "--impact",
                    "graph",
                    "--trust",
                    "--audit-full",
                    "--out",
                    str(graph_dir),
                ],
                cwd=root,
                env=env,
            )
            file = next(graph_dir.glob("*.json"))
            check = keep(file, "7-graph")
            shutil.copyfile(file.with_suffix(".dot"), out / "7-graph.dot")
            if (
                proc.returncode != 1
                or check["status"] != "LOSS"
                or check["audit"]["state"] != "MATCH"
                or check["graphs"]["new"]["plans"]["5"]["closure"] != [0, 3, 7]
            ):
                raise RuntimeError("Unexpected dependency replay, see " + str(out))
            auto_dir = root / "adaptive"
            edit_file = out / "8-fault.json"
            source = subprocess.check_output(
                ["git", "show", "HEAD:grade.py"], cwd=root, env=env
            )
            edit_file.write_text(
                json.dumps(
                    {
                        "target": "grade.py",
                        "source_sha256": hashlib.sha256(source).hexdigest(),
                        "site": 5,
                        "operator": "drop-equality",
                        "before": ">= 90",
                        "after": "> 90",
                    },
                    indent=2,
                ),
                encoding="utf8",
            )
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "scopeaudit",
                    "prove",
                    "--base",
                    "HEAD~1",
                    "--head",
                    "HEAD",
                    "--target",
                    "grade.py",
                    "--sites",
                    "5",
                    "--edit",
                    str(edit_file.resolve()),
                    "--impact",
                    "adaptive",
                    "--trust",
                    "--out",
                    str(auto_dir),
                ],
                cwd=root,
                env=env,
            )
            report = keep(next(auto_dir.glob("*.json")), "8-adaptive")
            if (
                proc.returncode != 1
                or report["status"] != "LOSS"
                or not report["graphs"]["old"]["scheduler"]["groups"]
            ):
                raise RuntimeError("Unexpected adaptive demo result")
            for text in ("missing file", "missing"):
                test.write_text(
                    "def test_error():\n    msg = 'missing file'\n    assert "
                    + repr(text)
                    + " in msg\n",
                    encoding="utf8",
                )
                snapshot("Check error text " + text)
            detail = root / "direction"
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "scopeaudit",
                    "diff",
                    "--base",
                    "HEAD~1",
                    "--head",
                    "HEAD",
                    "--witness",
                    "--out",
                    str(detail),
                ],
                cwd=root,
                env=env,
                check=True,
            )
            report = keep(next(detail.glob("*.json")), "9-direction")
            if (
                not report["directional_priority"]
                or report["predicate_changes"][0]["relation"] != "wider"
            ):
                raise RuntimeError("Missing change of message precision")
            # The narrower suite no longer checks the passing boundary. A second
            # independently named test still detects the same injected error.
            (root / "test_awards.py").write_text(
                "from grade import passed\ndef test_eligibility():\n    assert passed(60)\n",
                encoding="utf8",
            )
            (root / "test_accounts.py").write_text(
                "def test_title():\n    assert 'ok'.upper() == 'OK'\n", encoding="utf8"
            )
            git("add", "test_awards.py", "test_accounts.py")
            for score in (60, 61):
                test.write_text(
                    "from grade import passed\ndef test_main():\n    assert passed("
                    + str(score)
                    + ")\n",
                    encoding="utf8",
                )
                snapshot(f"Grade boundary at {score}")
            folder = root / "rescue"
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "scopeaudit",
                    "prove",
                    "--base",
                    "HEAD~1",
                    "--head",
                    "HEAD",
                    "--target",
                    "grade.py:2",
                    "--operator",
                    "boundary",
                    "--select",
                    "test_grade.py",
                    "--compensate",
                    "--search-limit",
                    "1",
                    "--trust",
                    "--out",
                    str(folder),
                ],
                cwd=root,
                env=env,
            )
            report = keep(next(folder.glob("*.json")), "10-compensation")
            if (
                proc.returncode != 1
                or report["status"] != "LOSS"
                or report["results"][0]["compensation"].get("witness")
                != "test_awards.py::test_eligibility"
            ):
                raise RuntimeError("Failed to verify the alternative test")
    print("\nDemo complete. Open", out)
    return out


if __name__ == "__main__":
    main()
