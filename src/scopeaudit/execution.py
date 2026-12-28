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

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_protocol(self, item: pytest.Item) -> Generator[None, object, object]:
        if sys.getprofile() is not None:
            self.inputs.errors.add("profiler_busy")
            return (yield)
        callback = self.inputs.observe
        self.inputs.running = safe_id(item.nodeid)
        sys.setprofile(callback)
        try:
            return (yield)
        finally:
            if sys.getprofile() is callback:
                sys.setprofile(None)
            else:
                self.inputs.errors.add("profiler_changed")
            self.inputs.running = ""
