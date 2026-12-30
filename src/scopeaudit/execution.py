"""Pytest events and optional local xdist transport. Only the controller persists data."""

from __future__ import annotations

import sys
from collections.abc import Generator
from typing import Any

import pytest

from .evidence import Fact, Inputs
from .identities import safe_id
from .model import Run


class Execution:
    def __init__(self, config: pytest.Config, run: Run, sources: Fact):
        self.run = run
        self.sources = sources
        self.inputs = Inputs(
            config.rootpath, config.option.scope_data, config.option.scope_trace
        )
        if (
            getattr(config.option, "scope_save", None) is not None
            and not config.option.scope_no_case_index
        ):
            from .case_index import CaseIndex

            self.inputs.index = CaseIndex()
        self.worker = hasattr(config, "workerinput")
        self.enabled = bool(config.option.scope_xdist)
        self.pending: set[str] = set()
        self.inventory: list[str] | None = None
        self.received = 0
        self.seen: set[str] = set()
        self.changed: set[str] = set()
        if self.enabled and getattr(config.option, "dist", "no") == "each":
            self.problem("replicated_execution")
        self.controller = False
        self.owners: dict[str, str] = {}

    @pytest.hookimpl(tryfirst=True)
    def pytest_collectstart(self, collector: pytest.Collector) -> None:
        if isinstance(collector, pytest.Module):
            self.inputs.collect(collector.path)

    def pytest_itemcollected(self, item: pytest.Item) -> None:
        self.inputs.case(item.nodeid, item.path)

    @pytest.hookimpl(optionalhook=True)
    def pytest_configure_node(self, node: Any) -> None:
        if self.enabled:
            self.controller = True
            if not getattr(node.gateway.spec, "popen", False) or getattr(
                node.gateway.spec, "chdir", None
            ):
                self.problem("nonlocal_worker")
            self.pending.add(node.gateway.id)
            node.workerinput["scope_inventory"] = not self.seen
            self.seen.add(node.gateway.id)

    def problem(self, code: str) -> None:
        self.inputs.errors.add(code)
        self.run.unsupported.append(code)

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_node_collection_finished(self, node: Any, ids: list[str]) -> None:
        if not self.enabled:
            return
        ids = [safe_id(name) for name in ids]
        if self.inventory is None:
            self.inventory = ids
        elif ids != self.inventory:
            self.problem("different_collections")

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if not self.controller:
            index = self.inputs.index
            if (
                index
                and not index.reason
                and type(report).__name__ not in ("SubtestReport", "SubTestReport")
            ):
                import math

                duration = report.duration
                if math.isfinite(duration) and 0 <= duration <= 3600:
                    key = safe_id(report.nodeid)
                    index.seconds[key] = index.seconds.get(key, 0.0) + duration
            return
        item = safe_id(report.nodeid)
        worker = getattr(report, "worker_id", None)
        if not isinstance(worker, str) or self.owners.setdefault(item, worker) != worker:
            self.problem("ambiguous_worker")

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self, session: pytest.Session) -> None:
        if not self.worker:
            return
        config: Any = session.config
        config.workeroutput["scope_inputs"] = {
            "inputs": self.inputs.finish(),
            "case_lines": self.inputs.index.export(worker=True) if self.inputs.index else None,
            "sources": self.sources if config.workerinput.get("scope_inventory") else None,
            "project": self.run.context.project,
            "selected": self.run.selected,
            "deselected": self.run.deselected,
            "complete": self.run.collection_finished,
            "problems": [x for x in self.run.unsupported if x != "parallel"],
            "skipped": self.run.collection_skips,
            "errors": self.run.collection_errors,
        }

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node: Any, error: object) -> None:
        if not self.enabled:
            return
        key = node.gateway.id
        part = (getattr(node, "workeroutput", None) or {}).get("scope_inputs")
        if key not in self.pending or error or not part or not part["complete"]:
            self.problem("worker_lost")
            return
        self.pending.remove(key)
        self.received += 1
        if part["project"] != self.run.context.project or part["selected"] != self.inventory:
            self.problem("different_collections")
        if self.received == 1:
            self.run.deselected = part["deselected"]
        elif part["deselected"] != self.run.deselected:
            self.problem("different_selections")
        if part["sources"] is not None:
            self.sources.update(part["sources"])
        self.run.collection_errors.extend(part["errors"])
        self.run.collection_skips.extend(part["skipped"])
        self.run.unsupported.extend(part["problems"])
        if self.inputs.index:
            self.inputs.index.merge(part.get("case_lines") or {})
        graph = part["inputs"]
        self.changed.update(graph["changed"])
        self.inputs.errors.update(graph["issues"])
        for path, version in graph["files"].items():
            if self.inputs.start.setdefault(path, version) != version:
                self.changed.add(path)
                self.problem("worker_versions_disagree")
        for k, values in graph["cases"].items():
            self.inputs.cases.setdefault(k, set()).update(values)
        for k, values in graph["imports"].items():
            self.inputs.edges.setdefault(k, set()).update(values)

    def finish(self) -> Fact:
        if self.controller:
            if self.pending or self.inventory is None or not self.received or not self.sources:
                self.problem("incomplete_workers")
            else:
                self.run.selected = self.inventory
                self.run.collection_finished = True
                self.run.unsupported = [x for x in self.run.unsupported if x != "parallel"]
        graph = self.inputs.finish()
        graph["changed"] = sorted(self.changed.union(graph["changed"]))
        graph["workers"] = self.received
        return graph


class Trace:
    def __init__(self, inputs: Inputs) -> None:
        self.inputs = inputs
        self.monitor: Any = None

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtestloop(self, session: pytest.Session) -> Generator[None, object, object]:
        # Explicit import tracing still needs the frame callback. The cheap
        # baseline-only path instruments lines in already known local code.
        if not self.inputs.index or self.inputs.trace or not self.inputs.cases:
            return (yield)
        from .case_index import LineMonitor

        monitor = LineMonitor(self.inputs)
        if sys.gettrace() is None and sys.getprofile() is None and monitor.begin():
            self.monitor = monitor
        try:
            return (yield)
        finally:
            monitor.close()
            self.monitor = None

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_fixture_setup(
        self, fixturedef: Any, request: Any
    ) -> Generator[None, object, object]:
        # Setup of a wider fixture is often charged to just the first test.
        index = self.inputs.index
        if not index or fixturedef.scope == "function":
            return (yield)
        # Shared setup can repeat a line already covered by this case.
        if self.monitor is not None and not index.shared_depth:
            self.monitor.rearm()
        index.shared_depth += 1
        try:
            return (yield)
        finally:
            index.shared_depth -= 1

    def record(self, frame: Any, event: str, arg: Any) -> Any:
        if event != "call":
            return None
        if self.inputs.index and self.inputs.index.handoff(frame.f_code, self.inputs.running):
            return None
        filename = frame.f_code.co_filename
        if not filename.endswith(".py"):
            return None
        key = self.inputs.local(filename)
        if key is None or self.inputs.running not in self.inputs.cases:
            return None
        if self.inputs.trace:
            self.inputs.observe(frame, event, arg)
        index = self.inputs.index
        if (
            not index
            or key not in self.inputs.start
            or key in self.inputs.scanned_tests
            or index.reason
        ):
            return None
        case = self.inputs.running
        seen: set[int] = set()

        def line_call(live: Any, kind: str, unused: Any) -> Any:
            if kind == "line" and self.inputs.running == case:
                number = live.f_lineno
                if number not in seen or index.shared_depth:
                    index.note(case, key, number)
                    if not index.reason:
                        seen.add(number)
            return line_call

        return line_call

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_protocol(self, item: pytest.Item) -> Generator[None, object, object]:
        index = self.inputs.index
        if sys.getprofile() is not None or (index and sys.gettrace() is not None):
            if self.inputs.trace:
                self.inputs.errors.add("profiler_busy")
            if index:
                index.reason = "tracer_busy"
            return (yield)
        callback = self.record if index else self.inputs.observe
        setter = sys.settrace if index else sys.setprofile
        getter = sys.gettrace if index else sys.getprofile
        self.inputs.running = safe_id(item.nodeid)
        if index:
            index.observed.add(self.inputs.running)
        if self.monitor is not None:
            try:
                return (yield)
            finally:
                self.inputs.running = ""
                self.monitor.rearm()
        setter(callback)
        try:
            return (yield)
        finally:
            if getter() is callback:
                setter(None)
            else:
                if self.inputs.trace:
                    self.inputs.errors.add("profiler_changed")
                if index:
                    index.reason = "tracer_changed"
            self.inputs.running = ""
