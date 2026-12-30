"""Optional case-to-line evidence for ranking omissions, never proof of independence."""

from __future__ import annotations

import ast
import base64
import binascii
import hashlib
import re
import warnings
from collections import Counter
from pathlib import Path
from typing import Any

from .gitio import InputError, read_disk, test_path

Fact = dict[str, Any]
MAX_LINES = 200_000
MAX_VISITS = 400_000
MAX_PER_FILE = 32_768
WIDTH = 12


def _tokens(data: bytes) -> bytes | None:
    """Compare line identities without persisting their contents."""
    if not data or data.count(b"\n") >= MAX_PER_FILE:
        return None
    # Match Python's universal newlines without splitting on form feeds.
    lines = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n").split(b"\n")
    if len(lines) > MAX_PER_FILE:
        return None
    return b"".join(hashlib.blake2b(line, digest_size=WIDTH).digest() for line in lines)


def replaced(encoded: str, data: bytes) -> tuple[set[int], bool, set[int]]:
    """Use old coordinates. An insertion or ambiguous shift needs a wider fallback."""
    if not isinstance(encoded, str) or len(encoded) > 2 * MAX_PER_FILE * WIDTH:
        return set(), True, set()
    try:
        old = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        return set(), True, set()
    new = _tokens(data)
    if not new or not old or len(old) % WIDTH or new == old:
        return set(), True, set()
    if len(old) == len(new):
        changes = {
            i // WIDTH + 1
            for i in range(0, len(old), WIDTH)
            if old[i : i + WIDTH] != new[i : i + WIDTH]
        }
        return changes, False, changes
    # For length changes use the envelope of all edits, not a quadratic diff.
    start = 0
    while (
        start < min(len(old), len(new))
        and old[start : start + WIDTH] == new[start : start + WIDTH]
    ):
        start += WIDTH
    end = len(old)
    tail = len(new)
    while min(end, tail) > start and old[end - WIDTH : end] == new[tail - WIDTH : tail]:
        end -= WIDTH
        tail -= WIDTH
    # Include the two neighbours to prioritize tests for a pure insertion.
    return (
        set(range(max(1, start // WIDTH), min(end // WIDTH + 1, len(old) // WIDTH) + 1)),
        True,
        set(range(start // WIDTH + 1, tail // WIDTH + 1)),
    )


def _words(name: str) -> set[str]:
    # Strip parameters before splitting, never use parameter values as labels.
    name = name.partition("[")[0]
    parts = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|[0-9]+", name)
    return {p.lower() for p in parts if len(p) >= 3} - {"self", "cls", "test", "init"}


def changed_names(data: bytes, lines: set[int]) -> set[str]:
    """Secondary sort for equal line hits only. No new file reads or imports."""
    if len(lines) > 80 or len(data) > 1 << 20:
        return set()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(data.decode("utf-8-sig"))
    except (SyntaxError, UnicodeError, RecursionError, OverflowError, ValueError):
        return set()
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if any(node.lineno <= n <= (node.end_lineno or node.lineno) for n in lines):
                names.update(_words(node.name))
        elif (
            isinstance(node, (ast.Name, ast.Attribute))
            and node.lineno in lines
            and isinstance(node.ctx, ast.Store)
        ):
            names.update(_words(node.id if isinstance(node, ast.Name) else node.attr))
    return names


class CaseIndex:
    def __init__(self) -> None:
        from concurrent.futures import ThreadPoolExecutor
        from threading import Thread

        self.thread_start = getattr(Thread.start, "__code__", None)
        self.submit = getattr(ThreadPoolExecutor.submit, "__code__", None)
        self.handoffs: set[str] = set()
        self.seconds: dict[str, float] = {}
        self.hits: dict[str, dict[str, set[int]]] = {}
        self.observed: set[str] = set()
        self.tokens: dict[str, str] = {}
        self.shared: dict[str, set[int]] = {}
        self.shared_depth = 0
        self.lines = 0
        self.visits = 0
        self.reason = ""

    def handoff(self, code: Any, case: str) -> bool:
        # A worker can execute a changed line outside the main thread.
        # Preserve the file candidate, without attaching unrelated worker
        # callbacks to an active test or changing global threading hooks.
        if code is self.thread_start or code is self.submit:
            if case:
                self.handoffs.add(case)
            return True
        return False

    def note(self, case: str, path: str, line: int) -> bool:
        """Return True on a repeat. Save shared setup evidence even for repeats."""
        if self.reason or line <= 0:
            return False
        if self.shared_depth:
            self.shared.setdefault(path, set()).add(line)
        cases = self.hits.get(path)
        if cases is None:
            cases = self.hits[path] = {}
        used = cases.get(case)
        if used is None:
            used = cases[case] = set()
        if line in used:
            return True
        if self.visits >= MAX_VISITS:
            self.reason = "case_index_limit"
            return False
        self.visits += 1
        used.add(line)
        return False

    def seal(self, path: str, body: bytes) -> None:
        if self.reason or path not in self.hits or test_path(path):
            return
        raw = _tokens(body)
        if raw and self.lines + len(raw) // WIDTH <= MAX_LINES:
            self.tokens[path] = base64.b64encode(raw).decode("ascii")
            self.lines += len(raw) // WIDTH

    def export(self, *, worker: bool = False) -> Fact:
        if self.reason:
            return {"state": self.reason}
        paths = self.hits.keys() if worker else self.tokens.keys()
        result: Fact = {
            "state": "recorded",
            "observed": sorted(self.observed - self.handoffs),
            "thread_handoffs": sorted(self.handoffs),
            "cost_ms": {
                test: max(1, min(3600000, round(seconds * 1000)))
                for test, seconds in self.seconds.items()
            },
            "shared": {k: sorted(v) for k, v in self.shared.items() if k in paths},
            "visits": {p: {k: sorted(v) for k, v in self.hits[p].items()} for p in paths},
        }
        if not worker:
            result["lines"] = self.tokens
        return result

    def merge(self, record: Fact) -> None:
        if record.get("state") != "recorded":
            self.reason = record.get("state", "incomplete_worker")
            return
        self.observed.update(record["observed"])
        self.handoffs.update(record.get("thread_handoffs", ()))
        for case, cost in record.get("cost_ms", {}).items():
            if type(cost) is int and 0 < cost <= 3600000:
                self.seconds[case] = cost / 1000
        for path, lines in record.get("shared", {}).items():
            self.shared.setdefault(path, set()).update(lines)
        for path, cases in record["visits"].items():
            for case, lines in cases.items():
                for line in lines:
                    self.note(case, path, line)


def prioritize(
    root: Path,
    old: Fact,
    index: Fact | None,
    watched: Fact,
    changes: set[str],
    missing: set[str],
    chains: dict[str, list[str]],
) -> Fact:
    """Retain every file-level suspect as a reviewable fallback."""
    from .evidence import digest, impact, valid

    suspects = missing.intersection(chains)
    result: Fact = {
        "candidates": sorted(suspects),
        "file_candidates": sorted(suspects),
        "deferred": [],
        "hit_lines": {},
        "ranking": "file",
    }
    if not suspects or not isinstance(index, dict) or index.get("state") != "recorded":
        return result
    if not all(isinstance(index.get(k), dict) for k in ("lines", "visits")):
        return result
    ids = index.get("observed")
    if not isinstance(ids, list) or not all(isinstance(k, str) for k in ids):
        return result
    observed = set(ids)
    affinity: Counter[str] = Counter()
    scores: Counter[str] = Counter()
    detail: dict[str, dict[str, list[int]]] = {}
    fallback = set(changes)
    new_positions: dict[str, set[int]] = {}
    for path in sorted(changes):
        if path not in index["lines"] or not valid(path) or not watched.get(path):
            continue
        try:
            body = read_disk(root, path)
        except (OSError, InputError):
            continue
        if digest(body) != watched[path]:
            continue
        affected, uncertain, new_lines = replaced(index["lines"][path], body)
        if not affected:
            continue
        visits = index["visits"].get(path)
        if not isinstance(visits, dict):
            continue
        new_positions[path] = new_lines
        found = False
        symbols = changed_names(body, new_lines) if len(suspects) > 1 else set()
        for case, visited in visits.items():
            if case not in suspects:
                continue
            if not isinstance(visited, list) or not all(
                type(n) is int and n > 0 for n in visited
            ):
                return result
            overlap = affected.intersection(visited)
            if not overlap:
                continue
            found = True
            scores[case] += len(overlap)
            if symbols:
                affinity[case] += len(symbols.intersection(_words(case.partition("::")[2])))
            detail.setdefault(case, {})[path] = sorted(overlap)[:20]
        shared = index.get("shared", {})
        if not isinstance(shared, dict) or not isinstance(shared.get(path, []), list):
            return result
        common = shared.get(path, [])
        if not all(type(n) is int and n > 0 for n in common):
            return result
        if found and not uncertain and not affected.intersection(common):
            fallback.discard(path)
    if not scores:
        return result
    # Keep file-level evidence for files with no direct hit and cases with
    # uncertain tracing. The remaining cases are not silently called safe.
    keep = set(scores) | suspects.difference(observed)
    if fallback:
        keep.update(suspects.intersection(impact(old, fallback)))
    queue = sorted(keep, key=lambda k: (-scores[k], -affinity[k], k))
    # A handoff can move the only relevant line to a different thread.
    # Interleave one such file candidate per four, preserving all suspects.
    handoffs = index.get("thread_handoffs", [])
    if not isinstance(handoffs, list) or not all(isinstance(t, str) for t in handoffs):
        return result
    indirect = set(handoffs).intersection(keep) - set(scores)
    if indirect:
        regular = [k for k in queue if k not in indirect]
        workers = [k for k in queue if k in indirect]
        queue = []
        for i, k in enumerate(workers):
            queue.extend(regular[3 * i : 3 * i + 3])
            queue.append(k)
        queue.extend(regular[3 * len(workers) :])
        result["untraced_workers"] = workers
    result.update(
        candidates=queue,
        name_matches={k: n for k, n in affinity.items() if n},
        deferred=sorted(suspects - keep),
        hit_lines=detail,
        ranking="case_lines",
    )
    if index.get("cost_ms"):
        from .scheduling import rank, signals

        features = signals(root, watched, result, index, new_positions)
        if features:
            result["legacy_order"] = queue
            result["schedule"] = features
            result["candidates"] = rank(
                queue,
                detail,
                result["name_matches"],
                features,
                result.get("untraced_workers", []),
            )
    return result


class LineMonitor:
    """PEP 669 for saving an index on CPython 3.12+. Do not restart other tools."""

    def __init__(self, inputs: Any) -> None:
        import sys
        import threading

        self.inputs = inputs
        self.index: CaseIndex = inputs.index
        self.monitor: Any = getattr(sys, "monitoring", None)
        self.preserve_start = sys.version_info >= (3, 13)
        self.owner = threading.get_ident()
        self.get_ident = threading.get_ident
        self.tool: int | None = None
        self.active: dict[int, tuple[Any, str]] = {}
        self.disabled: dict[int, Any] = {}

    def begin(self) -> bool:
        mon = self.monitor
        if mon is None:
            return False
        for tool in (3, 4):
            if mon.get_tool(tool) is not None:
                continue
            try:
                mon.use_tool_id(tool, "scopeaudit-cases")
            except ValueError:
                continue
            self.tool = tool
            try:
                mon.register_callback(tool, mon.events.PY_START, self.enter)
                mon.register_callback(tool, mon.events.PY_RESUME, self.enter)
                mon.register_callback(tool, mon.events.LINE, self.line)
                mon.set_events(tool, mon.events.PY_START | mon.events.PY_RESUME)
            except BaseException:
                self.close()
                raise
            return True
        return False

    def enter(self, code: Any, offset: int) -> Any:
        mon = self.monitor
        # On CPython 3.13+ a one-line function can share its first line
        # event with entry. Disabling PY_START can hide later callers.
        if self.preserve_start and id(code) in self.active:
            return None
        # Never disable the handoff site on first execution. Another test
        # can submit work through the same code object.
        if self.index.handoff(code, self.inputs.running):
            return None
        if self.index.reason or not code.co_filename.endswith(".py"):
            return mon.DISABLE
        name = self.inputs.local(code.co_filename)
        if name in self.inputs.start and name not in self.inputs.scanned_tests:
            if len(self.active) >= MAX_LINES:
                self.index.reason = "case_index_limit"
                return mon.DISABLE
            if id(code) not in self.active:
                self.active[id(code)] = (code, name)
                mon.set_local_events(self.tool, code, mon.events.LINE)
            if self.preserve_start:
                return None
        return mon.DISABLE

    def line(self, code: Any, line: int) -> Any:
        case = self.inputs.running
        if (
            case
            and self.get_ident() == self.owner
            and case in self.inputs.cases
            and self.index.note(case, self.active[id(code)][1], line)
        ):
            # Stop just this bytecode location for the current case. Keep
            # watching unvisited branches and avoid rearming cold functions.
            self.disabled[id(code)] = code
            return self.monitor.DISABLE
        return None

    def rearm(self) -> None:
        """Re-enable only our own hot code objects. Leave other tools alone."""
        if not self.disabled:
            return
        mon, tool = self.monitor, self.tool
        if tool is None or mon.get_tool(tool) != "scopeaudit-cases":
            self.index.reason = "tracer_changed"
            return
        for code in self.disabled.values():
            mon.set_local_events(tool, code, 0)
            mon.set_local_events(tool, code, mon.events.LINE)
        self.disabled.clear()

    def close(self) -> None:
        mon, tool = self.monitor, self.tool
        if tool is None:
            return
        if mon.get_tool(tool) != "scopeaudit-cases":
            self.index.reason = "tracer_changed"
            return
        mon.set_events(tool, 0)
        for code, _ in self.active.values():
            mon.set_local_events(tool, code, 0)
        for event in (mon.events.PY_START, mon.events.PY_RESUME, mon.events.LINE):
            mon.register_callback(tool, event, None)
        mon.free_tool_id(tool)
        self.tool = None
        self.active.clear()
        self.disabled.clear()
