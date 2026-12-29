"""Bounded local def-use chains and pytest fixture provenance, without imports."""

from __future__ import annotations

import ast
from collections import Counter
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from .alignment import subject
from .facts import dotted
from .gitio import test_path
from .links import imports
from .targeted import Function, body_nodes, class_factory

if TYPE_CHECKING:
    from .planner import Location, Planner, Unit

MAX_ORIGINS = 160
MAX_CHAIN = 8


@dataclass(frozen=True)
class Link:
    target: Location
    via: tuple[str, ...] = ()
    receiver: Location | None = None


def peel(expr: ast.expr) -> ast.expr:
    while isinstance(expr, ast.Await):
        expr = expr.value
    return expr


def aliases_of(path: str, fn: Function, unit: Unit) -> dict[str, str]:
    names = {
        **unit.names,
        **imports(ast.Module(body=fn.body, type_ignores=[]), path, strict=False),
    }
    for a in (*fn.args.args, *fn.args.posonlyargs, *fn.args.kwonlyargs):
        names.pop(a.arg, None)
    for node in body_nodes(fn):
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            names.pop(node.id, None)
    return names


def assignments(fn: Function) -> dict[str, ast.expr]:
    """Only follow unambiguous writes. Branches and reassignment stop propagation."""
    result = {}
    writes = Counter(
        dotted(n)
        for n in body_nodes(fn)
        if isinstance(n, (ast.Name, ast.Attribute)) and isinstance(n.ctx, (ast.Store, ast.Del))
    )
    for node in fn.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            left, right = node.targets[0], node.value
        elif isinstance(node, ast.AnnAssign) and node.value:
            left, right = node.target, node.value
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for context in node.items:
                if context.optional_vars:
                    key = dotted(context.optional_vars)
                    if key and writes[key] == 1:
                        result[key] = peel(context.context_expr)
            continue
        else:
            continue
        if isinstance(left, (ast.Name, ast.Attribute)):
            key = dotted(left)
            if key and writes[key] == 1:
                result[key] = peel(right)
    return result


def upstream(expr: ast.expr, bindings: dict[str, ast.expr]) -> ast.expr:
    for _ in range(MAX_CHAIN):
        target = bindings.get(dotted(expr))
        if not target or (target.lineno, target.col_offset) >= (expr.lineno, expr.col_offset):
            break
        expr = peel(target)
    return expr


@dataclass
class Slice:
    calls: set[ast.Call]
    observed: set[ast.expr]
    sources: set[str]
    check: ast.stmt | None


def removed_checks(fn: Function) -> Slice:
    """Deleting a test points at its definition. Slice from its actual checks."""
    result = Slice(set(), set(), set(), None)
    checks = [
        n
        for n in body_nodes(fn)
        if isinstance(n, (ast.Assert, ast.With, ast.AsyncWith))
        or (
            isinstance(n, ast.Expr)
            and isinstance(n.value, ast.Call)
            and dotted(n.value.func).rsplit(".", 1)[-1].startswith("assert")
        )
    ]
    writes = assignments(fn) if checks else {}
    for node in checks[:24]:
        part = dependencies(fn, node.lineno, writes)
        result.calls.update(part.calls)
        result.sources.update(part.sources)
        result.observed.update(part.observed)
        if len(checks) == 1:
            result.check = part.check
    return result


def dependencies(
    fn: Function, line: int | None, writes: dict[str, ast.expr] | None = None
) -> Slice:
    """A small backwards slice, preserving the producer separately from its inputs."""
    out = Slice(set(), set(), set(), None)
    if not line:
        return out
    binds = assignments(fn) if writes is None else writes.copy()
    # Resolve rebindings in the straight-line block immediately before the
    # check. Stop at joins and nested writes rather than crossing them.
    recent: dict[str, ast.expr] = {}
    for stmt in fn.body:
        if stmt.lineno >= line:
            break
        if not isinstance(
            stmt, (ast.Assign, ast.AnnAssign, ast.Expr, ast.Assert, ast.Pass)
        ) or any(isinstance(n, ast.NamedExpr) for n in ast.walk(stmt)):
            recent.clear()
        elif (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
        ):
            recent[stmt.targets[0].id] = peel(stmt.value)
        elif (
            isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.value
        ):
            recent[stmt.target.id] = peel(stmt.value)
        elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            recent.clear()
    binds.update(recent)
    active: list[ast.AST] = []
    for n in body_nodes(fn):
        if isinstance(n, (ast.Expr, ast.Assert)) and n.lineno <= line <= (
            n.end_lineno or n.lineno
        ):
            if not isinstance(out.check, ast.With):
                out.check = n
            active.append(n)
            if expr := subject(n):
                value = upstream(peel(expr), binds)
                out.observed.add(value)
                if (
                    isinstance(value, ast.Call)
                    and dotted(value.func) in {"len", "list", "tuple", "sorted", "str", "set"}
                    and value.args
                ):
                    out.observed.add(upstream(peel(value.args[0]), binds))
        elif isinstance(n, (ast.With, ast.AsyncWith)) and n.lineno == line:
            out.check = n
            active.extend(n.body)
            for action in n.body:
                if isinstance(action, ast.Expr) and isinstance(action.value, ast.Attribute):
                    out.observed.add(action.value)
    visited: set[ast.AST] = set()
    while active and len(visited) < 512:
        node = active.pop()
        if node in visited:
            continue
        visited.add(node)
        if isinstance(node, ast.Call):
            out.calls.add(node)
        if isinstance(node, ast.Name):
            out.sources.add(node.id)
        if (
            isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load)
        ) and (
            (rhs := binds.get(dotted(node)))
            and (rhs.lineno, rhs.col_offset) < (node.lineno, node.col_offset)
        ):
            active.append(rhs)
        active.extend(ast.iter_child_nodes(node))
    return out


def marked(f: Function, u: Unit) -> str | None:
    for dec in f.decorator_list:
        ref = dotted(dec.func if isinstance(dec, ast.Call) else dec)
        first, dot, last = ref.partition(".")
        actual = u.names.get(first, first) + dot + last
        if actual not in ("pytest.fixture", "pytest_asyncio.fixture", "pytest.yield_fixture"):
            continue
        if isinstance(dec, ast.Call):
            for kw in dec.keywords:
                if kw.arg == "name":
                    return (
                        kw.value.value
                        if isinstance(kw.value, ast.Constant)
                        and isinstance(kw.value.value, str)
                        else None
                    )
        return f.name
    return None


def result_values(f: Function) -> list[ast.expr]:
    return [
        peel(node.value)
        for node in body_nodes(f)
        if isinstance(node, (ast.Return, ast.Yield)) and node.value is not None
    ]


class Origins:
    def __init__(self, index: Planner, path: str, prior: bool, owner: str = ""):
        self.db = index
        self.receiver: Location | None = None
        self.path = path
        self.prior = prior
        self.owner = owner
        self.budget = MAX_ORIGINS
        self.fixture_edges: dict[str, tuple[Link, ast.Call]] = {}
        # These two maps depend only on a specific parsed function, never
        # on the current receiver or path through the call graph.
        self._aliases = index.alias_cache
        self._binds = index.write_cache
        self._fixtures: dict[str, tuple[str, Function] | None] = {}
        self._objects: dict[tuple[Function, str], Link | None] = {}

    def module(self, path: str) -> Unit | None:
        return self.db.module(path, self.prior)

    def resolve(self, path: str, f: Function, expr: ast.expr) -> Location | None:
        u = self.module(path)
        if not u:
            return None
        if f not in self._aliases:
            self._aliases[f] = aliases_of(path, f, u)
        return self.db.resolve(path, u, dotted(expr), self._aliases[f], self.prior)

    def fixture(self, name: str) -> tuple[str, Function] | None:
        if name in self._fixtures:
            return self._fixtures[name]
        self._fixtures[name] = None
        ancestors = PurePosixPath(self.path).parents
        for path in dict.fromkeys(
            [self.path, *[(p / "conftest.py").as_posix() for p in ancestors]]
        ):
            unit = self.module(path)
            if not unit:
                continue
            if path == self.path and self.owner and self.owner in unit.classes:
                local = [
                    f
                    for f in unit.classes[self.owner].body
                    if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and marked(f, unit) == name
                ]
                if local:
                    if len(local) == 1:
                        self._fixtures[name] = (path, local[0])
                    break
            found = [
                f
                for f in unit.tree.body
                if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
                and marked(f, unit) == name
            ]
            if found:
                if len(found) == 1:
                    self._fixtures[name] = (path, found[0])
                break
        return self._fixtures[name]

    def lineage(self, path: str, cls: str) -> list[Location]:
        seen: list[Location] = []
        for _ in range(5):
            if (path, cls) in seen:
                break
            seen.append((path, cls))
            unit = self.module(path)
            node = unit.classes.get(cls) if unit else None
            if not unit or not node or len(node.bases) != 1:
                break
            parent = self.db.resolve(path, unit, dotted(node.bases[0]), unit.names, self.prior)
            if parent is None:
                break
            path, cls = parent
        return seen

    def member(self, obj: Link, name: str, depth: int = 0) -> Link | None:
        if depth > 4:
            return None
        path, cls = obj.target
        u = self.module(path)
        if not u:
            return None
        symbol = cls + "." + name
        if symbol in u.definitions:
            return Link((path, symbol), obj.via, obj.receiver or obj.target)
        c = u.classes.get(cls)
        if not c or len(c.bases) != 1:
            return None
        parent = self.db.resolve(path, u, dotted(c.bases[0]), u.names, self.prior)
        if not parent:
            return None
        return self.member(
            Link(parent, obj.via + ("inherited",), obj.receiver or obj.target), name, depth + 1
        )

    def annotation(self, path: str, fn: Function, ann: ast.expr | None) -> Location | None:
        if (
            isinstance(ann, ast.Constant)
            and isinstance(ann.value, str)
            and len(ann.value) < 120
        ):
            try:
                ann = ast.parse(ann.value, mode="eval").body
            except (SyntaxError, ValueError, RecursionError):
                return None
        if isinstance(ann, ast.Subscript) and dotted(ann.value).split(".")[-1] in {
            "Optional",
            "Generator",
            "AsyncGenerator",
            "Iterator",
            "AsyncIterator",
            "Annotated",
        }:
            ann = (
                ann.slice.elts[0]
                if isinstance(ann.slice, ast.Tuple) and ann.slice.elts
                else ann.slice
            )
        if ann and isinstance(ann, (ast.Name, ast.Attribute)):
            return self.resolve(path, fn, ann)
        return None

    def returns(self, path: str, symbol: str, fn: Function, depth: int) -> Link | None:
        if depth > MAX_CHAIN or self.budget <= 0:
            return None
        if "." in symbol and class_factory(fn):
            return Link((path, symbol.rpartition(".")[0]), ("factory",))
        if (ref := self.annotation(path, fn, fn.returns)) and (
            (unit := self.module(ref[0])) and ref[1] in unit.classes
        ):
            return Link(ref, ("factory", "annotation"))
        values = result_values(fn)
        if not 1 <= len(values) <= 5:
            return None
        targets = [
            self.object(path, fn, v, symbol.rpartition(".")[0], depth + 1) for v in values
        ]
        if all(targets) and len({r.target for r in targets if r}) == 1 and (hit := targets[0]):
            return Link(hit.target, hit.via + ("factory",))
        return None

    def object(
        self, path: str, fn: Function, expr: ast.expr, owner: str, depth: int = 0
    ) -> Link | None:
        if depth > MAX_CHAIN or self.budget <= 0:
            return None
        self.budget -= 1
        expr = peel(expr)
        name = dotted(expr)
        if name in {"self", "cls"} and owner:
            if path == self.path and owner == self.owner and self.receiver:
                return Link(
                    self.receiver,
                    ("receiver_dispatch",) if self.receiver != (path, owner) else (),
                )
            return Link((path, owner))
        if fn not in self._binds:
            self._binds[fn] = assignments(fn)
        if (
            name
            and (val := self._binds[fn].get(name))
            and (val.lineno, val.col_offset) < (expr.lineno, expr.col_offset)
        ):
            return self.object(path, fn, val, owner, depth + 1)
        if isinstance(expr, ast.Call):
            got = self.call(path, fn, expr, owner, depth + 1)
            if not got:
                return None
            p, which = got.target
            mod = self.module(p)
            if not mod:
                return None
            if which in mod.classes:
                return got
            if (f := mod.definitions.get(which)) and (
                res := self.returns(p, which, f, depth + 1)
            ):
                return Link(res.target, got.via + res.via)
        if isinstance(expr, ast.Attribute):
            base = self.object(path, fn, expr.value, owner, depth + 1)
            if not base:
                return None
            p, klass = base.target
            unit = self.module(p)
            if not unit:
                return None
            if (prop := unit.definitions.get(klass + "." + expr.attr)) and (
                any(dotted(d) == "property" for d in prop.decorator_list)
            ):
                return self.returns(p, klass + "." + expr.attr, prop, depth + 1)
            cls = unit.classes.get(klass)
            if cls:
                # A test class may supply a shared instance as a class variable.
                fields = [
                    s.value
                    for s in cls.body
                    if isinstance(s, ast.Assign)
                    and len(s.targets) == 1
                    and dotted(s.targets[0]) == expr.attr
                ]
                if len(fields) == 1 and isinstance(fields[0], ast.Call):
                    loc = self.db.resolve(
                        p, unit, dotted(fields[0].func), unit.names, self.prior
                    )
                    if loc and (mod := self.module(loc[0])) and loc[1] in mod.classes:
                        return Link(loc, base.via + ("class_attribute",))
            for source in ("setUp", "setup_method", "setup_class", "__init__"):
                # Keep the concrete receiver for virtual calls made by base methods.
                for parent_path, symbol in self.lineage(p, klass):
                    parent = self.module(parent_path)
                    init = parent.definitions.get(symbol + "." + source) if parent else None
                    if init is None:
                        continue
                    binds = assignments(init)
                    rhs = binds.get("self." + expr.attr) or binds.get("cls." + expr.attr)
                    if rhs:
                        resolved = self.object(parent_path, init, rhs, symbol, depth + 1)
                        if resolved:
                            return Link(
                                resolved.target,
                                base.via + resolved.via + ("instance_attribute",),
                            )
                        return None
        if isinstance(expr, ast.Name):
            key = (fn, name)
            if key in self._objects:
                return self._objects[key]
            arg = next(
                (
                    a
                    for a in (*fn.args.args, *fn.args.kwonlyargs, *fn.args.posonlyargs)
                    if a.arg == name
                ),
                None,
            )
            if not arg:
                return None
            self._objects[key] = None
            if test_path(path, self.db.extra) and (site := self.fixture(name)):
                p, f = site
                if res := self.returns(p, f.name, f, depth + 1):
                    self._objects[key] = Link(res.target, ("fixture",) + res.via)
                for v in result_values(f):
                    producer = upstream(v, assignments(f))
                    if isinstance(producer, ast.Call) and (
                        link := self.call(p, f, producer, "", depth + 1)
                    ):
                        self.fixture_edges[name] = (
                            Link(link.target, ("fixture",) + link.via),
                            producer,
                        )
                if self._objects[key]:
                    return self._objects[key]
            if typ := self.annotation(path, fn, arg.annotation):
                self._objects[key] = Link(typ, ("annotation",))
            return self._objects[key]
        return None

    def call(
        self, path: str, fn: Function, c: ast.Call, owner: str, depth: int = 0
    ) -> Link | None:
        if depth > MAX_CHAIN or self.budget <= 0:
            return None
        if (isinstance(c.func, ast.Attribute)) and (
            obj := self.object(path, fn, c.func.value, owner, depth + 1)
        ):
            return self.member(obj, c.func.attr)
        if isinstance(c.func, ast.Name) and (
            c.func.id
            in {a.arg for a in (*fn.args.args, *fn.args.kwonlyargs, *fn.args.posonlyargs)}
        ):
            if item := self.object(path, fn, c.func, owner, depth + 1):
                return self.member(item, "__call__")
            return None
        if isinstance(c.func, ast.Name):
            if fn not in self._binds:
                self._binds[fn] = assignments(fn)
            source = upstream(c.func, self._binds[fn])
            if (
                source is not c.func
                and isinstance(source, (ast.Name, ast.Attribute))
                and (alias := self.resolve(path, fn, source))
            ):
                return Link(alias, ("callable_alias",))
        if loc := self.resolve(path, fn, c.func):
            return Link(loc)
        return None
