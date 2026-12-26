"""Extract only the bits of pytest configuration needed for scope decisions."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

import pytest

from .model import Baseline, Context, Phase, Run

# Selection flags are logged by name, without potentially private expressions.
_FILTERS = {
    "keyword": "-k",
    "markexpr": "-m",
    "lf": "--lf",
    "deselect": "--deselect",
    "ignore": "--ignore",
    "ignore_glob": "--ignore-glob",
    "stepwise": "--stepwise",
    "stepwise_skip": "--stepwise-skip",
    "noconftest": "--noconftest",
    "runxfail": "--runxfail",
    "collect_in_virtualenv": "--collect-in-virtualenv",
}
_COLLECTION = (
    "python_files",
    "python_classes",
    "python_functions",
    "testpaths",
    "norecursedirs",
    "consider_namespace_packages",
)
_ABS_ID = re.compile(r"(?:^|[\[\s(='\"-])(?:[A-Za-z]:[\\/]|/|\\\\|\.\.[\\/])")


def fingerprint(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=True).encode()
    ).hexdigest()


def safe_id(value: str) -> str:
    """Do not persist absolute paths, including common path-valued parameters."""
    if _ABS_ID.search(value) or any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        prefix = value.partition("[")[0]
        if _ABS_ID.search(prefix) or not prefix.isprintable():
            prefix = "case"
        return f"{prefix}[redacted-{fingerprint(value)[:20]}]"
    return value


def _relative(raw: str, config: pytest.Config) -> str:
    target = Path(os.path.abspath(config.invocation_params.dir / raw))
    try:
        return target.relative_to(config.rootpath).as_posix()
    except ValueError:
        return "<external>"


def observe_config(config: pytest.Config) -> Run:
    opt = config.option
    selectors: list[str] = []
    unsupported: list[str] = []
    for name, flag in _FILTERS.items():
        if getattr(opt, name, False):
            selectors.append(flag)
    targets: list[str] = []
    for arg in config.args:
        path, sep, _ = arg.partition("::")
        if sep and "nodeid" not in selectors:
            selectors.append("nodeid")
        rel = _relative(path, config)
        if rel == "<external>" or not rel.isprintable():
            unsupported.append("external_target")
            rel = "<external>"
        targets.append(rel + ("::…" if sep else ""))
    if getattr(opt, "pyargs", False):
        unsupported.append("pyargs")
    if getattr(opt, "numprocesses", None) or getattr(opt, "tx", None):
        unsupported.append("parallel")
    if getattr(opt, "reruns", 0) or getattr(opt, "force_reruns", 0):
        unsupported.append("reruns")
    for attr in ("testmon", "picked", "splits", "split_by", "shard_id", "difftest"):
        if getattr(opt, attr, False):
            unsupported.append("dynamic_selection")
    settings: dict[str, object] = {}
    for key in _COLLECTION:
        try:
            settings[key] = config.getini(key)
        except ValueError:
            continue
    for key in ("importmode", "doctestmodules", "doctestglob", "keepduplicates"):
        settings[key] = getattr(opt, key, None)
    settings["confcutdir"] = str(getattr(opt, "confcutdir", None) or config.rootpath)
    context = Context(
        project=fingerprint(os.path.normcase(str(config.rootpath.resolve()))),
        platform=sys.platform,
        python=f"{sys.implementation.name}-{sys.version_info.major}.{sys.version_info.minor}",
        pytest=pytest.__version__.split(".")[0],
        collection=fingerprint(settings),
        targets=tuple(sorted(set(targets))),
        selectors=tuple(selectors),
    )
    return Run(context, collect_only=bool(opt.collectonly), unsupported=unsupported)


class Observer:
    """Read-only hooks. Preserve each event, even when a test fails twice."""

    def __init__(
        self, run: Run, sources: dict[str, Any], baseline: Baseline | None = None
    ) -> None:
        self.run = run
        self.baseline = baseline
        self.sources = sources
        self.paths: set[Path] = set()
        self.seen: set[str] = set()

    def pytest_itemcollected(self, item: pytest.Item) -> None:
        self.seen.add(safe_id(item.nodeid))
        if item.path.suffix == ".py":
            self.paths.add(item.path)

    def pytest_deselected(self, items: list[pytest.Item]) -> None:
        self.run.deselected.extend(safe_id(item.nodeid) for item in items)

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        if report.failed:
            self.run.collection_errors.append(safe_id(report.nodeid))
        elif report.skipped:
            self.run.collection_skips.append(safe_id(report.nodeid))

    @pytest.hookimpl(trylast=True)
    def pytest_collection_finish(self, session: pytest.Session) -> None:
        run = self.run
        run.collection_finished = True
        run.selected = [safe_id(item.nodeid) for item in session.items]
        # Plugins can remove items without notifying pytest_deselected.
        if self.seen.difference(run.selected, run.deselected):
            run.unsupported.append("silent_selection")
        from .snapshot import capture

        self.sources.update(capture(session.config.rootpath, self.paths, self.baseline))

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        expected = ""
        if hasattr(report, "wasxfail"):
            expected = "xfail" if report.skipped else "xpass"
        elif (
            report.failed
            and isinstance(report.longrepr, str)
            and report.longrepr.startswith("[XPASS(strict)]")
        ):
            expected = "strict_xpass"
        case = safe_id(report.nodeid)
        # pytest 9 sends one extra call report per subtest under the parent's
        # nodeid. These are not retries. Never retain subtest parameter values.
        if isinstance(report, getattr(pytest, "SubtestReport", ())):
            counts = self.run.subtests.setdefault(case, {})
            outcome = expected or report.outcome
            counts[outcome] = counts.get(outcome, 0) + 1
            return
        self.run.phases.setdefault(case, []).append(
            Phase(report.when, report.outcome, expected)
        )

    def pytest_keyboard_interrupt(self) -> None:
        self.run.interrupted = True
