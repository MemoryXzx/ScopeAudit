"""Bounded intra-procedural backward slices and observed call-site bridges.

A footprint is a prioritization hint. Unsupported aliases and control joins
leave ordinary candidates intact. Coordinates are UTF-8 AST columns.
"""

from __future__ import annotations

import ast
from collections import defaultdict
from dataclasses import dataclass, field

from .facts import dotted
from .targeted import Function, body_nodes


@dataclass
class Footprint:
    expressions: dict[int, list[tuple[int, int, int, str]]] = field(default_factory=dict)
    limited: bool = False

    def mark(self, node: ast.expr, score: int, reason: str) -> None:
        line = node.lineno
        stop = node.end_lineno or line
        if stop - line > 48:
            return
        for n in range(line, stop + 1):
            spans = self.expressions.setdefault(n, [])
            if len(spans) < 32:
                spans.append(
                    (
                        node.col_offset if n == line else 0,
                        (node.end_col_offset or 0) if n == stop else 1 << 30,
                        score,
                        reason,
                    )
                )

    def score(self, line: int, column: int | None = None) -> tuple[int, str]:
        return max(
            (
                (v, r)
                for a, b, v, r in self.expressions.get(line, ())
                if column is None or a <= column - 1 < b
            ),
            default=(0, ""),
        )


def observations(
    fn: Function, line: int | None, removed: bool
) -> tuple[frozenset[str], frozenset[int]]:
    """Recover checked fields, including unpacked locals and subscript projections."""
    names: set[str] = set()
    indices: set[int] = set()
    aliases: dict[str, tuple[ast.expr, int | None]] = {}
    duplicates: set[str] = set()
    for stmt in fn.body:
        if not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1:
            continue
        lhs = stmt.targets[0]
        parts = lhs.elts if isinstance(lhs, (ast.Tuple, ast.List)) else [lhs]
        for i, part in enumerate(parts):
            if isinstance(part, ast.Name):
                if part.id in aliases:
                    duplicates.add(part.id)
                aliases[part.id] = (stmt.value, i if len(parts) > 1 else None)
    todo: list[ast.AST] = []
    for node in body_nodes(fn):
        if (
            isinstance(node, ast.Assert)
            or isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Call)
            and dotted(node.value.func).split(".")[-1].startswith("assert")
        ) and (removed or node.lineno == line):
            todo.append(node)
    seen: set[ast.AST] = set()
    while todo and len(seen) < 640:
        n = todo.pop()
        if n in seen:
            continue
        seen.add(n)
        if isinstance(n, ast.Name) and n.id in aliases and n.id not in duplicates:
            value, slot = aliases[n.id]
            if value.lineno < n.lineno:
                if slot is not None:
                    indices.add(slot)
                todo.append(value)
        if isinstance(n, ast.Attribute) and not n.attr.startswith("assert"):
            names.add(n.attr.lstrip("_"))
        if isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Constant):
            field_ = n.slice.value
            if type(field_) is int and 0 <= field_ <= 64:
                indices.add(field_)
            if type(field_) is str and field_.isidentifier():
                names.add(field_.lstrip("_"))
        todo.extend(ast.iter_child_nodes(n))
    return frozenset(names), frozenset(indices)


def trace(fn: Function, attributes: frozenset[str], slots: frozenset[int]) -> Footprint:
    """Slice outputs, reaching assignments, mutating calls and enclosing conditions."""
    out = Footprint()
    bindings: dict[str, list[tuple[ast.stmt, ast.expr, bool]]] = defaultdict(list)
    guarded: dict[ast.AST, tuple[ast.expr, ...]] = {}
    focus: list[tuple[ast.expr, ast.AST, int, str]] = []
    paths: list[tuple[ast.AST, tuple[ast.expr, ...]]] = [(s, ()) for s in fn.body]
    while paths:
        n, g = paths.pop()
        if isinstance(n, (ast.Lambda, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if len(guarded) >= 2800:
            return Footprint(limited=True)
        guarded[n] = g
        if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and n.value:
            for target in n.targets if isinstance(n, ast.Assign) else [n.target]:
                lefts = target.elts if isinstance(target, (ast.Tuple, ast.List)) else [target]
                for i, lhs in enumerate(lefts):
                    expr = n.value
                    if (
                        len(lefts) > 1
                        and isinstance(expr, (ast.Tuple, ast.List))
                        and len(expr.elts) == len(lefts)
                    ):
                        expr = expr.elts[i]
                    key = dotted(lhs)
                    if key:
                        bindings[key].append((n, expr, bool(g) or isinstance(n, ast.AugAssign)))
                    if isinstance(lhs, ast.Attribute) and lhs.attr.lstrip("_") in attributes:
                        focus.append((expr, n, 162, "checked_field"))
                    if isinstance(lhs, ast.Subscript):
                        if name := dotted(lhs.value):
                            bindings[name].append((n, expr, True))
                        if (
                            isinstance(lhs.slice, ast.Constant)
                            and isinstance(lhs.slice.value, str)
                            and lhs.slice.value in attributes
                        ):
                            focus.append((expr, n, 162, "checked_field"))
        if isinstance(n, (ast.Return, ast.Yield, ast.YieldFrom, ast.Raise)):
            value = n.exc if isinstance(n, ast.Raise) else n.value
            if (
                isinstance(value, (ast.Tuple, ast.List))
                and slots
                and max(slots) < len(value.elts)
            ):
                for idx in sorted(slots):
                    focus.append((value.elts[idx], n, 130, "checked_slot"))
            elif isinstance(value, ast.Dict) and attributes:
                selected = [
                    v
                    for k, v in zip(value.keys, value.values, strict=True)
                    if isinstance(k, ast.Constant)
                    and isinstance(k.value, str)
                    and k.value in attributes
                ]
                focus.extend(
                    (
                        v,
                        n,
                        160 if selected else 40,
                        "checked_field" if selected else "return_expression",
                    )
                    for v in selected or [value]
                )
            elif value:
                focus.append((value, n, 50, "return_expression"))
        if (
            isinstance(n, ast.Expr)
            and isinstance(n.value, ast.Call)
            and isinstance(n.value.func, ast.Attribute)
        ):
            call = n.value
            func = n.value.func
            if func.attr in {
                "append",
                "extend",
                "update",
                "insert",
                "add",
                "write",
                "setdefault",
            }:
                receiver = dotted(func.value)
                if receiver:
                    bindings[receiver].append((n, call, True))
                if func.attr == "write":
                    focus.append((call, n, 48, "observed_write"))
        for child in ast.iter_child_nodes(n):
            branch = g
            if isinstance(n, (ast.If, ast.While)) and child is not n.test:
                branch = (*g[-7:], n.test)
            if isinstance(n, (ast.For, ast.AsyncFor)) and child is not n.iter:
                branch = (*g[-7:], n.iter)
            paths.append((child, branch))
    for definitions in bindings.values():
        definitions.sort(key=lambda d: d[0].lineno, reverse=True)
    visited: dict[ast.expr, int] = {}
    budget = 4096
    while focus and budget > 0:
        expr, owner, weight, reason = focus.pop()
        if weight <= visited.get(expr, 0):
            continue
        visited[expr] = weight
        out.mark(expr, weight, reason)
        for guard in guarded.get(owner, ()):
            # A constant return does not account for why the caller gets
            # this value. Its controlling predicate belongs to the same slice.
            literal = isinstance(expr, ast.Constant) and isinstance(owner, ast.Return)
            focus.append(
                (guard, guard, weight if literal else max(22, weight - 12), "slice_guard")
            )
        for part in ast.walk(expr):
            budget -= 1
            if budget < 0:
                break
            if not isinstance(part, (ast.Name, ast.Attribute)) or not isinstance(
                part.ctx, ast.Load
            ):
                continue
            for statement, rhs, maybe in bindings.get(dotted(part), ())[:40]:
                if statement.lineno >= part.lineno:
                    continue
                focus.append((rhs, statement, max(24, weight - 5), "reaching_write"))
                if not maybe:
                    break
    out.limited = bool(focus)
    return out
