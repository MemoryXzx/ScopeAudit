"""Private subprocess for explicit, trusted selection checks."""

import json
import sys
from pathlib import Path
from typing import Any

import pytest


class Probe:
    def __init__(self) -> None:
        self.selected: list[str] = []
        self.calls: dict[str, str] = {}
        self.invalid = False

    def pytest_collection_finish(self, session: pytest.Session) -> None:
        self.selected = [i.nodeid for i in session.items]

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        # Native passing subtests have the same node ID as the parent.
        # They are not retries. Never substitute them for the parent report.
        if type(report).__name__ in ("SubtestReport", "SubTestReport"):
            if (
                report.nodeid not in self.selected
                or report.when != "call"
                or not report.passed
                or hasattr(report, "wasxfail")
            ):
                self.invalid = True
            return
        if report.when != "call":
            self.invalid |= not report.passed
            return
        if report.nodeid in self.calls or hasattr(report, "wasxfail") or report.skipped:
            self.invalid = True
        self.calls[report.nodeid] = report.outcome

    def pytest_exception_interact(self, node: Any, call: Any, report: Any) -> None:
        if call.when == "call" and not isinstance(call.excinfo.value, AssertionError):
            self.invalid = True


if __name__ == "__main__":
    sys.path[:1] = [str(Path.cwd() / "src"), str(Path.cwd())]
    listener = Probe()
    exit_code = pytest.main(
        [
            "-p",
            "no:cacheprovider",
            "--rootdir=.",
            "-o",
            "addopts=",
            "-q",
            "--tb=no",
            "--",
            *sys.argv[2:],
        ],
        plugins=[listener],
    )
    Path(sys.argv[1]).write_text(json.dumps(vars(listener)), encoding="utf-8")
    raise SystemExit(exit_code)
