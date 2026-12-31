"""Bounded line and call-edge recorder for the isolated discovery interpreter.

Records local code identities, caller sites and execution counts. Arguments, return
values and frame objects are never put in the result or kept between calls.
"""

from __future__ import annotations

import os
from collections import Counter, defaultdict
from types import CodeType, FrameType
from typing import Any

from ._branches import Branches
from ._effects import Spectrum
from ._local_effects import LocalEffects

Location = tuple[str, str]
Route = tuple[Location, ...]
Key = tuple[str, int, Route]
MAX_DEPTH = 24
MAX_LINES = 200_000
MAX_PATHS = 12_000
MAX_EVENTS = 200_000


class CallProbe:
    def __init__(self, root: str, focus: list[str]) -> None:
        self.root = root
        self.prefix = os.path.normcase(root).rstrip(os.sep) + os.sep
        self.focus = set(focus)
        self.names: dict[int, tuple[CodeType, Location | None]] = {}
        self.seen: set[tuple[str, int]] = set()
        self.counts: dict[str, Counter[int]] = defaultdict(Counter)
        self.lines: dict[Key, set[int]] = defaultdict(set)
        self.arcs: dict[Key, set[tuple[int, int]]] = defaultdict(set)
        self.all_arcs: set[tuple[str, int, int]] = set()
        self.capped = False
        self.events = 0
        self.origin = ""
        self.active = ""
        self.skipped_depth = 0
        self.standalone = 0
        self.spectrum = Spectrum()
        self.locals = LocalEffects()
        self.branches = Branches()
        self.sites: set[tuple[str, Location, int, Location]] = set()
        self.fixtures: dict[int, CodeType] = {}

    def start(self, node: str) -> None:
        self.seen.clear()
        self.fixtures.clear()
        self.active = node.partition("[")[0]
        self.branches.active = self.active
        self.origin = self.active.partition("::")[0]

    def finish(self) -> None:
        self.branches.active = ""
        self.active = ""
        self.seen.clear()

    def identify(self, code: CodeType) -> Location | None:
        ident = id(code)
        if ident not in self.names:
            file = code.co_filename
            name = None
            if file.endswith(".py") and os.path.isabs(file):
                absolute = os.path.abspath(file)
                if os.path.normcase(absolute).startswith(self.prefix):
                    name = (
                        os.path.relpath(absolute, self.root).replace(os.sep, "/"),
                        code.co_qualname,
                    )
            if len(self.names) >= MAX_LINES:
                self.capped = True
                return None
            self.names[ident] = code, name
        return self.names[ident][1]

    def path(self, frame: FrameType) -> Key | None:
        if self.active not in self.focus:
            return None
        chain: list[Location] = []
        cursor: FrameType | None = frame
        for _ in range(MAX_DEPTH):
            if cursor is None:
                return None
            loc = self.identify(cursor.f_code)
            if loc is not None:
                if (
                    loc[0] == self.origin
                    and cursor.f_code.co_name == self.active.rsplit("::", 1)[-1]
                ):
                    if not chain:
                        return None
                    return self.active, cursor.f_lineno, tuple(reversed(chain))
                if (
                    id(cursor.f_code) in self.fixtures
                    or loc[0] == self.origin
                    and cursor.f_code.co_name in {"setUp", "setup_method"}
                ):
                    if not chain:
                        return None
                    return self.active, 0, (loc, *reversed(chain))
                chain.append(loc)
            cursor = cursor.f_back
        self.skipped_depth += 1
        return None

    def trace(self, frame: FrameType, event: str, arg: Any) -> Any:
        if not self.active or self.capped or event != "call":
            return None
        location = self.identify(frame.f_code)
        if location is None:
            return None
        file, _ = location
        self.branches.record(frame.f_code, location)
        key = self.path(frame)
        if key and frame.f_back and len(self.sites) < MAX_PATHS:
            parent = self.identify(frame.f_back.f_code)
            if parent:
                self.sites.add((self.active, parent, frame.f_back.f_lineno, location))
        if key and len(self.lines) >= MAX_PATHS and key not in self.lines:
            self.capped = True
            return None
        last = 0
        active = self.active
        focus = active if key else ""
        code = frame.f_code
        # Generators, coroutines and comprehensions have ambiguous return events.
        ordinary = not code.co_name.startswith("<") and not code.co_flags & 0x3A0
        if ordinary:
            self.spectrum.arguments(frame, location, focus)
        indexes = self.locals.indices(code) if file != self.origin and ordinary else {}
        exceptional = False

        def record(live: FrameType, kind: str, value: Any) -> Any:
            nonlocal last, exceptional
            if self.capped or self.active != active:
                return None
            if kind == "exception":
                exceptional = True
            elif kind == "return" and ordinary and last and not exceptional:
                self.spectrum.add(location, live.f_lineno, value, focus)
            elif kind == "line":
                exceptional = False
                line = live.f_lineno
                if indexes and (slots := indexes.get(line)):
                    self.locals.sample(live, location, line, slots, focus)
                if (file, line) not in self.seen:
                    self.seen.add((file, line))
                    self.counts[file][line] += 1
                    if self.counts[file][line] == 1:
                        self.standalone += 1
                if last:
                    self.all_arcs.add((file, last, line))
                if key:
                    calls = self.lines[key]
                    if line not in calls:
                        calls.add(line)
                        self.events += 1
                    if last and (last, line) not in self.arcs[key]:
                        self.arcs[key].add((last, line))
                        self.events += 1
                last = line
                if (
                    self.standalone + len(self.all_arcs) >= MAX_LINES
                    or self.events >= MAX_EVENTS
                ):
                    self.capped = True
            return record

        return record

    def export(self) -> dict[str, Any]:
        return {
            "trace_capped": self.capped,
            "jumps": [] if self.branches.limited else sorted(self.branches.edges),
            "jump_limit": self.branches.limited,
            "site_edges": sorted(self.sites) if len(self.sites) < MAX_PATHS else [],
            "effects": self.spectrum.export(),
            "local_effects": self.locals.export(),
            "local_limit": self.locals.limited,
            "effects_limited": self.spectrum.limited,
            "deep_paths": self.skipped_depth,
            "coverage": {p: sorted(counts.items()) for p, counts in self.counts.items()},
            "arcs": sorted(self.all_arcs),
            "routes": [
                (
                    test,
                    line,
                    route,
                    sorted(hits),
                    sorted(self.arcs.get((test, line, route), ())),
                )
                for (test, line, route), hits in sorted(self.lines.items())
            ],
        }
