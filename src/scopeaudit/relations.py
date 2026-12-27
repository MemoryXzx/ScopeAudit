"""Conditional implication for structurally identical, non-literal operands."""

from __future__ import annotations

import ast

from .facts import Fact, dotted, sig
from .witness import METHODS


def triple(s: ast.stmt) -> tuple[str, ast.expr, ast.expr] | None:
    if isinstance(s, ast.Assert):
        t = s.test
        if isinstance(t, ast.Compare) and len(t.ops) == 1:
            return type(t.ops[0]).__name__, t.left, t.comparators[0]
        if (
            isinstance(t, ast.Call)
            and isinstance(t.func, ast.Attribute)
            and len(t.args) == 1
            and not t.keywords
            and t.func.attr in {"startswith", "endswith"}
        ):
            return t.func.attr, t.func.value, t.args[0]
    if isinstance(s, ast.Expr) and isinstance(s.value, ast.Call):
        c = s.value
        if (
            isinstance(c.func, ast.Attribute)
            and dotted(c.func.value) == "self"
            and c.func.attr in METHODS
            and len(c.args) in (2, 3)
            and all(k.arg == "msg" for k in c.keywords)
        ):
            return METHODS[c.func.attr].__name__, c.args[0], c.args[1]
    return None


BUILTINS = {
    "int",
    "float",
    "str",
    "type",
    "bool",
    "bytes",
    "dict",
    "tuple",
    "list",
    "object",
    "set",
    "complex",
}


def permits_identity(a: ast.expr, b: ast.expr) -> bool:
    for x in (a, b):
        if isinstance(x, ast.Name) and x.id in BUILTINS:
            return False
        if isinstance(x, ast.Constant) and type(x.value) not in (str, bytes, float, int):
            return False
        if isinstance(x, ast.Call) and dotted(x.func) in {"type", "builtins.type"}:
            return False
    return True


def relax(old: ast.stmt, new: ast.stmt) -> tuple[str, str] | None:
    a, b = triple(old), triple(new)
    if not a or not b:
        return None
    op, x, y = a
    mode, u, v = b
    if op not in ("Is", "Eq", "Gt", "Lt", "NotEq"):
        return None
    if sig(x) == sig(y):
        return None
    left, right = sig(x), sig(y)
    first, second = sig(u), sig(v)
    same = (left, right) == (first, second)
    reverse = (left, right) == (second, first)
    if op == "Is" and mode == "Eq" and (same or reverse) and permits_identity(x, y):
        return "identity", "reflexive_non_singleton"
    if op == "Eq" and (same or reverse):
        if mode in {"GtE", "LtE"} and not any(
            isinstance(e, ast.Constant) and (e.value is None or type(e.value) is bool)
            for e in (x, y)
        ):
            return "order", "same_bound_ordered_values"
        if mode in {"startswith", "endswith", "In"} and not any(
            isinstance(e, (ast.List, ast.Dict, ast.Tuple, ast.Set))
            or (isinstance(e, ast.Constant) and not isinstance(e.value, (str, bytes)))
            for e in (x, y)
        ):
            return "text", "same_text_operands"
    if same and (op, mode) in {("Gt", "GtE"), ("Lt", "LtE")}:
        return "order", "same_bound_ordered_values"
    if op == "Eq" and mode == "In" and isinstance(v, (ast.Tuple, ast.List, ast.Set)):
        keys = {sig(e) for e in v.elts}
        if len(keys) > 1 and (
            (left == first and right in keys) or (right == first and left in keys)
        ):
            return "membership", "distinct_alternatives"
    # Only the same expected value with default tolerance.
    if (
        op == "Eq"
        and mode == "Eq"
        and not same
        and left == first
        and isinstance(v, ast.Call)
        and dotted(v.func) == "pytest.approx"
        and len(v.args) == 1
        and not v.keywords
        and sig(v.args[0]) == right
    ):
        return "tolerance", "nonzero_tolerance"
    return None


def symbolic(a: ast.stmt, b: ast.stmt) -> Fact | None:
    for x, y, direction in ((a, b, "wider"), (b, a, "narrower")):
        out = relax(x, y)
        if out:
            return {"relation": direction, "family": out[0], "assumption": out[1]}
    return None
