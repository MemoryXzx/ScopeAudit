"""Conditional relations over ordinary built-in sequences, keeping element counts distinct."""

from __future__ import annotations

import ast
from dataclasses import dataclass

from .facts import Fact, dotted, sig
from .localinfo import Environment
from .relations import triple

ORDERED = {"list", "tuple"}


@dataclass(frozen=True)
class View:
    mode: str
    left: ast.expr
    right: ast.expr


def _wrapper(x: ast.expr, bound: frozenset[str]) -> tuple[str, ast.expr]:
    if (
        isinstance(x, ast.Call)
        and isinstance(x.func, ast.Name)
        and x.func.id not in bound
        and len(x.args) == 1
        and not x.keywords
        and not isinstance(x.args[0], ast.Starred)
    ):
        if x.func.id in {"set", "frozenset"}:
            return "unique", x.args[0]
        if x.func.id == "sorted":
            return "counts", x.args[0]
    return "", x


def view(s: ast.stmt, bound: frozenset[str]) -> View | None:
    if isinstance(s, ast.Expr) and isinstance(s.value, ast.Call):
        call = s.value
        name = dotted(call.func)
        if (
            name
            in {
                "self.assertCountEqual",
                "self.assertListEqual",
                "self.assertSequenceEqual",
                "self.assertTupleEqual",
                "self.assertSetEqual",
            }
            and len(call.args) == 2
            and not call.keywords
            and name.split(".")[-1] not in bound
        ):
            mode = "counts" if name == "self.assertCountEqual" else "ordered"
            if name == "self.assertSetEqual":
                mode = "unique"
            return View(mode, call.args[0], call.args[1])
    t = triple(s)
    if not t:
        return None
    op, x, y = t
    if op == "In":
        return View("element", y, x)
    if op != "Eq":
        return None
    m, left = _wrapper(x, bound)
    n, right = _wrapper(y, bound)
    if m and m == n:
        return View(m, left, right)
    if m == "unique" and isinstance(right, ast.Set):
        return View(m, left, right)
    if n == "unique" and isinstance(left, ast.Set):
        return View(n, right, left)
    if m == "counts" and isinstance(right, ast.List):
        return View("sorted_literal", left, right)
    if n == "counts" and isinstance(left, ast.List):
        return View("sorted_literal", right, left)
    if m or n:
        return None
    return View("ordered", x, y)


def _literal(x: ast.expr, env: Environment, line: int) -> ast.expr:
    if isinstance(x, ast.Name):
        item = env.before(x.id, line)
        if item and isinstance(item.value, (ast.List, ast.Tuple)):
            return item.value
    return x


def _same(x: ast.expr, y: ast.expr) -> bool:
    if isinstance(x, (ast.List, ast.Tuple)) and isinstance(y, ast.Set):
        if not all(isinstance(z, ast.Constant) for z in [*x.elts, *y.elts]):
            return False
        return {sig(z) for z in x.elts} == {sig(z) for z in y.elts}
    return sig(x) == sig(y)


def _distinct(e: ast.expr) -> bool:
    if not isinstance(e, (ast.List, ast.Tuple)):
        return True
    if len(e.elts) < 2 or any(isinstance(i, ast.Starred) for i in e.elts):
        return False
    if all(isinstance(i, ast.Constant) for i in e.elts):
        return len({i.value for i in e.elts if isinstance(i, ast.Constant)}) > 1
    return len({sig(i) for i in e.elts}) > 1


def _ordered_target(before: ast.expr, after: ast.expr) -> bool:
    """Require a real sorted list with exactly the original multiplicities.

    Only compare homogeneous built-in literals. Never sort user objects or
    interpret arbitrary expressions, keys or reverse arguments.
    """
    if not isinstance(before, (ast.List, ast.Tuple)) or not isinstance(after, ast.List):
        return False
    values = [*before.elts, *after.elts]
    if not values or len(values) > 512 or not all(isinstance(x, ast.Constant) for x in values):
        return False
    kinds = {type(x.value) for x in values if isinstance(x, ast.Constant)}
    if len(kinds) != 1 or not kinds <= {int, float, str, bytes}:
        return False
    return sorted(
        x.value
        for x in before.elts
        if isinstance(x, ast.Constant) and isinstance(x.value, (int, float, str, bytes))
    ) == [x.value for x in after.elts if isinstance(x, ast.Constant)]


def loss(
    x: View, y: View, first: Environment, last: Environment, p: int, q: int
) -> tuple[str, str] | None:
    if sig(x.left) == sig(x.right):
        return None
    for obs, target in ((x.left, x.right), (x.right, x.left)):
        if (
            x.mode == "ordered"
            and y.mode == "element"
            and isinstance(obs, ast.Subscript)
            and isinstance(obs.slice, ast.Constant)
            and type(obs.slice.value) is int
            and isinstance(obs.value, (ast.Name, ast.Attribute))
            and sig(obs.value) == sig(y.left)
            and sig(target) == sig(y.right)
            and first.kind(obs.value, p) in ORDERED | {""}
            and last.kind(y.left, q) in ORDERED | {""}
        ):
            if isinstance(obs.value, ast.Name):
                earlier, later = first.before(obs.value.id, p), last.before(obs.value.id, q)
                if bool(earlier) != bool(later) or (
                    earlier and later and sig(earlier.value) != sig(later.value)
                ):
                    continue
            return "sequence_position", "indexable_sequence_not_mapping"
        if first.kind(obs, p) not in ORDERED | {""}:
            continue
        kind = first.kind(target, p)
        if kind not in ORDERED:
            continue
        expected = _literal(target, first, p)
        if isinstance(expected, (ast.List, ast.Tuple)) and any(
            isinstance(i, ast.Starred) for i in expected.elts
        ):
            continue
        if y.mode == "element" and sig(obs) == sig(y.left):
            if (
                x.mode == "ordered"
                and isinstance(expected, (ast.List, ast.Tuple))
                and any(sig(i) == sig(y.right) for i in expected.elts)
            ):
                return "sequence_member", "exact_sequence_to_one_member"
            continue
        if y.mode == "sorted_literal":
            if (
                x.mode == "ordered"
                and sig(obs) == sig(y.left)
                and _distinct(expected)
                and last.kind(y.left, q) in ORDERED | {""}
                and _ordered_target(expected, y.right)
            ):
                return "sequence_order", "ordered_values_with_possible_permutations"
            continue
        for left, right in ((y.left, y.right), (y.right, y.left)):
            if sig(obs) != sig(left) or not _same(target, right):
                continue
            if last.kind(left, q) not in ORDERED | {""}:
                continue
            if isinstance(target, ast.Name):
                t1, t2 = first.before(target.id, p), last.before(target.id, q)
                if not (t1 and t2 and t1.kind == t2.kind and sig(t1.value) == sig(t2.value)):
                    continue
            if (x.mode, y.mode) == ("ordered", "counts") and _distinct(expected):
                return "sequence_order", "ordered_values_with_possible_permutations"
            if x.mode in {"counts", "ordered"} and y.mode == "unique":
                if isinstance(expected, (ast.Tuple, ast.List)) and not expected.elts:
                    continue
                return "multiplicity", "hashable_values_with_possible_duplicates"
    return None


def compare(a: ast.stmt, b: ast.stmt, first: Environment, last: Environment) -> Fact | None:
    x, y = view(a, first.bound), view(b, last.bound)
    if not x or not y or x.mode == y.mode:
        return None
    for u, v, one, two, p, q, d in (
        (x, y, first, last, a.lineno, b.lineno, "wider"),
        (y, x, last, first, b.lineno, a.lineno, "narrower"),
    ):
        outcome = loss(u, v, one, two, p, q)
        if outcome:
            return {"relation": d, "family": outcome[0], "assumption": outcome[1]}
    return None
