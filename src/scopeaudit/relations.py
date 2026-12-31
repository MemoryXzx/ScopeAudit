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


def _factor(node: ast.expr) -> int | None:
    sign = 1
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        node, sign = node.operand, -1
    if isinstance(node, ast.Constant) and type(node.value) is int and abs(node.value) <= 10**6:
        return sign * node.value
    return None


def _plane(stmt: ast.stmt) -> tuple[dict[str, int], int] | None:
    """Collect a*x + b*y <= k, under the built-in integer assumption only."""
    t = triple(stmt)
    if not t or t[0] not in ("Lt", "LtE", "Gt", "GtE"):
        return None
    op, left, right = t
    if op in ("Gt", "GtE"):
        left, right = right, left
    bound = -int(op in ("Lt", "Gt"))
    terms: dict[str, int] = {}
    pending = [(left, 1), (right, -1)]
    for _ in range(32):
        if not pending:
            if len(terms) == 2 and all(terms.values()) and abs(bound) <= 10**6:
                return terms, bound
            return None
        node, scale = pending.pop()
        if abs(scale) > 10**6:
            return None
        if isinstance(node, ast.Name) and len(node.id) <= 24:
            terms[node.id] = terms.get(node.id, 0) + scale
        elif (number := _factor(node)) is not None:
            bound -= number * scale
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            pending.append((node.operand, -scale))
        elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
            pending.append((node.left, scale))
            pending.append((node.right, -scale if isinstance(node.op, ast.Sub) else scale))
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            if (factor := _factor(node.left)) is not None:
                pending.append((node.right, scale * factor))
            elif (factor := _factor(node.right)) is not None:
                pending.append((node.left, scale * factor))
            else:
                return None
        else:
            return None
    return None


def _linear(old: ast.stmt, new: ast.stmt) -> Fact | None:
    first, last = _plane(old), _plane(new)
    if not first or not last or first[0].keys() != last[0].keys():
        return None
    x, y = sorted(first[0])
    a, b, m = first[0][x], first[0][y], first[1]
    c, d, n = last[0][x], last[0][y], last[1]
    samples: dict[str, dict[str, int]] = {}

    def check(i: int, j: int) -> None:
        before, after = a * i + b * j <= m, c * i + d * j <= n
        if before != after:
            samples.setdefault("new_only" if after else "old_only", {x: i, y: j})

    # Prefer short witnesses at axis intercepts. A finite sample cannot
    # establish implication. Only same-facing parallel planes allow it.
    for fixed in (0, 1, -1):
        for u, v, k in ((a, b, m), (c, d, n)):
            for offset in (0, 1, -1):
                check((k - fixed * v) // u + offset, fixed)
                check(fixed, (k - fixed * u) // v + offset)
    det = a * d - b * c
    if det or a * c < 0:
        # Dot products of (b+d, -a-c) with the normals are det and -det.
        # Scale past both thresholds even for nearly parallel boundaries.
        i, j = (b + d, -a - c) if det else (a, b)
        scale = max(abs(m), abs(n)) + 1
        check(i * scale, j * scale)
        check(-i * scale, -j * scale)
        if len(samples) != 2:
            return None
    if not samples:
        return None
    relation = "wider" if "new_only" in samples else "narrower"
    return {
        "family": "linear",
        "relation": "mixed" if len(samples) == 2 else relation,
        "assumption": "independent_integers",
        "example": {"type": "int_pair", **samples},
    }


def symbolic(a: ast.stmt, b: ast.stmt) -> Fact | None:
    for x, y, direction in ((a, b, "wider"), (b, a, "narrower")):
        out = relax(x, y)
        if out:
            return {"relation": direction, "family": out[0], "assumption": out[1]}
    return _linear(a, b)
