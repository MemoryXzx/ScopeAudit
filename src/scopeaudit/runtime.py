"""One monotonic budget per trusted verification, including nested and parallel runs."""

from __future__ import annotations

import contextvars
import math
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from . import _supports_pytest
from .facts import Fact
from .gitio import InputError

DEFAULT_TOTAL = 300.0
MAX_STOPS = 48
current: contextvars.ContextVar[Budget | None] = contextvars.ContextVar(
    "replay_deadline", default=None
)
_phase: contextvars.ContextVar[str] = contextvars.ContextVar("replay_phase", default="local")
_operator: contextvars.ContextVar[tuple[str, float] | None] = contextvars.ContextVar(
    "replay_mutation", default=None
)


class MissingPytest(InputError):
    """The optional test runner is unavailable."""


def pytest_root() -> str:
    try:
        import pytest

        if not _supports_pytest(pytest):
            raise ImportError("Expected pytest >=8.2,<10")
    except ImportError as exc:
        raise MissingPytest(
            'Trusted execution needs pytest >=8.2,<10. Install with python -m pip install "pytest-scopeaudit[pytest]" in the project environment.'
        ) from exc
    return str(Path(pytest.__file__).resolve().parents[1])


def validate(total: float, guard: str) -> None:
    if type(total) not in (int, float) or not 0.1 <= total <= 86400 or not math.isfinite(total):
        raise InputError("Use a finite --total-timeout between 0.1 and 86400 seconds")
    if guard not in ("auto", "off"):
        raise InputError("Use --operator-guard auto or off")


class Budget:
    def __init__(self, total: float, guard: str):
        validate(total, guard)
        self.start = time.perf_counter()
        self.deadline = self.start + total
        self.total = total
        self.guard = guard
        self.events: list[Fact] = []
        self.stops = 0
        self.exhausted = False
        self.lock = threading.Lock()

    def remaining(self) -> float:
        return max(0.0, self.deadline - time.perf_counter())

    def stop(self, reason: str, site: int = 0) -> None:
        with self.lock:
            if reason == "total_timeout":
                if self.exhausted:
                    return
                self.exhausted = True
            self.stops += 1
            if len(self.events) < MAX_STOPS:
                data: Fact = {"reason": reason, "phase": _phase.get()}
                if site:
                    data["line"] = site
                if (info := _operator.get()) is not None:
                    data["operator"] = info[0]
                self.events.append(data)

    def report(self) -> Fact:
        return {
            "total_seconds": self.total,
            "operator_guard": self.guard,
            "elapsed_seconds": round(time.perf_counter() - self.start, 5),
            "remaining_seconds": round(self.remaining(), 5),
            "exhausted": self.exhausted,
            "stops": self.stops,
            "events": list(self.events),
        }

    def finalize(self, result: Fact) -> None:
        result["budget"] = self.report()
        if self.exhausted:
            result["limited"] = True
            if result["status"] != "LOSS":
                result.update(status="INCONCLUSIVE", reason="total_timeout")


@contextmanager
def scope(total: float, guard: str) -> Iterator[Budget]:
    existing = current.get()
    if existing is not None:
        yield existing
        return
    budget = Budget(total, guard)
    token = current.set(budget)
    try:
        yield budget
    finally:
        current.reset(token)


@contextmanager
def phase(name: str) -> Iterator[None]:
    token = _phase.set(name)
    try:
        yield
    finally:
        _phase.reset(token)


@contextmanager
def mutation(name: str, control: float) -> Iterator[None]:
    token = _operator.set((name, control))
    try:
        yield
    finally:
        _operator.reset(token)


def expired() -> bool:
    budget = current.get()
    if budget and (budget.exhausted or not budget.remaining()):
        budget.stop("total_timeout")
        return True
    return False


def limits(timeout: float) -> tuple[float, str]:
    """No new process may be granted more than the original remaining budget."""
    budget = current.get()
    cap = timeout
    reason = "timeout"
    if budget:
        op = _operator.get()
        if budget.guard == "auto" and op and op[1] > 0:
            # Wall time of the clean run includes startup, imports and fixtures.
            # A floor protects fast, noisy small suites against spurious stops.
            adaptive = max(3.0, 6 * op[1] + 0.5)
            if adaptive < cap:
                cap, reason = adaptive, "operator_timeout"
        left = budget.remaining()
        if left <= cap:
            cap, reason = left, "total_timeout"
    return cap, reason


def stopped(reason: str, site: int = 0, *, skipped: bool = False) -> Fact:
    budget = current.get()
    if budget:
        budget.stop(reason, site)
    return {"valid": False, "problem": reason, "not_launched": skipped}


def abort_reason(row: Fact) -> str | None:
    if row.get("problem") in ("total_timeout", "operator_timeout", "timeout"):
        return str(row["problem"])
    b = current.get()
    if (
        b
        and b.guard == "auto"
        and not row.get("valid")
        and (row.get("problem") == "runner_error" or row.get("rc") == 3)
    ):
        return "operator_error"
    return None


_HINTS = {
    "total_timeout": (
        "Total budget exhausted. Unfinished trials are inconclusive.",
        "总时间预算耗尽，未完成的试验不能判定。",
    ),
    "operator_timeout": (
        "Injected fault exceeded the control-based time limit.",
        "注入故障的运行时间明显超出干净对照。",
    ),
    "operator_error": (
        "The mutated test runner failed. Inspect the operator before retrying.",
        "故障运行异常中止，请先检查算子。",
    ),
    "timeout": ("One pytest process timed out.", "单个测试进程超时。"),
    "missing_dependency": (
        "Check the project environment and explicit import roots.",
        "核对项目环境和额外导入目录。",
    ),
    "missing_import_root": (
        "A supplied import directory is missing from the snapshot.",
        "指定的导入目录不在快照中。",
    ),
    "pytest_usage_or_config": (
        "Check pytest options, required plugins and the active profile.",
        "检查 pytest 选项、必需插件和回放配置。",
    ),
    "collection_error": (
        "Collection failed. Check imports and configuration.",
        "收集失败，请检查依赖与配置。",
    ),
    "local_target_not_loaded": (
        "The selected tests did not load the local target.",
        "选定测试没有加载快照中的目标文件。",
    ),
}


def notes(report: Fact) -> list[str]:
    zh = report.get("lang") == "zh"
    data = report.get("budget", {})
    lines: list[str] = []
    if data:
        lines.append(
            ("验证耗时" if zh else "Replay time")
            + " · "
            + f"{data['elapsed_seconds']:.2f} / {data['total_seconds']:g} s"
        )
        if data["exhausted"]:
            lines.append(_HINTS["total_timeout"][zh])
        for ev in data["events"][:8]:
            if ev["reason"] in _HINTS and ev["reason"] != "total_timeout":
                lines.append(
                    " · ".join((ev["phase"], ev.get("operator", "—"), _HINTS[ev["reason"]][zh]))
                )
    elif (opts := report.get("auto")) and "total_timeout" in opts:
        lines.append(
            ("总时间预算" if zh else "Total time budget") + f" · {opts['total_timeout']:g} s"
        )
    problems = {
        report.get("auto", {}).get("trace", {}).get("problem")
        if report.get("auto", {}).get("trace")
        else None
    }
    missing = set()
    for group in report.get("groups", [report]):
        for ctrl in group.get("clean", {}).values():
            problems.add(ctrl.get("problem"))
            missing.update(ctrl.get("missing", []))
        for row in group.get("results", ()):
            for attempt in row.get("project", {}).get("attempts", ()):
                for ctrl in attempt.get("clean", []):
                    problems.add(ctrl.get("problem"))
                    missing.update(ctrl.get("missing", []))
    relevant = {v for v in problems if isinstance(v, str)} & {
        "collection_error",
        "missing_import_root",
        "missing_dependency",
        "pytest_usage_or_config",
        "local_target_not_loaded",
    }
    if relevant:
        lines.extend(_HINTS[k][zh] for k in sorted(relevant))
        if missing:
            lines.append(
                ("涉及模块" if zh else "Imports") + " · " + ", ".join(sorted(missing)[:8])
            )
        lines.append(
            ("只读检查" if zh else "Inspect without running tests")
            + " · scopeaudit doctor --replay --json"
        )
    return lines
