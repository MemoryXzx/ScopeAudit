"""One changed, top-level predicate at a time. This is not a suite verdict.

An expression shared by both sides is treated as one hypothetical scalar.
Assignments, fixtures, exceptions and reachability can invalidate that assumption.
"""

from __future__ import annotations

import ast
import copy
from collections import Counter

from .facts import Fact
from .meaning import bindings, boolean
from .witness import Changes, Unsupported, extract, functions, search


def checks(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[tuple[str, int, ast.expr]]:
    output = []
    for stmt in fn.body:
        if not isinstance(stmt, (ast.Assert, ast.Expr)):
            continue
        short = copy.copy(fn)
        short.body = [stmt]
        try:
            for expr in extract(short):
                output.append((ast.dump(expr), stmt.lineno, expr))
        except Unsupported:
            continue
    return output


def residual(
    a: list[tuple[str, int, ast.expr]], b: list[tuple[str, int, ast.expr]]
) -> list[tuple[int, ast.expr]]:
    inventory = Counter(s for s, _, _ in b)
    extras = []
    for shape, line, expr in a:
        if inventory[shape] > 0:
            inventory[shape] -= 1
        else:
            extras.append((line, expr))
    return extras


def subject(expr: ast.expr) -> ast.expr | None:
    if isinstance(expr, ast.Compare) and len(expr.ops) == 1:
        return expr.left
    if (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Name)
        and expr.func.id == "isinstance"
        and len(expr.args) == 2
    ):
        return expr.args[0]
    if isinstance(expr, (ast.Attribute, ast.Subscript, ast.Name, ast.Call)):
        return expr
    return None


def abstract(expr: ast.expr, string_only: bool = False) -> bytes:
    # The shared expression is never run or included in the serialized result.
    x = ast.Name("observed", ast.Load())
    node = copy.deepcopy(expr)
    if isinstance(node, ast.Compare):
        node.left = x
    elif (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "isinstance"
        and len(node.args) == 2
    ):
        node.args[0] = x
    else:
        node = x
    guard = "    assert isinstance(observed, str)\n" if string_only else ""
    return (
        "def test_local(observed):\n" + guard + "    assert " + ast.unparse(node) + "\n"
    ).encode()


def local_search(left: bytes, right: bytes, *, changes: Changes | None = None) -> list[Fact]:
    try:
        if changes:
            old, new, bound = changes.old, changes.new, changes.bound
        else:
            ta, tb = ast.parse(left), ast.parse(right)
            old, new, bound = functions(ta), functions(tb), bindings(ta) | bindings(tb)
        records = []
        for key in changes.names if changes else sorted(old.keys() & new.keys()):
            if not changes and ast.dump(old[key]) == ast.dump(new[key]):
                continue
            a, b = checks(old[key]), checks(new[key])
            removed, added = residual(a, b), residual(b, a)
            if len(removed) != 1 or len(added) != 1:
                continue
            (i, p), (j, q) = removed[0], added[0]
            x, y = subject(p), subject(q)
            if (
                not isinstance(x, (ast.Name, ast.Call, ast.Attribute, ast.Subscript))
                or y is None
            ):
                continue
            if boolean(x, bound) or ast.dump(x) != ast.dump(y):
                continue
            # Do not silently treat unrelated variables as the same subject.
            string_only = all(
                isinstance(expr, ast.Compare)
                and isinstance(expr.comparators[0], ast.Constant)
                and isinstance(expr.comparators[0].value, str)
                for expr in (p, q)
            )
            lhs, rhs = abstract(p, string_only), abstract(q, string_only)
            if lhs == rhs:
                continue
            for row in search(lhs, rhs):
                if row["subject"] == "observed":
                    records.append(
                        {
                            **row,
                            "test": key,
                            "line": j,
                            "previous_line": i,
                            "assumption": "same_scalar_at_this_assertion_only",
                            "string_only": string_only,
                        }
                    )
        return records
    except (Unsupported, ValueError, SyntaxError, RecursionError, LookupError, OverflowError):
        return []
