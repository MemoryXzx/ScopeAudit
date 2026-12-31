"""One pair of parsed modules shared by all review passes, and optional bounded reuse."""

from __future__ import annotations

import ast
import hashlib
import json
from bisect import bisect_left
from collections import Counter, OrderedDict, defaultdict
from contextlib import suppress

from . import oracle
from .facts import Fact, parse, sig
from .local import local_search
from .meaning import bindings
from .refactor import align
from .witness import Changes, Unsupported, functions, search


def _distinguish_reassignments(trees: dict[str, ast.Module], result: Fact) -> None:
    """A repeated check may observe a different value after a local write.

    Only refine an ambiguous removal. The ordinal is private to this paired
    review, so old snapshots remain comparable. It is a lexical boundary,
    not a claim about the path taken at runtime.
    """
    before, after = result["old"]["tests"], result["new"]["tests"]
    functions_by_side = None
    for name in before.keys() & after.keys():
        groups: list[Counter[str]] = []
        for side in (before, after):
            groups.append(Counter(c["left"] for c in side[name]["checks"] if c["left"]))
        old, new = groups
        candidates = {key for key, count in old.items() if count > 1 and 0 < new[key] < count}
        if not candidates:
            continue
        if functions_by_side is None:
            functions_by_side = [functions(trees[k]) for k in ("old", "new")]
        for lookup, side in zip(functions_by_side, (before, after), strict=True):
            if name not in lookup:
                continue
            writes: dict[str, list[int]] = defaultdict(list)
            pending: list[ast.AST] = list(lookup[name].body)
            while pending:
                node = pending.pop()
                if isinstance(
                    node,
                    (
                        ast.FunctionDef,
                        ast.AsyncFunctionDef,
                        ast.ClassDef,
                        ast.Lambda,
                        ast.ListComp,
                        ast.SetComp,
                        ast.DictComp,
                        ast.GeneratorExp,
                    ),
                ):
                    continue
                if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                    key = sig(ast.Name(id=node.id, ctx=ast.Load()))
                    if key in candidates:
                        writes[key].append(node.lineno)
                pending.extend(ast.iter_child_nodes(node))
            for lines in writes.values():
                lines.sort()
            for check in side[name]["checks"]:
                if check["left"] in candidates:
                    positions = writes.get(check["left"], [])
                    check["binding_index"] = bisect_left(positions, check["line"])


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
    _distinguish_reassignments(trees, result)
    try:
        changes = Changes.from_parsed(
            trees["old"], trees["new"], result["old"], result["new"], bound
        )
    except (RecursionError, ValueError, Unsupported):
        return result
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
