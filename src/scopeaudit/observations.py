"""Refine repeated checks only when one copy disappears in a paired file review."""

from __future__ import annotations

import ast
from collections import Counter, defaultdict
from itertools import count

from .facts import Fact
from .localinfo import CONTAINER_WRITES, Function
from .witness import functions

_Def = ast.FunctionDef | ast.ClassDef


def _symbols(body: list[ast.stmt]) -> dict[str, _Def]:
    """Do not dispatch through duplicate, shadowed or decorated definitions."""
    names = Counter(n.name for n in body if isinstance(n, (Function, ast.ClassDef)))
    for node in body:
        if not isinstance(node, (Function, ast.ClassDef)):
            names.update(
                n.id
                for n in ast.walk(node)
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
            )
            names.update(
                n.asname or n.name.split(".")[0]
                for n in ast.walk(node)
                if isinstance(n, ast.alias)
            )
    return {
        n.name: n
        for n in body
        if isinstance(n, _Def) and not n.decorator_list and names[n.name] == 1
    }


class _Context:
    """One timeline and work limit shared by the frames of one test."""

    def __init__(self, symbols: dict[str, _Def]) -> None:
        self.symbols = symbols
        self.methods: dict[ast.ClassDef, dict[str, _Def]] = {}
        self.ticks = count(1)
        self.remaining = 128

    def method(self, cls: ast.ClassDef, name: str) -> _Def | None:
        if cls not in self.methods:
            self.methods[cls] = _symbols(cls.body)
        return self.methods[cls].get(name)


class _Object:
    """A local object shared by aliases. Empty field means an unrestricted effect."""

    def __init__(self, cls: ast.ClassDef | None = None) -> None:
        self.cls = cls
        self.writes: dict[str, int] = {}
        self.actions = 0
        self.links: dict[str, _Object] = {}

    def plain(self, field: str) -> bool:
        if not self.cls:
            return True
        special = {field, "__getattr__", "__getattribute__", "__setattr__", "__delattr__"}
        return not self.cls.bases and not any(
            getattr(s, "name", None) in special
            or isinstance(s, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == field for t in s.targets)
            for s in self.cls.body
        )

    def stamp(self, field: str) -> tuple[int, int]:
        # A method, whole-object read or possible descriptor observes all fields.
        if field and not self.plain(field):
            field = ""
        # Use the latest event, not a sum. Replacing a child can drop its old writes.
        writes = max(self.writes.values(), default=0)
        actions = self.actions
        pending = list(self.links.values())
        if field:
            writes = max(self.writes.get("", 0), self.writes.get(field, 0))
            pending = [self.links[field]] if field in self.links else []
            # An unavailable property may forward to the same field on a child.
            # Keep a review hint, but do not assume the two values are coupled.
            if not self.cls:
                for name, child in self.links.items():
                    if name != field:
                        actions = max(actions, child.writes.get(field, 0))
        seen = {self}
        while pending and len(seen) <= 32:
            child = pending.pop()
            if child not in seen:
                seen.add(child)
                writes = max(writes, max(child.writes.values(), default=0))
                actions = max(actions, child.actions)
                pending.extend(child.links.values())
        return writes, actions


def _key(node: ast.Attribute | ast.Subscript) -> str:
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node.slice, ast.Constant) and type(node.slice.value) in (str, int):
        return "[" + repr(node.slice.value) + "]"
    return ""


class _Observations(ast.NodeVisitor):
    def __init__(self, ctx: _Context, depth: int = 0) -> None:
        self.ctx, self.depth = ctx, depth
        self.checks: dict[int, list[Fact]] = defaultdict(list)
        self.bindings: Counter[str] = Counter()
        self.values: dict[str, _Object] = defaultdict(_Object)
        self.results: dict[ast.Call, _Object] = {}

    def generic_visit(self, node: ast.AST) -> None:
        if not isinstance(
            node,
            (
                Function,
                ast.ClassDef,
                ast.Lambda,
                ast.ListComp,
                ast.SetComp,
                ast.DictComp,
                ast.GeneratorExp,
            ),
        ):
            super().generic_visit(node)

    def visit_If(self, node: ast.If) -> None:
        if isinstance(node.test, ast.Constant):
            for s in node.body if node.test.value else node.orelse:
                self.visit(s)
        else:
            self.generic_visit(node)

    def value(self, expr: ast.expr) -> _Object:
        if isinstance(expr, ast.Name):
            return self.values[expr.id]
        if isinstance(expr, ast.Call) and expr in self.results:
            return self.results[expr]
        if isinstance(expr, (ast.Attribute, ast.Subscript)):
            if isinstance(expr, ast.Subscript) and isinstance(expr.slice, ast.Slice):
                return _Object()
            owner = self.value(expr.value)
            key = _key(expr)
            return owner.links.setdefault(key, _Object()) if key else owner
        obj = _Object()
        if isinstance(expr, (ast.Tuple, ast.List)):
            for i, item in enumerate(expr.elts[:32]):
                obj.links[f"[{i}]"] = self.value(item)
        elif isinstance(expr, ast.Dict):
            for k, v in zip(expr.keys, expr.values, strict=True):
                if isinstance(k, ast.Constant):
                    obj.links["[" + repr(k.value) + "]"] = self.value(v)
        return obj

    def observe(self, expr: ast.expr, line: int) -> None:
        if line not in self.checks:
            return
        nodes = list(ast.walk(expr))
        methods = {n.func for n in nodes if isinstance(n, ast.Call)}
        fields = {
            n.value: n.attr for n in nodes if isinstance(n, ast.Attribute) and n not in methods
        }
        reads = sorted({(n.id, fields.get(n, "")) for n in nodes if isinstance(n, ast.Name)})
        stamps = [(self.bindings[k], *self.values[k].stamp(f)) for k, f in reads]
        for check in self.checks[line]:
            check["binding_index"] = [(b, w) for b, w, _ in stamps]
            check["receiver_index"] = [a for _, _, a in stamps]

    def visit_Assert(self, node: ast.Assert) -> None:
        self.observe(node.test, node.lineno)

    def visit_Expr(self, node: ast.Expr) -> None:
        call = node.value.value if isinstance(node.value, ast.Await) else node.value
        if not isinstance(call, ast.Call):
            self.visit(node.value)
        elif call.lineno in self.checks:
            self.observe(call, call.lineno)
        else:
            self.visit_Call(call, discarded=True)

    def visit_Call(self, node: ast.Call, discarded: bool = False) -> None:
        self.generic_visit(node)
        func = node.func
        receiver = None
        target: _Def | None = None
        if isinstance(func, ast.Name) and not self.bindings[func.id]:
            target = self.ctx.symbols.get(func.id)
            if isinstance(target, ast.ClassDef):
                instance = _Object(target)
                init = self.ctx.method(target, "__init__")
                if isinstance(init, ast.FunctionDef):
                    self.inline(node, init, instance)
                self.results[node] = instance
                return
            if target is None and func.id in ("setattr", "delattr") and len(node.args) >= 2:
                attr = node.args[1]
                field = (
                    attr.value
                    if isinstance(attr, ast.Constant) and isinstance(attr.value, str)
                    else ""
                )
                obj = self.value(node.args[0])
                obj.writes[field] = next(self.ctx.ticks)
                obj.links.pop(field, None)
                if field and func.id == "setattr" and len(node.args) == 3:
                    obj.links[field] = self.value(node.args[2])
                return
        elif isinstance(func, ast.Attribute):
            receiver = self.value(func.value)
            if receiver.cls:
                target = self.ctx.method(receiver.cls, func.attr)
        if isinstance(target, ast.FunctionDef) and self.inline(node, target, receiver):
            return
        if isinstance(func, ast.Attribute) and receiver:
            if func.attr.partition("_")[0] in CONTAINER_WRITES:
                receiver.writes[""] = next(self.ctx.ticks)
            elif (
                (discarded or self.depth)
                and func.attr != "get"
                and not func.attr.startswith("assert")
            ):
                receiver.actions = next(self.ctx.ticks)
        if self.depth or target:
            if (
                isinstance(func, ast.Name)
                and func.id == "len"
                and not target
                and not self.bindings[func.id]
            ):
                return
            for arg in [*node.args, *(kw.value for kw in node.keywords)]:
                self.value(arg).actions = next(self.ctx.ticks)

    def inline(self, node: ast.Call, fn: ast.FunctionDef, receiver: _Object | None) -> bool:
        """Pass references to a bounded local frame, not assignments to caller names."""
        if self.depth >= 3 or len(fn.body) > 32 or self.ctx.remaining < len(fn.body):
            return False
        if any(isinstance(t, (ast.Yield, ast.YieldFrom)) for t in ast.walk(fn)):
            # Calling a generator does not run its body.
            return True
        self.ctx.remaining -= len(fn.body)
        child = _Observations(self.ctx, self.depth + 1)
        params = fn.args.posonlyargs + fn.args.args
        child.bindings.update(p.arg for p in params + fn.args.kwonlyargs)
        values = [self.value(a) for a in node.args]
        if receiver:
            values.insert(0, receiver)
        for arg, value in zip(params, values, strict=False):
            child.values[arg.arg] = value
        for keyword in node.keywords:
            if keyword.arg:
                child.values[keyword.arg] = self.value(keyword.value)
        for stmt in fn.body:
            child.visit(stmt)
            if isinstance(stmt, ast.Return):
                if stmt.value:
                    self.results[node] = child.value(stmt.value)
                break
        return True

    def visit_Assign(self, node: ast.Assign | ast.AnnAssign) -> None:
        if node.value is None:
            return
        self.visit(node.value)
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        pairs: list[tuple[ast.expr, _Object]] = []
        shared = self.value(node.value)
        for target in targets:
            if (
                isinstance(target, (ast.List, ast.Tuple))
                and isinstance(node.value, (ast.List, ast.Tuple))
                and len(target.elts) == len(node.value.elts)
            ):
                pairs.extend(zip(target.elts, map(self.value, node.value.elts), strict=True))
            else:
                pairs.append((target, shared))
        # Capture the RHS before simultaneous rebinding, including swaps and chains.
        for lhs, value in pairs:
            if isinstance(lhs, ast.Attribute) and isinstance(node.value, ast.Attribute):
                obj = self.value(lhs.value)
                if (
                    obj.cls
                    and obj.plain(lhs.attr)
                    and lhs.attr == node.value.attr
                    and obj is self.value(node.value.value)
                ):
                    continue
            self.visit(lhs)
            if isinstance(lhs, ast.Name):
                self.values[lhs.id] = value
            elif isinstance(lhs, (ast.Subscript, ast.Attribute)) and (key := _key(lhs)):
                self.value(lhs.value).links[key] = value

    visit_AnnAssign = visit_Assign

    def visit_Name(self, node: ast.Name) -> None:
        if not isinstance(node.ctx, ast.Load):
            self.bindings[node.id] += 1
            self.values[node.id] = _Object()

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        if isinstance(node.target, ast.Name):
            self.visit(node.value)
            self.bindings[node.target.id] += 1
            self.values[node.target.id].actions = next(self.ctx.ticks)
            return
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute | ast.Subscript) -> None:
        self.generic_visit(node)
        if not isinstance(node.ctx, ast.Load):
            obj, key = self.value(node.value), _key(node)
            obj.writes[key if isinstance(node, ast.Attribute) else ""] = next(self.ctx.ticks)
            obj.links.pop(key, None)

    visit_Subscript = visit_Attribute


def distinguish(trees: dict[str, ast.Module], result: Fact) -> None:
    """Only refine an ambiguous removal. The clocks are private to this file pair."""
    before, after = result["old"]["tests"], result["new"]["tests"]
    lookups = {}
    for name in before.keys() & after.keys():
        old, new = (
            Counter(c["left"] for c in side[name]["checks"] if c["left"])
            for side in (before, after)
        )
        candidates = {key for key, count in old.items() if count > 1 and 0 < new[key] < count}
        if not candidates:
            continue
        for key, side in (("old", before), ("new", after)):
            if key not in lookups:
                lookups[key] = functions(trees[key]), _symbols(trees[key].body)
            lookup, local = lookups[key]
            if name in lookup:
                fn = lookup[name]
                params = fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs
                frame = _Observations(_Context(local))
                frame.bindings.update(a.arg for a in params)
                for check in side[name]["checks"]:
                    if check["left"] in candidates:
                        frame.checks[check["line"]].append(check)
                for stmt in fn.body:
                    frame.visit(stmt)
