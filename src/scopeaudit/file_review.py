"""One pair of parsed modules shared by all review passes, and optional bounded reuse."""

from __future__ import annotations

import ast
import hashlib
import json
from collections import Counter, OrderedDict, defaultdict
from contextlib import suppress

from . import oracle
from .facts import Fact, parse, sig
from .local import local_search
from .localinfo import Function
from .meaning import bindings
from .observations import distinguish
from .refactor import align
from .witness import Changes, Unsupported, search


def _relocated(changes: Changes, before: Fact, after: Fact) -> None:
    """Mark structural evidence for review, never erase a removed test."""
    added = changes.new.keys() - changes.old.keys()
    if not added or len(added) > 64:
        return

    def key(name: str, info: Fact) -> tuple[str, str, bool]:
        return name.rpartition("::")[0], info["signature"], info["async"]

    def _plain(fn: Function, name: str) -> bool:
        return (
            "::" not in name
            and isinstance(fn, ast.FunctionDef)
            and not any(isinstance(a, ast.arg) for a in ast.walk(fn.args))
            and not fn.decorator_list
            and all(isinstance(s, ast.Assert) for s in fn.body)
        )

    groups: dict[tuple[str, str, bool], list[list[str]]] = defaultdict(list)
    fresh: Counter[str] = Counter()
    for name in sorted(added):
        info = after.get(name)
        fn = changes.new[name]
        if (
            info
            and info["checks"]
            and not (info["marks"] or fn.decorator_list or info["hazards"])
        ):
            groups[key(name, info)].append([sig(s) for s in fn.body])
            if _plain(fn, name):
                fresh.update(sig(s) for s in fn.body)
    for name, fn in changes.old.items():
        info = before.get(name)
        if not info or fn.decorator_list or info["marks"] or len(info["lines"]) != 1:
            continue
        peers = groups.get(key(name, info))
        if not peers:
            continue
        if name not in after:
            prior = [sig(s) for s in fn.body]
            if (len(fn.body) == 1 and isinstance(fn.body[0], ast.Pass)) or any(
                len(p) > len(prior) and p[: len(prior)] == prior for p in peers
            ):
                info["recheck_move"] = [fn.lineno]
        elif (
            fresh
            and name in changes.new
            and _plain(fn, name)
            and _plain(changes.new[name], name)
        ):
            # Only a complete split into new siblings can explain the loss.
            # Consume checks once, so a duplicated check cannot cover two deletions.
            current = Counter(sig(s) for s in changes.new[name].body)
            moved = Counter(sig(s) for s in fn.body) - current
            if moved and moved <= fresh and moved.keys().isdisjoint(current):
                info["recheck_move"] = [s.lineno for s in fn.body if sig(s) in moved]
                fresh.subtract(moved)


def analyze_file(path: str, a: bytes | None, b: bytes | None, witness: bool) -> Fact:
    result: Fact = {
        "old": None,
        "new": None,
        "local_checks": [],
        "witnesses": [],
        "predicate_changes": [],
    }
    trees = {}
    bound = frozenset[str]()
    for key, content in (("old", a), ("new", b)):
        if content is None:
            continue
        try:
            tree = ast.parse(content, filename=path)
        except (SyntaxError, ValueError, RecursionError, LookupError, OverflowError) as exc:
            result[key] = {
                "error": "parse_error",
                "line": getattr(exc, "lineno", None),
                "tests": {},
            }
            continue
        trees[key] = tree
    if len(trees) == 2:
        # Keep the original parse/analysis-limit diagnostics for pathological inputs.
        with suppress(ValueError, RecursionError, OverflowError):
            trees["old"], trees["new"] = align(trees["old"], trees["new"])
    for key, tree in trees.items():
        names = bindings(tree)
        bound = bound | names
        content = a if key == "old" else b
        assert content is not None
        result[key] = parse(path, content, module=tree, bound=names)
    if (
        len(trees) != 2
        or a is None
        or b is None
        or result["old"].get("error")
        or result["new"].get("error")
    ):
        return result
    distinguish(trees, result)
    try:
        changes = Changes.from_parsed(
            trees["old"], trees["new"], result["old"], result["new"], bound
        )
    except (RecursionError, ValueError, Unsupported):
        return result
    with suppress(ValueError, RecursionError, OverflowError):
        _relocated(changes, result["old"]["tests"], result["new"]["tests"])
    # A changed local helper may affect byte-for-byte identical test functions.
    result["updated_helpers"] = []
    result["predicate_changes"] = oracle.analyze(
        a, b, changes=changes, updated_helpers=result["updated_helpers"]
    )
    if witness:
        result["local_checks"] = local_search(a, b, changes=changes)
        result["witnesses"] = search(a, b, changes=changes)
    return result


class FileCache:
    """Single-process LRU. Cache summaries only, never the source, AST or a Git verdict.

    All Git resolution, input checks, moves across files and aggregation are fresh.
    Serialized results also prevent mutation of entries by the caller.
    """

    def __init__(self, limit: int = 16 * 1024 * 1024, entries: int = 384) -> None:
        self.limit = limit
        self.entries = entries
        self.used = 0
        self.hits = 0
        self.misses = 0
        self._records: OrderedDict[tuple[str, bytes | None, bytes | None, bool], bytes] = (
            OrderedDict()
        )

    def review(self, path: str, a: bytes | None, b: bytes | None, witness: bool) -> Fact:
        key = (
            path,
            hashlib.sha256(a).digest() if a is not None else None,
            hashlib.sha256(b).digest() if b is not None else None,
            witness,
        )
        raw = self._records.get(key)
        if raw is not None:
            self.hits += 1
            self._records.move_to_end(key)
            result: Fact = json.loads(raw)
            return result
        self.misses += 1
        result = analyze_file(path, a, b, witness)
        raw = json.dumps(result, ensure_ascii=True, separators=(",", ":")).encode("ascii")
        if len(raw) <= self.limit and self.entries > 0:
            while self.used + len(raw) > self.limit or len(self._records) >= self.entries:
                _, evicted = self._records.popitem(last=False)
                self.used -= len(evicted)
            self.used += len(raw)
            self._records[key] = raw
        return result
