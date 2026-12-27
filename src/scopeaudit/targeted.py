"""Derive a small, explicit integer return fault from a wider observable.

No source evaluation, importing, solver, or unrestricted template substitution.
A reachable return and a distinguishing value are both hypotheses until the
paired controls, line trace and repeat runs pass.
"""

from __future__ import annotations

import ast
import hashlib
import operator
import re
from collections.abc import Iterator

from .facts import Fact, dotted

OPS = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "==": operator.eq,
    "!=": operator.ne,
}
Function = ast.AsyncFunctionDef | ast.FunctionDef


def values(bounds: list[str]) -> tuple[int, int] | None:
    if len(bounds) != 2:
        return None
    terms = []
    for term in bounds:
        m = re.fullmatch(r"(<=|>=|<|>|==|!=) (-?[0-9]{1,9})", term)
        if not m:
            return None
        terms.append((m[1], int(m[2])))
    (old, base), (new, target) = terms
    a, b = OPS[old], OPS[new]
    accepted = base + {"<": -1, ">": 1}.get(old, 0)
    if not a(accepted, base) or not b(accepted, target):
        return None
    for value in (accepted + 1, accepted - 1, target, target + 1, target - 1):
        if b(value, target) and not a(value, base):
            return accepted, value
    return None


def body_nodes(fn: Function) -> Iterator[ast.AST]:
    todo: list[ast.AST] = list(fn.body)
    while todo:
        item = todo.pop()
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        yield item
        todo.extend(ast.iter_child_nodes(item))


def class_factory(fn: Function) -> bool:
    """A simple @classmethod returning cls(...) or a uniquely bound instance."""
    if not any(dotted(item) == "classmethod" for item in fn.decorator_list) or not fn.args.args:
        return False
    cls = fn.args.args[0].arg

    def constructed(node: ast.AST | None) -> bool:
        return (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == cls
        )

    last = fn.body[-1]
    if not isinstance(last, ast.Return):
        return False
    val = last.value
    if constructed(val):
        return True
    if not isinstance(val, ast.Name):
        return False
    stores = [
        i
        for i in body_nodes(fn)
        if isinstance(i, ast.Name)
        and isinstance(i.ctx, (ast.Store, ast.Del))
        and i.id == val.id
    ]
    return len(stores) == 1 and any(
        isinstance(n, ast.Assign) and n.targets == stores and constructed(n.value)
        for n in fn.body
    )


def return_sites(fn: Function, path: str, content: bytes, bounds: list[str]) -> Iterator[Fact]:
    case = values(bounds)
    if case is None:
        return
    before, after = case
    nodes = list(body_nodes(fn))
    if any(isinstance(n, (ast.Yield, ast.YieldFrom)) for n in nodes):
        return
    lines = content.split(b"\n")
    origin = hashlib.sha256(content).hexdigest()
    sites = sorted(
        (n for n in nodes if isinstance(n, ast.Return)),
        key=lambda r: (r not in fn.body, -r.lineno),
    )
    for node in sites[:8]:
        if not node.value or node.lineno != node.end_lineno or node.lineno > len(lines):
            continue
        if isinstance(node.value, ast.Constant) and (
            type(node.value.value) is not int or node.value.value != before
        ):
            continue
        line = lines[node.lineno - 1]
        chunk = line[node.col_offset : node.end_col_offset]
        if not (chunk.startswith(b"return ") and len(chunk) < 768 and line.count(chunk) == 1):
            continue
        try:
            original = chunk.decode("utf8")
        except UnicodeError:
            continue
        # Keep evaluation of the original expression exactly once. Never
        # change True, other integer values, or an int subclass by equality.
        replacement = (
            f"return (lambda _sa: {after} if type(_sa) is int and _sa == {before} else _sa)"
            f"(({original[7:]}))"
        )
        yield {
            "target": path,
            "operator": "integer-return",
            "site": node.lineno,
            "source_sha256": origin,
            "before": original,
            "after": replacement,
            "input": before,
            "output": after,
        }
