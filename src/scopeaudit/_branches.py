"""Bounded branch edges for discovery only. Observe control flow without reading locals."""

from __future__ import annotations

import contextlib
import sys
from types import CodeType
from typing import Any

MAX_BRANCHES = 24000
MAX_CODES = 3072


class Branches:
    """PEP 669 records short-circuit jumps that line traces merge into one event."""

    def __init__(self) -> None:
        self.mon: Any = None
        self.events: list[int] = []
        self.tool = 0
        self.enabled: dict[int, tuple[CodeType, str, str]] = {}
        self.edges: set[tuple[str, str, str, int, int, int]] = set()
        self.active = ""
        self.limited = False

    def begin(self) -> None:
        monitor = getattr(sys, "monitoring", None)
        if monitor is None:
            return
        for tool in (4, 3):
            if monitor.get_tool(tool) is not None:
                continue
            try:
                monitor.use_tool_id(tool, "scopeaudit-branches")
                self.mon = monitor
                self.tool = tool
                events = monitor.events
                self.events = (
                    [events.BRANCH_LEFT, events.BRANCH_RIGHT]
                    if hasattr(events, "BRANCH_LEFT")
                    else [events.BRANCH]
                )
                for kind in self.events:
                    monitor.register_callback(tool, kind, self.observe)
                return
            except (AttributeError, ValueError, RuntimeError):
                self.close()
                return

    def record(self, code: CodeType, location: tuple[str, str]) -> None:
        if self.mon is None or self.limited or id(code) in self.enabled:
            return
        if len(self.enabled) >= MAX_CODES:
            self.limited = True
            return
        self.enabled[id(code)] = (code, *location)
        try:
            self.mon.set_local_events(self.tool, code, sum(self.events))
        except (ValueError, RuntimeError):
            self.limited = True

    def observe(self, code: CodeType, offset: int, dest: int) -> None:
        if not self.active or self.limited:
            return
        key = self.enabled.get(id(code))
        if not key or key[0] is not code:
            return
        line = sys._getframe(1).f_lineno
        if line:
            self.edges.add((self.active, key[1], key[2], line, offset, dest))
            if len(self.edges) >= MAX_BRANCHES:
                self.limited = True

    def close(self) -> None:
        mon = self.mon
        if mon is None:
            return
        self.mon = None
        if mon.get_tool(self.tool) != "scopeaudit-branches":
            self.limited = True
            return
        with contextlib.suppress(ValueError, RuntimeError):
            for code, _, _ in self.enabled.values():
                mon.set_local_events(self.tool, code, 0)
            for kind in self.events:
                mon.register_callback(self.tool, kind, None)
            mon.free_tool_id(self.tool)
        self.enabled.clear()
