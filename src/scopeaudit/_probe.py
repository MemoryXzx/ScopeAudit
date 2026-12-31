"""Child process for a trusted checkout. No dependency on the current worktree."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from time import perf_counter
from types import CodeType
from typing import Any


def inline_bodies(target: Path, interest: set[int]) -> dict[int, str]:
    """Importing a one-line function definition must not count as running its body."""
    import ast

    if not interest:
        return {}
    try:
        data = target.read_bytes()
        rows = data.split(b"\n")
        if not any(
            0 < n <= len(rows) and b"def " in rows[n - 1].replace(b"\t", b" ") for n in interest
        ):
            return {}
        return {
            f.lineno: f.name
            for f in ast.walk(ast.parse(data))
            if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
            and f.lineno in interest
            and f.body
            and f.body[0].lineno == f.lineno
        }
    except (OSError, SyntaxError, RecursionError, UnicodeError, ValueError):
        # Pytest will report an invalid module or compilation failure separately.
        return {}


class Recorder:
    def __init__(
        self, target: Path, line: int, watch: list[int], subset: list[str], graph: Any = None
    ):
        self.target = os.path.normcase(str(target.resolve()))
        self.line = line
        self.loaded = False
        self.hit = False

        self.phases: dict[str, list[list[str]]] = {}
        self.collection_error = False
        self.missing: set[str] = set()
        self.selected: list[str] = []
        self.node_paths: dict[str, str] = {}
        self.external = False
        self.subfail: set[str] = set()
        self.assertions: set[str] = set()
        self.subset = set(subset)
        self.watch = set(watch)
        self.active: str | None = None
        self.by_line: dict[int, set[str]] = {}
        self.shared: set[int] = set()
        self.graph = graph
        self.profile: dict[str, set[int]] = {}
        self.durations: dict[str, float] = {}
        self.first_start: float | None = None
        self.last_finish: float | None = None
        self.paths: dict[str, str] = {}
        self.target_codes: dict[int, CodeType] = {}
        self.interest = self.watch | ({self.line} if self.line else set())
        self.inline = inline_bodies(target, self.interest)
        self.monitor: Any = None
        self.tool = 0
        self.backend = "settrace"
        self.discovery = False
        self.root = os.path.normcase(str(Path.cwd().resolve())) + os.sep
        self.inspector: Any = None

    def filename(self, code: CodeType) -> str:
        filename = code.co_filename
        if filename not in self.paths:
            self.paths[filename] = (
                os.path.normcase(os.path.abspath(filename)) if os.path.isabs(filename) else ""
            )
        return self.paths[filename]

    def enter(self, code: CodeType, offset: int) -> Any:
        filename = self.filename(code)
        local = self.graph is not None and filename.startswith(self.graph.root)
        if local:
            self.graph.enter(code, filename, sys._getframe(1).f_globals)
        if filename == self.target:
            self.loaded = True
            if id(code) not in self.target_codes:
                self.target_codes[id(code)] = code
                if self.interest and any(n in self.interest for _, _, n in code.co_lines()):
                    self.monitor.set_local_events(self.tool, code, self.monitor.events.LINE)
            # A compact function can share the entry event with the
            # watched line. Preserve every caller for impact selection.
            if sys.version_info >= (3, 13) and code.co_firstlineno in self.watch:
                return None
        # Once per bytecode offset and test, not once per loop iteration.
        return self.monitor.DISABLE

    def record_line(self, code: CodeType, line: int) -> Any:
        if line in self.inline and code.co_name != self.inline[line]:
            return self.monitor.DISABLE if self.monitor is not None else None
        if line == self.line:
            self.hit = True
        if line in self.watch:
            if self.active is None:
                self.shared.add(line)
            else:
                self.by_line.setdefault(line, set()).add(self.active)
                if self.graph is not None:
                    self.profile.setdefault(self.active, set()).add(line)
        if self.monitor is not None and (self.graph is not None or line not in self.watch):
            return self.monitor.DISABLE
        return None

    def begin(self) -> None:
        mon = None if self.discovery else getattr(sys, "monitoring", None)
        if mon is not None:
            for identifier in (3, 4):
                if mon.get_tool(identifier) is not None:
                    continue
                mon.use_tool_id(identifier, "scopeaudit")
                self.monitor = mon
                self.tool = identifier
                mon.register_callback(identifier, mon.events.PY_START, self.enter)
                mon.register_callback(identifier, mon.events.PY_RESUME, self.enter)
                mon.register_callback(identifier, mon.events.LINE, self.record_line)
                mon.set_events(identifier, mon.events.PY_START | mon.events.PY_RESUME)
                self.backend = "monitoring"
                return
        sys.settrace(self.trace)

    def end(self) -> None:
        mon = self.monitor
        if mon is None:
            if self.inspector and sys.gettrace() != self.trace:
                self.inspector.capped = True
            sys.settrace(None)
            return
        mon.set_events(self.tool, 0)
        for code in self.target_codes.values():
            mon.set_local_events(self.tool, code, 0)
        for event in (mon.events.LINE, mon.events.PY_START, mon.events.PY_RESUME):
            mon.register_callback(self.tool, event, None)
        mon.free_tool_id(self.tool)

    def trace(self, frame: Any, event: str, arg: Any) -> Any:
        filename = self.filename(frame.f_code)
        if self.inspector is not None:
            if filename == self.target:
                self.loaded = True
            if self.active and filename.startswith(self.root) and filename.endswith(".py"):
                return self.inspector.trace(frame, event, arg)
            return None
        if event == "call" and self.graph is not None and filename.startswith(self.graph.root):
            self.graph.enter(frame.f_code, filename, frame.f_globals)
        if filename == self.target:
            self.loaded = True
            if event == "line":
                self.record_line(frame.f_code, frame.f_lineno)
            return self.trace
        return None

    def pytest_runtest_logstart(self, nodeid: str) -> None:
        if self.first_start is None:
            self.first_start = perf_counter()
        self.active = nodeid
        if self.inspector is not None:
            self.inspector.start(nodeid)
        if self.graph is not None:
            self.graph.start(nodeid)
            if self.monitor is not None:
                self.monitor.restart_events()

    def pytest_runtest_logfinish(self, nodeid: str) -> None:
        self.active = None
        if self.inspector is not None:
            self.inspector.finish()
        if self.graph is not None:
            self.graph.finish()
        self.last_finish = perf_counter()

    def pytest_configure(self, config: Any) -> None:
        config.addinivalue_line(
            "markers", "scope_depends(*nodeids): prerequisites for scopeaudit graph selection"
        )

    def pytest_fixture_setup(self, fixturedef: Any, request: Any) -> None:
        if self.graph is not None:
            self.graph.fixture(fixturedef, request)

    def pytest_collection_modifyitems(self, config: Any, items: list[Any]) -> None:
        if not self.subset:
            return
        excluded = [item for item in items if item.nodeid not in self.subset]
        items[:] = [item for item in items if item.nodeid in self.subset]
        if excluded:
            config.hook.pytest_deselected(items=excluded)

    def pytest_collection_finish(self, session: Any) -> None:
        self.selected = [i.nodeid for i in session.items]
        if self.graph is not None:
            for item in session.items:
                self.graph.register(item)
        root = Path.cwd().resolve()
        # Many parameterized cases share the same file.
        resolved: dict[str, str] = {}
        for item in session.items:
            path = str(item.path)
            if path not in resolved:
                actual = Path(path).resolve()
                if not actual.is_relative_to(root):
                    self.external = True
                    break
                resolved[path] = actual.relative_to(root).as_posix()
            self.node_paths[item.nodeid] = resolved[path]

    def pytest_exception_interact(self, node: Any, call: Any, report: Any) -> None:
        # Pytest may wrap an import failure in CollectError, including
        # with --tb=no. Only expose validated top-level module identifiers.
        error = call.excinfo.value
        for _ in range(6):
            if not isinstance(error, BaseException):
                break
            if isinstance(error, ModuleNotFoundError):
                name = vars(ImportError)["name"].__get__(error)
                if (
                    type(name) is str
                    and name.isascii()
                    and len(name) <= 120
                    and all(p.isidentifier() for p in name.split("."))
                ):
                    self.missing.add(name.partition(".")[0])
            cause = vars(BaseException)["__cause__"].__get__(error)
            error = (
                cause
                if cause is not None
                else vars(BaseException)["__context__"].__get__(error)
            )
        if call.when == "call" and isinstance(call.excinfo.value, AssertionError):
            self.assertions.add(report.nodeid)

    def pytest_collectreport(self, report: Any) -> None:
        if report.failed:
            self.collection_error = True

    def pytest_runtest_logreport(self, report: Any) -> None:
        if type(report).__name__ in ("SubtestReport", "SubTestReport"):
            if report.failed:
                self.subfail.add(report.nodeid)
            return
        outcome = "xfail" if hasattr(report, "wasxfail") else report.outcome
        self.phases.setdefault(report.nodeid, []).append([report.when, outcome])
        self.durations[report.nodeid] = self.durations.get(report.nodeid, 0.0) + report.duration

    def finish(self, rc: int) -> dict[str, Any]:
        invalid = (
            self.collection_error or self.external or not self.selected or rc not in (0, 1)
        )
        invalid |= len(set(self.selected)) != len(self.selected) or set(self.phases) != set(
            self.selected
        )
        passed = []
        failed = []
        skipped = []
        for key, events in self.phases.items():
            if [e[0] for e in events] not in (
                ["setup", "call", "teardown"],
                ["setup", "teardown"],
            ):
                invalid = True
            pairs = dict(events)
            if pairs.get("setup") == "failed" or pairs.get("teardown") == "failed":
                invalid = True
            elif key in self.subfail or pairs.get("call") == "failed":
                failed.append(key)
            elif len(events) == 3 and all(x[1] == "passed" for x in events):
                passed.append(key)
            else:
                skipped.append(key)
        if bool(rc) != bool(failed):
            invalid = True
        return {
            **(self.inspector.export() if self.inspector is not None else {}),
            "resources": self.graph.report() if self.graph is not None else {},
            "profile": {k: sorted(v) for k, v in self.profile.items()},
            "durations": self.durations,
            "loop_s": self.last_finish - self.first_start
            if self.first_start is not None and self.last_finish is not None
            else None,
            "backend": self.backend,
            "rc": rc,
            "valid": not invalid,
            "loaded": self.loaded,
            "hit": self.hit,
            "passed": sorted(passed),
            "failed": sorted(failed),
            "assertions": sorted(self.assertions),
            "missing": sorted(self.missing)[:8],
            "collection_error": self.collection_error,
            "skipped": sorted(skipped),
            "selected_order": self.selected,
            "node_paths": self.node_paths,
            "by_line": {str(k): sorted(v) for k, v in self.by_line.items()},
            "shared": sorted(self.shared),
        }


def supervise(deps: str) -> None:
    """One single-threaded parent, fresh address space and private files per request."""
    import tempfile
    import threading

    sys.path.insert(0, deps)
    import pytest

    if sys.platform != "linux" or not pytest or threading.active_count() != 1:
        return
    print("READY", flush=True)
    for command in sys.stdin.buffer:
        root, env, config = json.loads(command)
        pid = os.fork()
        if not pid:
            # Do not allow pytest, user code or spawned jobs to see the protocol.
            with open(os.devnull, "rb+") as null:
                for fd in (0, 1, 2):
                    os.dup2(null.fileno(), fd)
            os.chdir(root)
            os.environ.clear()
            os.environ.update(env)
            sys.argv[:] = [__file__]
            tempfile.tempdir = None
            try:
                probe(config)
            except BaseException:
                os._exit(125)
            os._exit(0)
        _, status = os.waitpid(pid, 0)
        print(os.waitstatus_to_exitcode(status), flush=True)


def probe(config: dict[str, Any]) -> None:
    result = Path(config["result"])
    if sys.path[0:1] != [config["deps"]]:
        sys.path.insert(0, config["deps"])
    import pytest

    graph = None
    if config.get("graph"):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from scopeaudit._graph_probe import Observer

        graph = Observer(Path.cwd())
    root = Path.cwd()
    inspector = None
    if config.get("discovery"):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from scopeaudit._call_probe import CallProbe

        inspector = CallProbe(str(root.resolve()), config.get("trace_cases", []))
    sys.path[:0] = [
        *(str(root / f) for f in config.get("import_roots", ())),
        str(root / "src"),
        str(root),
    ]
    rec = Recorder(
        root / config["target"],
        config["line"],
        config.get("watch", []),
        config.get("subset", []),
        graph,
    )
    rec.discovery = bool(config.get("discovery"))
    rec.inspector = inspector
    args = ["-p", "no:cacheprovider", "-q", "--no-header", "--tb=no", "--capture=fd"]
    for plugin in config["plugins"]:
        args.extend(["-p", plugin])
    if config.get("addopts") is not None:
        args.extend(["-o", "addopts=" + config["addopts"]])
    args.extend(config["tests"])
    rec.begin()
    try:
        plugins: list[Any] = [rec]
        if inspector is not None:
            inspector.branches.begin()

            class Fixtures:
                @pytest.hookimpl(tryfirst=True)
                def pytest_fixture_setup(self, fixturedef: Any, request: Any) -> None:
                    code = getattr(fixturedef.func, "__code__", None)
                    if fixturedef.scope == "function" and isinstance(code, CodeType):
                        rec.inspector.fixtures[id(code)] = code

            plugins.append(Fixtures())
        rc = pytest.main(args, plugins=plugins)
    finally:
        rec.end()
        if inspector is not None:
            inspector.branches.close()
    result.write_text(json.dumps(rec.finish(int(rc))), encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--supervisor":
        supervise(sys.argv[2])
    else:
        probe(json.loads(sys.stdin.read()))
