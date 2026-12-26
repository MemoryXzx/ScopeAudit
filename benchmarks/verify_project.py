"""Replay an existing trusted suite, comparing independent JUnit outcomes.

Runs the project's own tests five times. Use a disposable, trusted copy.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import uuid4
from xml.etree import ElementTree

import pytest


def junit(path):
    """Exclude timestamps and durations. Preserve order, IDs and case-level results."""
    return [
        (
            case.get("classname"),
            case.get("name"),
            tuple(e.tag for e in case if e.tag in ("failure", "error", "skipped")),
        )
        for case in ElementTree.parse(path).iter("testcase")
    ]


def measure(directory, expression, *, extra_plugins=(), entry=(), overrides=()):
    directory = directory.resolve()
    name = "trial-" + uuid4().hex[:12]
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    env["PYTHONPATH"] = os.pathsep.join(
        [str(directory / "src"), str(directory), env.get("PYTHONPATH", "")]
    )
    reports = directory / ".scopeaudit" / "reports"

    def run(mode, *selectors):
        existing = set(reports.glob("*.json"))
        with tempfile.TemporaryDirectory() as tmp:
            artifact = Path(tmp) / "result.xml"
            args = [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "--tb=short",
                f"--junitxml={artifact}",
            ]
            for plugin in extra_plugins:
                args.extend(["-p", plugin])
            for option in overrides:
                args.extend(["-o", option])
            if mode:
                args.extend(["-p", "scopeaudit.plugin", "--scope-" + mode + "=" + name])
            proc = subprocess.run(
                args + list(entry) + list(selectors),
                cwd=directory,
                env=env,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=300,
            )
            if proc.returncode:
                raise RuntimeError((proc.stdout + proc.stderr)[-1800:])
            outcomes = junit(artifact)
            paths = set(reports.glob("*.json")) - existing
            if not mode:
                assert not paths
                return outcomes, None
            assert len(paths) == 1, proc.stdout[-1000:]
            data = json.loads(paths.pop().read_text(encoding="utf-8"))
            assert data["run"]["exit_code"] == proc.returncode
            return outcomes, data

    original, _ = run(None)
    initial, saved = run("save")
    full, verified = run("check")
    matching, _ = run(None, "-k", expression)
    reduced, partial = run("check", "-k", expression)
    assert original == initial == full and matching == reduced
    assert 0 < len(reduced) < len(full)
    for report, verdict in [(saved, "SAVED"), (verified, "VERIFIED"), (partial, "PARTIAL")]:
        assert report["assessment"]["verdict"] == verdict, report["assessment"]["reason"]
    assert set(verified["run"]["selected"]) == set(
        partial["run"]["selected"] + partial["run"]["deselected"]
    )
    assert len(partial["run"]["deselected"]) == len(original) - len(matching)
    return {
        "python": sys.version.split()[0],
        "pytest": pytest.__version__,
        "entry": list(entry),
        "plugins": list(extra_plugins),
        "overrides": list(overrides),
        "expression": expression,
        "full": verified["observed"],
        "filtered": partial["observed"],
        "full_verdict": "VERIFIED",
        "filtered_verdict": "PARTIAL",
        "matching_junit": True,
        "inventory_reconciled": True,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    p.add_argument("keyword")
    p.add_argument("--plugin", action="append", default=[])
    p.add_argument("--entry", action="append", default=[])
    p.add_argument("--override", action="append", default=[])
    args = p.parse_args()
    print(
        json.dumps(
            measure(
                args.directory,
                args.keyword,
                extra_plugins=args.plugin,
                entry=args.entry,
                overrides=args.override,
            ),
            indent=2,
        )
    )
