"""Match checks by enclosing branch, observation and evidence of local bindings."""

from __future__ import annotations

import ast
import copy
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass

from .facts import dotted, number, sig
from .meaning import key_access

Function = ast.FunctionDef | ast.AsyncFunctionDef
PathKey = tuple[str, ...]


@dataclass
class Check:
    node: ast.stmt
    anchor: str
    context: str
    shape: str


def subject(node: ast.stmt) -> ast.expr | None:
    if isinstance(node, ast.With):
        return None
    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and node.value.args:
        return node.value.args[0]
    if not isinstance(node, ast.Assert):
        return None
    e = node.test
    if isinstance(e, ast.Compare) and len(e.ops) == 1:
        left, right = e.left, e.comparators[0]
        if isinstance(e.ops[0], (ast.In, ast.NotIn)) and (
            isinstance(left, ast.Constant)
            or (
                isinstance(left, ast.Name) and isinstance(right, (ast.Attribute, ast.Subscript))
            )
        ):
            return right
        if isinstance(left, ast.Constant) and not isinstance(right, ast.Constant):
            return right
        return left
    if isinstance(e, ast.Call):
        if isinstance(e.func, ast.Attribute) and e.func.attr in {"startswith", "endswith"}:
            return e.func.value
        if dotted(e.func) == "isinstance" and e.args:
            return e.args[0]
    return e.operand if isinstance(e, ast.UnaryOp) and isinstance(e.op, ast.Not) else e


def collect(body: list[ast.stmt]) -> dict[PathKey, list[Check]]:
    groups: dict[PathKey, list[Check]] = defaultdict(list)

    def block(nodes: list[ast.stmt], path: PathKey) -> None:
        bindings: dict[str, str] = {}
        for s in nodes:
            if isinstance(s, ast.Assign):
                for t in s.targets:
                    if isinstance(t, ast.Name):
                        bindings[t.id] = sig(s.value)
            if isinstance(s, (ast.Assert, ast.With)) or (
                isinstance(s, ast.Expr)
                and isinstance(s.value, ast.Call)
                and dotted(s.value.func).startswith("self.assert")
            ):
                expr = subject(s)
                if isinstance(s, ast.With):
                    # Repeated raises blocks often have identical exception headers.
                    # The expression under test distinguishes them.
                    anchor = "with:" + sig(ast.Module(body=s.body, type_ignores=[]))
                    groups[path].append(Check(s, anchor, "", sig(s)))
                elif expr is not None:
                    refs = sorted({t.id for t in ast.walk(expr) if isinstance(t, ast.Name)})
                    ctx = "|".join(bindings.get(k, "") for k in refs)
                    access = key_access(s.test) if isinstance(s, ast.Assert) else None
                    if access:
                        anchor = "slot:" + sig(access[0]) + ":" + sig(access[1])
                        refs = sorted(
                            {t.id for t in ast.walk(access[0]) if isinstance(t, ast.Name)}
                        )
                        ctx = "|".join(bindings.get(k, "") for k in refs)
                    else:
                        anchor = sig(expr)
                    groups[path].append(Check(s, anchor, ctx, sig(s)))
            if isinstance(s, ast.If | ast.While):
                key = type(s).__name__ + sig(s.test)
                block(s.body, (*path, key, "true"))
                block(s.orelse, (*path, key, "false"))
            elif isinstance(s, ast.For | ast.AsyncFor):
                key = type(s).__name__ + sig(s.target) + sig(s.iter)
                block(s.body, (*path, key, "body"))
                block(s.orelse, (*path, key, "else"))
            elif isinstance(s, ast.With | ast.AsyncWith):
                block(s.body, (*path, "with", *(sig(t) for t in s.items)))
            elif isinstance(s, ast.Try | ast.TryStar):
                key = "try" + "|".join(sig(h.type) for h in s.handlers)
                block(s.body, (*path, key, "body"))
                for h in s.handlers:
                    block(h.body, (*path, key, "except", sig(h.type)))
                block(s.orelse, (*path, key, "else"))
                block(s.finalbody, (*path, key, "finally"))
            elif isinstance(s, ast.Match):
                for c in s.cases:
                    block(
                        c.body, (*path, "match", sig(s.subject), sig(c.pattern), sig(c.guard))
                    )

    block(body, ())
    return groups


def remainder(a: list[Check], b: list[Check]) -> list[Check]:
    other = Counter((c.shape, c.context) for c in b)
    rest = []
    for c in a:
        key = (c.shape, c.context)
        if other[key]:
            other[key] -= 1
        else:
            rest.append(c)
    return rest


def _phrase(a: ast.stmt, b: ast.stmt) -> bool:
    """One changed literal in an otherwise ordered series of substring checks."""
    if not isinstance(a, ast.Assert) or not isinstance(b, ast.Assert):
        return False
    x, y = a.test, b.test
    if not isinstance(x, ast.Compare) or not isinstance(y, ast.Compare):
        return False
    if not (
        len(x.ops) == len(y.ops) == 1
        and isinstance(x.ops[0], ast.In)
        and isinstance(y.ops[0], ast.In)
        and sig(x.comparators[0]) == sig(y.comparators[0])
    ):
        return False
    if not isinstance(x.left, ast.Constant) or not isinstance(y.left, ast.Constant):
        return False
    u, v = x.left.value, y.left.value
    return isinstance(u, str) and isinstance(v, str) and bool(u and v) and (u in v or v in u)


def pairs(old: Function, new: Function) -> Iterator[tuple[ast.stmt, ast.stmt, bool]]:
    a, b = collect(old.body), collect(new.body)
    for path in sorted(a.keys() & b.keys()):
        left, right = remainder(a[path], b[path]), remainder(b[path], a[path])
        if not left or not right:
            continue
        if len(left) == len(right) == 1:
            x, y = left[0], right[0]
            if isinstance(x.node, ast.With) and x.anchor != y.anchor:
                continue
            if x.anchor != y.anchor or x.context == y.context:
                yield x.node, y.node, True
            continue
        by_old: dict[tuple[str, str], list[ast.stmt]] = defaultdict(list)
        by_new: dict[tuple[str, str], list[ast.stmt]] = defaultdict(list)
        for side, items in ((by_old, left), (by_new, right)):
            for c in items:
                side[c.anchor, c.context].append(c.node)
        consistent = [(c.anchor, c.context) for c in a[path]] == [
            (c.anchor, c.context) for c in b[path]
        ]
        for key, ls in by_old.items():
            rs = by_new.get(key, [])
            # Repeated observations are safe to align only if each copy changes
            # in the same way and their anchors keep their full original order.
            if (
                consistent
                and len(ls) == len(rs) > 1
                and len({sig(n) for n in ls}) == 1
                and len({sig(n) for n in rs}) == 1
            ):
                for before, after in zip(ls, rs, strict=True):
                    yield before, after, True
                continue
            if consistent and 1 < len(ls) == len(rs) <= 64:
                # Only use position when every edit is a nested phrase at the
                # original slot, with unchanged conditions between these slots.
                joined = [
                    (x.node, y.node)
                    for x, y in zip(a[path], b[path], strict=True)
                    if (x.anchor, x.context) == key and x.shape != y.shape
                ]
                if (
                    len(joined) == len(ls)
                    and all(_phrase(x, y) for x, y in joined)
                    and [sig(x) for x, _ in joined] == [sig(n) for n in ls]
                    and [sig(y) for _, y in joined] == [sig(n) for n in rs]
                ):
                    for p, q in joined:
                        yield p, q, True
                    continue
            if len(ls) == len(rs) == 1:
                yield ls[0], rs[0], len(left) == len(right)


def constants(tree: ast.Module) -> dict[str, float | int]:
    """Single direct module assignments only. Reject shadowing, imports and rebinding."""
    values = {}
    for s in tree.body:
        if (
            isinstance(s, ast.Assign)
            and len(s.targets) == 1
            and isinstance(s.targets[0], ast.Name)
        ):
            name = s.targets[0].id
            n = number(s.value)
            if name.isupper() and n is not None:
                values[name] = n
    if not values:
        return {}
    used: Counter[str] = Counter()
    for t in ast.walk(tree):
        if isinstance(t, ast.Name) and isinstance(t.ctx, (ast.Store, ast.Del)):
            used[t.id] += 1
        elif isinstance(t, ast.arg):
            used[t.arg] += 1
        elif isinstance(t, ast.alias):
            if t.name == "*":
                return {}
            used[t.asname or t.name.split(".")[0]] += 1
        elif (
            isinstance(t, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            or isinstance(t, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar))
            and t.name
        ):
            used[str(t.name)] += 1
    return {k: v for k, v in values.items() if used[k] == 1}


class Fold(ast.NodeTransformer):
    def __init__(self, values: dict[str, float | int]):
        self.values = values

    def visit_Name(self, n: ast.Name) -> ast.expr:
        if n.id in self.values and isinstance(n.ctx, ast.Load):
            return ast.Constant(value=self.values[n.id])
        return n

    def visit_BinOp(self, n: ast.BinOp) -> ast.expr:
        self.generic_visit(n)
        left, right = number(n.left), number(n.right)
        if left is not None and right is not None and isinstance(n.op, (ast.Add, ast.Sub)):
            v = left + right if isinstance(n.op, ast.Add) else left - right
            if abs(v) <= 10**9:
                return ast.Constant(value=v)
        return n


def fold(stmt: ast.stmt, values: dict[str, int | float]) -> ast.stmt:
    if isinstance(stmt, ast.With) or sum(1 for _ in ast.walk(stmt)) > 180:
        return stmt
    # Substitute only the compared bound. Never replace the observed expression.
    if (
        isinstance(stmt, ast.Assert)
        and isinstance(stmt.test, ast.Compare)
        and len(stmt.test.ops) == 1
        and (values or isinstance(stmt.test.comparators[0], ast.BinOp))
    ):
        clone = copy.deepcopy(stmt)
        assert isinstance(clone.test, ast.Compare)
        clone.test.comparators[0] = Fold(values).visit(clone.test.comparators[0])
        return clone
    if (
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Call)
        and len(stmt.value.args) == 2
        and (values or isinstance(stmt.value.args[1], ast.BinOp))
    ):
        exp = copy.deepcopy(stmt)
        assert isinstance(exp.value, ast.Call)
        exp.value.args[1] = Fold(values).visit(exp.value.args[1])
        return exp
    return stmt


def collections_in(fn: Function) -> set[str]:
    """Recognize obvious built-in containers, including simple local helpers."""
    found = set()
    kinds = (ast.List, ast.Set, ast.Dict, ast.Tuple, ast.ListComp, ast.DictComp, ast.SetComp)
    for s in fn.body:
        if isinstance(s, ast.FunctionDef) and not s.decorator_list and len(s.body) == 1:
            ret = s.body[0]
            if isinstance(ret, ast.Return) and isinstance(ret.value, kinds):
                found.add(s.name + "()")
        if isinstance(s, ast.Assign) and isinstance(s.value, kinds):
            found.update(k.id for k in s.targets if isinstance(k, ast.Name))
    return found


def member_of_container(stmt: ast.stmt, known: set[str]) -> bool:
    if not isinstance(stmt, ast.Assert) or not isinstance(stmt.test, ast.Compare):
        return False
    c = stmt.test
    if len(c.ops) != 1 or not isinstance(c.ops[0], (ast.In, ast.NotIn)):
        return False
    rhs = c.comparators[0]
    return (isinstance(rhs, ast.Name) and rhs.id in known) or (
        isinstance(rhs, ast.Call)
        and (
            dotted(rhs.func) + "()" in known
            or dotted(rhs.func) in {"list", "set", "dict", "tuple", "sorted", "frozenset"}
        )
    )
