"""Run pytest processes, rather than mocking their event order."""

import json
import os
import subprocess
import sys
from pathlib import Path

from .scenarios import common, edge, normal


class Project:
    def __init__(self, folder: Path):
        self.root = folder
        self.state = folder / ".scopeaudit"
        self.reports = self.state / "reports"
        self.test = folder / "test_grade.py"
        self.baseline = self.state / "baselines" / "baseline-unit.json"
        (folder / "grade.py").write_text(normal, encoding="utf-8")
        (folder / "pytest.ini").write_text("[pytest]\nmarkers = small\n", encoding="utf-8")
        self.source(common + edge)

    def source(self, text):
        self.test.write_text(text, encoding="utf-8")

    def invoke(self, *args, code=0, audit=True, autoload=False, env=None):
        environ = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("PYTEST_", "COV_CORE_", "COVERAGE_"))
        }
        environ.update(PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        if not autoload:
            environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
        if env:
            environ.update(env)
        opts = ["-p", "scopeaudit.plugin"] if audit and not autoload else []
        cmd = [sys.executable, "-m", "pytest", "-q", "-ra", *opts, *args]
        proc = subprocess.run(
            cmd,
            cwd=self.root,
            env=environ,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
        )
        self.output = proc.stdout + proc.stderr
        assert proc.returncode == code, self.output
        return self.output

    def run(self, *args, **kw):
        before = set(self.reports.glob("*.json"))
        self.invoke(*args, **kw)
        new = set(self.reports.glob("*.json")) - before
        assert len(new) == 1, self.output
        report = json.loads(new.pop().read_text(encoding="utf-8"))
        assert report["session_finished"] and report["run"]["exit_code"] == kw.get("code", 0)
        assert report["run_id"] in self.output
        return report

    def save(self, *args, **kw):
        report = self.run("--scope-save=unit", *args, **kw)
        assert report["assessment"]["verdict"] == "SAVED", self.output
        return report

    def check(self, *args, **kw):
        return self.run("--scope-check=unit", *args, **kw)
