"""Straight-line facts. Unknown types and ambiguous writes stay unknown."""

from __future__ import annotations

import ast
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .type_evidence import Hints

from .meaning import boolean

Function = ast.FunctionDef | ast.AsyncFunctionDef
CONTAINERS = frozenset({"tuple", "list", "set", "dict", "frozenset"})
SCALARS = frozenset({"str", "bytes", "bool", "int", "float"})


def bindings_in(node: ast.AST) -> Counter[str]:
    """Count possible writes, over-approximating nested scopes and branches."""
    keys: Counter[str] = Counter()
    for n in ast.walk(node):
        if (
            isinstance(n, ast.Subscript)
            and isinstance(n.value, ast.Name)
            and not isinstance(n.ctx, ast.Load)
        ):
            keys[n.value.id] += 1
        elif (
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and isinstance(n.func.value, ast.Name)
            and n.func.attr
            in {
                "append",
                "insert",
                "clear",
                "extend",
                "update",
                "sort",
                "reverse",
                "remove",
                "pop",
                "discard",
                "add",
            }
        ):
            keys[n.func.value.id] += 1
        elif isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load):
            keys[n.id] += 1
        elif isinstance(n, ast.arg):
            keys[n.arg] += 1
        elif isinstance(n, ast.alias):
            keys[n.asname or n.name.split(".")[0]] += 1
        elif (
            isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            or isinstance(n, (ast.MatchAs, ast.MatchStar, ast.ExceptHandler))
            and n.name
        ):
            keys[str(n.name)] += 1
        elif isinstance(n, ast.MatchMapping) and n.rest:
            keys[n.rest] += 1
        elif isinstance(n, (ast.Global, ast.Nonlocal)):
            keys.update(n.names)
    return keys


def annotation(x: ast.expr | None, bound: frozenset[str]) -> str:
    if isinstance(x, ast.Subscript):
        x = x.value
    if isinstance(x, ast.Name) and x.id not in bound and x.id in CONTAINERS | SCALARS:
        return x.id
    return ""


@dataclass(frozen=True)
class Binding:
    line: int
    value: ast.expr | None
    kind: str


class Environment:
    def __init__(self, fn: Function, bound: frozenset[str], hints: Hints | None = None) -> None:
        counts = bindings_in(fn)
        self.bound = bound
        self.hints = hints
        self.shadowed = frozenset(counts)
        self.table: dict[str, Binding] = {}
        for p in [*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs]:
            if counts[p.arg] == 1:
                self.table[p.arg] = Binding(
                    0,
                    None,
                    annotation(p.annotation, bound)
                    or (
                        hints.annotation(p.annotation) if hints and "bool" not in bound else ""
                    ),
                )
        expr: ast.expr | None
        for stmt in fn.body:
            hint = ""
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                key, expr = stmt.targets[0], stmt.value
            elif isinstance(stmt, ast.AnnAssign):
                key, expr = stmt.target, stmt.value
                hint = annotation(stmt.annotation, bound) or (
                    hints.annotation(stmt.annotation) if hints and "bool" not in bound else ""
                )
            else:
                continue
            if (
                not isinstance(key, ast.Name)
                or counts[key.id] != 1
                or expr is None
                or len(self.table) >= 128
            ):
                continue
            kind = self.kind(expr, stmt.lineno)
            if hint and kind and hint != kind:
                continue
            self.table[key.id] = Binding(stmt.end_lineno or stmt.lineno, expr, kind or hint)

    def before(self, name: str, line: int) -> Binding | None:
        item = self.table.get(name)
        return item if item and item.line < line else None

    def kind(self, x: ast.expr, line: int) -> str:
        if isinstance(x, ast.Name):
            entry = self.before(x.id, line)
            return entry.kind if entry else ""
        if self.hints and (found := self.hints.kind(x, line, self)):
            return found if found != "bool" or "bool" not in self.bound else ""
        if isinstance(x, (ast.List, ast.ListComp)):
            return "list"
        if isinstance(x, ast.Tuple):
            return "tuple"
        if isinstance(x, (ast.Dict, ast.DictComp)):
            return "dict"
        if isinstance(x, (ast.Set, ast.SetComp)):
            return "set"
        if isinstance(x, ast.Constant):
            return type(x.value).__name__
        if boolean(x, self.bound) or isinstance(x, ast.UnaryOp) and isinstance(x.op, ast.Not):
            return "bool"
        if (
            isinstance(x, ast.Call)
            and isinstance(x.func, ast.Name)
            and x.func.id not in self.bound
        ):
            if x.func.id == "sorted":
                return "list"
            if x.func.id in CONTAINERS:
                return x.func.id
        return ""

    def typed(self, kinds: frozenset[str], line: int) -> frozenset[str]:
        return frozenset(k for k, v in self.table.items() if v.kind in kinds and v.line < line)

    def boolean(self, x: ast.expr, line: int) -> bool:
        return self.kind(x, line) == "bool"
