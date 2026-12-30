"""Bounded semantic hypotheses for relaxed assertions. No eval or runtime samples."""

from __future__ import annotations

import ast
import math
import operator
from collections.abc import Callable
from dataclasses import replace

from ._effects import LEGACY_MASK
from .contrastive import Contrast
from .facts import dotted, number

OPS: dict[type[ast.cmpop], Callable[[float, float], bool]] = {
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
}
METHODS = {
    "assertLess": ast.Lt,
    "assertLessEqual": ast.LtE,
    "assertGreater": ast.Gt,
    "assertGreaterEqual": ast.GtE,
    "assertEqual": ast.Eq,
}
Clause = tuple[bool, type[ast.cmpop], float]


def legacy(profile: Contrast) -> Contrast:
    return replace(
        profile, slots=tuple((k, m & LEGACY_MASK) for k, m in profile.slots if m & LEGACY_MASK)
    )


def _terms(stmt: ast.stmt | None) -> tuple[str, bool, list[Clause]] | None:
    expr: ast.expr
    if isinstance(stmt, ast.Assert):
        expr = stmt.test
    elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
        call = stmt.value
        method = METHODS.get(dotted(call.func).split(".")[-1])
        if method is None or len(call.args) < 2:
            return None
        expr = ast.Compare(call.args[0], [method()], [call.args[1]])
    else:
        return None
    terms = (
        expr.values if isinstance(expr, ast.BoolOp) and isinstance(expr.op, ast.And) else [expr]
    )
    clauses: list[Clause] = []
    key = ""
    length = False
    for term in terms:
        if not isinstance(term, ast.Compare) or len(term.ops) > 2:
            return None
        lhs = term.left
        for op, rhs in zip(term.ops, term.comparators, strict=True):
            a, b = number(lhs), number(rhs)
            if type(op) not in OPS or (a is None) == (b is None):
                return None
            subject = lhs if a is None else rhs
            val = b if a is None else a
            if val is None or abs(val) > 1e9 or not math.isfinite(val):
                return None
            fingerprint = ast.dump(subject, include_attributes=False)
            if key and key != fingerprint:
                return None
            key = fingerprint
            length = isinstance(subject, ast.Call) and dotted(subject.func) == "len"
            clauses.append((a is None, type(op), float(val)))
            if len(clauses) > 4:
                return None
            lhs = rhs
    return key, length, clauses


def drift(old: ast.stmt | None, new: ast.stmt | None) -> tuple[str, str] | None:
    """Propose an offset crossing the discarded bound, preserving the new predicate.

    A feasible point is a search hint only. The original value is never compared
    with a test literal in the injected expression.
    """
    left, right = _terms(old), _terms(new)
    if not left or not right or left[0] != right[0]:
        return None
    length = left[1]
    cuts = sorted({value for _, _, value in left[2] + right[2]})
    points = {n + step for n in cuts for step in (-1, 0, 1)}
    points.update((x + y) / 2 for x, y in zip(cuts, cuts[1:], strict=False))
    if length:
        points = {n for n in points if n.is_integer() and n >= 0}

    def accepts(x: float, terms: list[Clause]) -> bool:
        return all(OPS[op](x, n) if forward else OPS[op](n, x) for forward, op, n in terms)

    prior = {x for x in points if accepts(x, left[2])}
    current = {x for x in points if accepts(x, right[2])}
    if not prior or not prior < current:
        return None
    pairs = [(a, b) for a in prior for b in current - prior]
    x, y = min(pairs, key=lambda p: (not all(v.is_integer() for v in p), abs(p[0] - p[1]), p))
    step = y - x
    if length:
        if abs(step) > 64:
            return None
        if step > 0:
            return (
                "extend-length",
                f"_sa + _sa[:1] * {int(step)} if type(_sa) in (str,bytes,tuple,list) else _sa",
            )
        return (
            "truncate-sequence" if step == -1 else "reduce-length",
            f"_sa[:{int(step)}] if type(_sa) in (str,bytes,tuple,list) else _sa",
        )
    delta = int(step) if step.is_integer() else step
    return (
        "bound-offset",
        f"_sa + ({delta!r}) if type(_sa) is int or type(_sa) is float else _sa",
    )
