"""Bounded substitution for aliases and named, one-statement assertion helpers.

Do not import modules, execute a helper, follow attribute dispatch or infer a
value at a branch join. A helper edit can affect a completely unchanged test.
"""

from __future__ import annotations

import ast
import copy
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass

from .facts import sig
from .localinfo import Environment, Function, bindings_in

MAX_NODES = 192
BUILTINS = {
    "len",
    "sorted",
    "list",
    "tuple",
    "set",
    "frozenset",
    "bool",
    "isinstance",
    "str",
    "int",
    "float",
    "bytes",
}


@dataclass
class Helper:
    parameters: tuple[str, ...]
    body: ast.Assert
    returns: bool
    digest: str


def _small(node: ast.AST, limit: int = MAX_NODES) -> bool:
    return all(i < limit for i, _ in enumerate(ast.walk(node)))


def helpers(tree: ast.Module, bound: frozenset[str]) -> dict[str, Helper]:
    defs = [
        fn
        for fn in tree.body
        if isinstance(fn, ast.FunctionDef)
        and not fn.name.startswith("test")
        and not fn.decorator_list
    ]
    if not defs:
        return {}
    writes = bindings_in(tree)
    if writes["*"]:
        return {}
    result = {}
    for fn in defs:
        args = fn.args
        params = tuple(p.arg for p in [*args.posonlyargs, *args.args])
        if (
            writes[fn.name] != 1
            or len(params) > 6
            or not params
            or args.defaults
            or args.kwonlyargs
            or args.vararg
            or args.kwarg
            or len(set(params)) != len(params)
        ):
            continue
        items = fn.body[1:] if ast.get_docstring(fn, clean=False) is not None else fn.body
        if len(items) != 1 or not _small(items[0], 96):
            continue
        item = items[0]
        if isinstance(item, ast.Assert):
            assertion = item
        elif isinstance(item, ast.Return) and item.value:
            assertion = ast.copy_location(ast.Assert(test=item.value, msg=None), item)
        else:
            continue
        if any(
            isinstance(
                n,
                (
                    ast.NamedExpr,
                    ast.Lambda,
                    ast.Yield,
                    ast.YieldFrom,
                    ast.Await,
                    ast.comprehension,
                ),
            )
            or isinstance(n, ast.Name)
            and n.id not in params
            and n.id not in BUILTINS - bound
            or isinstance(n, ast.Call)
            and (
                not isinstance(n.func, ast.Name)
                or n.func.id not in BUILTINS - bound
                or n.func.id in params
            )
            for n in ast.walk(assertion)
        ):
            continue
        result[fn.name] = Helper(params, assertion, isinstance(item, ast.Return), sig(fn))
    return result


class Replace(ast.NodeTransformer):
    def __init__(self, values: dict[str, ast.expr]) -> None:
        self.values = values

    def visit_Name(self, n: ast.Name) -> ast.expr:
        if isinstance(n.ctx, ast.Load) and n.id in self.values:
            return self.values[n.id]
        return n


def _substitute(node: ast.stmt, values: dict[str, ast.expr]) -> ast.stmt | None:
    result = Replace(values).visit(copy.deepcopy(node))
    return result if isinstance(result, ast.stmt) and _small(result) else None


def aliases(stmt: ast.stmt, env: Environment) -> tuple[ast.stmt, list[str]]:
    """Follow at most four single assignments to constants or stable aliases."""
    if (
        not env.table
        or not _small(stmt)
        or any(
            isinstance(n, (ast.Lambda, ast.comprehension, ast.NamedExpr, ast.With, ast.Await))
            for n in ast.walk(stmt)
        )
    ):
        return stmt, []
    current = stmt
    trace: list[str] = []
    for _ in range(4):
        values = {}
        for node in ast.walk(current):
            if not isinstance(node, ast.Name) or node.id in trace or node.id == "self":
                continue
            entry = env.before(node.id, stmt.lineno)
            if not entry or entry.value is None or not _small(entry.value, 24):
                continue
            expr = entry.value
            if any(
                not isinstance(
                    n,
                    (
                        ast.Name,
                        ast.Load,
                        ast.Constant,
                        ast.UnaryOp,
                        ast.UAdd,
                        ast.USub,
                        ast.BinOp,
                        ast.Add,
                        ast.Sub,
                        ast.Tuple,
                        ast.List,
                        ast.Set,
                    ),
                )
                for n in ast.walk(expr)
            ):
                continue
            # No read through a name that may be reassigned or imported.
            if any(
                isinstance(n, ast.Name) and not env.before(n.id, entry.line)
                for n in ast.walk(expr)
            ):
                continue
            values[node.id] = expr
        if not values:
            break
        updated = _substitute(current, values)
        if updated is None:
            break
        trace.extend(values)
        current = updated
    return current, trace


def _calls(
    fn: Function, known: dict[str, Helper]
) -> dict[str, list[tuple[ast.stmt, ast.Call]]]:
    hits: dict[str, list[tuple[ast.stmt, ast.Call]]] = defaultdict(list)
    for stmt in fn.body:
        if not isinstance(stmt, (ast.Assert, ast.Expr)):
            continue
        expr = stmt.test if isinstance(stmt, ast.Assert) else stmt.value
        if not (
            isinstance(expr, ast.Call)
            and isinstance(expr.func, ast.Name)
            and expr.func.id in known
        ):
            continue
        h = known[expr.func.id]
        if not (
            isinstance(stmt, ast.Assert) == h.returns
            and not expr.keywords
            and len(expr.args) == len(h.parameters)
        ):
            continue
        if any(
            not isinstance(arg, (ast.Name, ast.Constant, ast.Attribute))
            or not _small(arg, 10)
            or any(isinstance(n, ast.Call) for n in ast.walk(arg))
            for arg in expr.args
        ):
            continue
        hits[expr.func.id].append((stmt, expr))
    return hits


@dataclass
class Expanded:
    helper: str
    left: ast.stmt
    right: ast.stmt
    before: int
    after: int
    changed_definition: bool


def calls(
    a: Function,
    b: Function,
    old: dict[str, Helper],
    new: dict[str, Helper],
) -> Iterator[Expanded]:
    one, two = _calls(a, old), _calls(b, new)
    for key in sorted(one.keys() & two.keys()):
        if len(one[key]) != 1 or len(two[key]) != 1:
            continue
        (before, x), (after, y) = one[key][0], two[key][0]
        u, v = old[key], new[key]
        same = sig(x) == sig(y)
        if (
            u.parameters != v.parameters
            or u.returns != v.returns
            or not (same or u.digest == v.digest)
        ):
            continue
        if same and u.digest == v.digest:
            continue
        # Only compare a helper edit when the caller still observes the same input.
        if (
            sig(a.args) != sig(b.args)
            or a.body.index(before) != b.body.index(after)
            or any(
                sig(node) != sig(other)
                for node, other in zip(
                    a.body[: a.body.index(before)], b.body[: b.body.index(after)], strict=True
                )
            )
        ):
            continue
        p = _substitute(u.body, dict(zip(u.parameters, x.args, strict=True)))
        q = _substitute(v.body, dict(zip(v.parameters, y.args, strict=True)))
        if p is not None and q is not None and sig(p) != sig(q):
            if not same:
                p = ast.copy_location(p, before)
                q = ast.copy_location(q, after)
            yield Expanded(key, p, q, before.lineno, after.lineno, same)


def unchanged_checks(
    a: Function, b: Function, first: Environment, last: Environment
) -> Iterator[tuple[ast.stmt, ast.stmt]]:
    """A fixed assertion can be relaxed through a changed local bound."""
    changed = {
        k
        for k in first.table.keys() & last.table.keys()
        if sig(first.table[k].value) != sig(last.table[k].value)
    }
    if not changed:
        return
    left: dict[str, list[ast.stmt]] = defaultdict(list)
    right: dict[str, list[ast.stmt]] = defaultdict(list)
    for fn, m in ((a, left), (b, right)):
        for stmt in fn.body:
            if (
                isinstance(stmt, ast.Assert)
                or isinstance(stmt, ast.Expr)
                and isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Attribute)
                and stmt.value.func.attr.startswith("assert")
            ):
                m[sig(stmt)].append(stmt)
    for key in sorted(left.keys() & right.keys()):
        if len(left[key]) == len(right[key]) == 1:
            x, y = left[key][0], right[key][0]
            pa, ta = aliases(x, first)
            pb, tb = aliases(y, last)
            remaining = {n.id for t in (pa, pb) for n in ast.walk(t) if isinstance(n, ast.Name)}
            if (
                changed.intersection(ta, tb)
                and not changed.intersection(remaining)
                and sig(pa) != sig(pb)
            ):
                yield x, y
