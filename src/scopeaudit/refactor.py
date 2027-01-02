"""Align *observations* before comparing checks, never silence a whole diff.

The two input trees are private to file_review. No rewritten code is executed,
cached or sent to the mutation planner. Keep the head spelling for reviewers.
"""

from __future__ import annotations

import ast
import copy
from collections import Counter, defaultdict

from .check_forms import normalized, unittest_methods
from .localinfo import Function, bindings_in
from .test_moves import aligned_modules
from .witness import functions

# Runtime reflection can observe a name change despite syntactic alignment.
_NESTED = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
_UNSAFE = (
    *_NESTED,
    ast.NamedExpr,
    ast.Nonlocal,
    ast.Global,
    ast.Match,
    ast.Import,
    ast.ImportFrom,
)
_REFLECT = {
    "locals",
    "vars",
    "dir",
    "eval",
    "exec",
    "globals",
    "currentframe",
    "_getframe",
    "f_locals",
    "getargvalues",
    "getouterframes",
    "getinnerframes",
    "inspect",
}
_MAX_NODES = 5000


def _names(fn: Function) -> tuple[list[str], set[str]] | None:
    writes: list[str] = []
    inner: set[str] = set()
    seen = set(bindings_in(fn))
    tree = ast.Module(body=fn.body, type_ignores=[])
    for i, node in enumerate(ast.walk(tree)):
        if i >= _MAX_NODES or isinstance(node, _UNSAFE):
            return None
        if isinstance(node, ast.Attribute) and node.attr in _REFLECT:
            return None
        if isinstance(node, ast.comprehension):
            # Loop variables are not locals of the test. Exclude their names
            # entirely, including any outer local shadowed by the same name.
            inner.update(
                n.id
                for n in ast.walk(node.target)
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
            )
        if isinstance(node, ast.Name):
            if node.id in _REFLECT:
                return None
            seen.add(node.id)
            if isinstance(node.ctx, ast.Store):
                writes.append(node.id)
    return [name for name in writes if name not in inner], seen


def _setup(fn: Function, case: bool) -> str:
    # Ignore direct observations only while verifying the producing expressions.
    # Every observation (including duplicates) goes on to the normal comparator.
    body: list[ast.stmt] = []
    in_group = False
    for stmt in fn.body:
        if isinstance(stmt, ast.Assert) or (
            case and isinstance(stmt, ast.Expr) and normalized(stmt) is not None
        ):
            if not in_group:
                body.append(ast.Assert(test=ast.Constant(True), msg=None))
            in_group = True
        else:
            body.append(stmt)
            in_group = False
    return ast.dump(ast.Module(body=body, type_ignores=[]))


def _renamed(left: Function, right: Function, case: bool) -> list[ast.stmt] | None:
    if type(left) is not type(right) or ast.dump(left.args) != ast.dump(right.args):
        return None
    a, b = _names(left), _names(right)
    if not a or not b or a[0] == b[0] or len(a[0]) != len(b[0]):
        return None
    table = {x: y for x, y in zip(a[0], b[0], strict=True) if x != y}
    # Repeated local writes or item mutation are safe only if a bijection
    # explains the *entire* body, down to every use and deletion. Do not
    # extrapolate a rename over a simultaneous edit to those observations.
    if len(table) != len(set(table.values())) or any(
        table.get(x, x) != y for x, y in zip(a[0], b[0], strict=True)
    ):
        return None
    ca, cb = bindings_in(left), bindings_in(right)
    if any(
        x in b[1] or y in a[1] or x.startswith("__") or y.startswith("__")
        for x, y in table.items()
    ):
        return None
    # Compare ASTs, including the producer, argument order and all store sites.
    # This also rejects reordering or mismatched input changes. Never rename an
    # attribute, keyword, parameter, decorator or an enclosing binding.
    view = copy.copy(left)
    view.body = copy.deepcopy(left.body)
    for n in ast.walk(ast.Module(body=view.body, type_ignores=[])):
        if isinstance(n, ast.Name) and n.id in table:
            n.id = table[n.id]
    if any(ca[x] != 1 or cb[y] != 1 for x, y in table.items()):
        if ast.dump(ast.Module(body=view.body, type_ignores=[])) != ast.dump(
            ast.Module(body=right.body, type_ignores=[])
        ):
            return None
        return view.body
    if _setup(view, case) != _setup(right, case):
        return None
    return view.body


class _Checks:
    def __init__(self, case: bool) -> None:
        self.case = case
        self.forms: dict[str, list[tuple[ast.stmt, ast.Assert]]] = defaultdict(list)

    def visit(self, node: ast.AST) -> None:
        if isinstance(node, ast.Assert) or (self.case and isinstance(node, ast.Expr)):
            check = normalized(node)
            if check is not None:
                self.forms[ast.dump(check.test)].append((node, check))


def _fold_local(edited: Function, peer: Function) -> None:
    """Undo an adjacent, single-use extraction only at the first evaluated operand."""
    if not any(isinstance(s, ast.Assign) for s in edited.body):
        return
    nodes = list(ast.walk(edited))
    # Reading a module (e.g. inspect.cleandoc) alone does not inspect locals.
    observers = _REFLECT - {"inspect"} | {"stack", "getmembers"}
    if len(nodes) > _MAX_NODES or any(
        isinstance(n, ast.Name)
        and n.id in observers
        or isinstance(n, ast.Attribute)
        and n.attr in observers
        or isinstance(n, (ast.Global, ast.Nonlocal, ast.NamedExpr))
        for n in nodes
    ):
        return
    loads = Counter(
        n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
    )
    writes = bindings_in(edited)
    occupied = {n.id for n in ast.walk(peer) if isinstance(n, ast.Name)}
    subjects = {
        ast.dump(s.test.left if isinstance(s.test, ast.Compare) else s.test)
        for s in peer.body
        if isinstance(s, ast.Assert)
    }
    body: list[ast.stmt] = []
    for stmt in edited.body:
        prev = body[-1] if body else None
        if (
            isinstance(stmt, ast.Assert)
            and isinstance(prev, ast.Assign)
            and len(prev.targets) == 1
        ):
            dest = prev.targets[0]
            first = stmt.test.left if isinstance(stmt.test, ast.Compare) else stmt.test
            if (
                isinstance(dest, ast.Name)
                and isinstance(first, ast.Name)
                and dest.id == first.id
                and dest.id not in occupied
                and writes[dest.id] == loads[dest.id] == 1
                and not dest.id.startswith("__")
                and not any(
                    isinstance(t, (ast.Yield, ast.YieldFrom, ast.Await, ast.Lambda))
                    for t in ast.walk(prev.value)
                )
                and ast.dump(prev.value) in subjects
            ):
                body.pop()
                # Preserve trace metadata without altering the comparison fingerprint.
                vars(stmt)["_scopeaudit_folded"] = True
                if isinstance(stmt.test, ast.Compare):
                    stmt.test.left = prev.value
                else:
                    stmt.test = prev.value
        body.append(stmt)
    edited.body = body


def _tempfiles(tree: ast.Module) -> set[str]:
    # A custom __enter__ need not return the constructed resource.
    names = {
        item.asname or item.name
        for stmt in tree.body
        if isinstance(stmt, ast.ImportFrom) and not stmt.level and stmt.module == "tempfile"
        for item in stmt.names
        if item.name == "TemporaryFile"
    }
    if names:
        counts = bindings_in(tree)
        names = {k for k in names if counts[k] == 1}
    return names


def _resource_view(fn: Function, peer: Function, resources: set[str]) -> None:
    """Match whole, single-observation context conversions, never arbitrary with blocks."""
    if not resources or len(fn.body) != len(peer.body) or not _names(fn):
        return
    view = list(fn.body)
    aliases: Counter[str] = Counter()
    for i, (stmt, other) in enumerate(zip(fn.body, peer.body, strict=True)):
        if not (
            isinstance(stmt, ast.With)
            and len(stmt.items) == len(stmt.body) == 1
            and isinstance(other, ast.Assert)
            and isinstance(stmt.body[0], ast.Assert)
        ):
            continue
        call = stmt.items[0].context_expr
        alias = stmt.items[0].optional_vars
        if not (
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id in resources
            and isinstance(alias, ast.Name)
        ):
            return
        # Evaluate the resource once as the first argument, before any other call.
        check = copy.deepcopy(stmt.body[0])
        uses = [x for x in ast.walk(check) if isinstance(x, ast.Name) and x.id == alias.id]
        calls = [x for x in ast.walk(check) if isinstance(x, ast.Call)]
        if not (len(uses) == len(calls) == 1 and calls[0].args and calls[0].args[0] is uses[0]):
            return
        if any(
            isinstance(x, (ast.BoolOp, ast.IfExp, ast.Lambda, ast.comprehension, ast.NamedExpr))
            for x in ast.walk(check)
        ):
            return
        calls[0].args[0] = call
        if ast.dump(check) != ast.dump(other):
            return
        aliases[alias.id] += 1
        view[i] = check
    if aliases:
        counts = Counter(x.id for x in ast.walk(fn) if isinstance(x, ast.Name))
        if all(counts[k] == 2 * n for k, n in aliases.items()) and list(
            map(ast.dump, view)
        ) == list(map(ast.dump, peer.body)):
            fn.body = view


def _property_migration(
    a: dict[str, Function], b: dict[str, Function], tree: ast.Module
) -> None:
    """A lone missing call is risky. Require a consistent two-polarity migration."""
    if len(a) < 2 or a.keys() != b.keys():
        return
    edits = []
    attrs = set()
    signs: dict[tuple[str, str], set[bool]] = defaultdict(set)

    def asserts(fn: Function) -> list[ast.Assert]:
        return [n for n in ast.walk(fn) if isinstance(n, ast.Assert)]

    for name, fn in a.items():
        dest = b[name]
        if len(fn.body) != len(dest.body):
            return
        left, right = asserts(fn), asserts(dest)
        if len(left) != len(right):
            return
        for old, new in zip(left, right, strict=True):
            first, last = old.test, new.test
            negative = False
            if (
                isinstance(first, ast.UnaryOp)
                and isinstance(first.op, ast.Not)
                and isinstance(last, ast.UnaryOp)
                and isinstance(last.op, ast.Not)
            ):
                first, last = first.operand, last.operand
                negative = True
            if not (
                isinstance(first, ast.Call)
                and not first.args
                and not first.keywords
                and isinstance(first.func, ast.Attribute)
                and isinstance(first.func.value, ast.Name)
                and isinstance(last, ast.Attribute)
                and ast.dump(first.func) == ast.dump(last)
            ):
                continue
            attrs.add(last.attr)
            signs[name, first.func.value.id].add(negative)
            edits.append((old, new))
    if len(attrs) != 1 or len({k for (k, _), x in signs.items() if len(x) == 2}) < 2:
        return
    receivers: dict[str, set[bool]] = defaultdict(set)
    for (_, receiver), values in signs.items():
        receivers[receiver].update(values)
    if any(len(values) < 2 for values in receivers.values()):
        return
    # Explicit method declarations and remaining calls contradict the migration.
    if any(
        isinstance(n, Function)
        and n.name in attrs
        or isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr in attrs
        for n in ast.walk(tree)
    ):
        return
    saved = [old.test for old, _ in edits]
    for old, new in edits:
        old.test = ast.copy_location(copy.deepcopy(new.test), old.test)
    if any(ast.dump(a[k]) != ast.dump(b[k]) for k in a):
        for (old, _), expr in zip(edits, saved, strict=True):
            old.test = expr


def _retained_case(left: Function, right: Function) -> None:
    """A direct pytest expansion can retain the entire prior test as one literal row."""
    if not right.decorator_list or len(right.args.args) != len(left.args.args) + 1:
        return
    mark = right.decorator_list[-1]
    if not (
        isinstance(mark, ast.Call)
        and isinstance(mark.func, ast.Attribute)
        and mark.func.attr == "parametrize"
        and ast.unparse(mark.func) == "pytest.mark.parametrize"
        and len(mark.args) == 2
        and not mark.keywords
        and isinstance(mark.args[0], ast.Constant)
        and isinstance(mark.args[1], (ast.Tuple, ast.List))
        and 0 < len(mark.args[1].elts) <= 8
    ):
        return
    name = right.args.args[-1].arg
    if (
        mark.args[0].value != name
        or not _names(right)
        or left.args.defaults
        or right.args.defaults
    ):
        return
    rows = mark.args[1].elts
    if not all(isinstance(x, ast.Constant) and type(x.value) in (bool, str, int) for x in rows):
        return
    counts = bindings_in(right)
    if counts[name] != 1 or any(
        isinstance(n, ast.Name) and n.id == name for n in ast.walk(left)
    ):
        return
    paths = {
        p.arg
        for p in left.args.args
        if isinstance(p.annotation, ast.Name) and p.annotation.id == "Path"
    }
    for row in rows:
        assert isinstance(row, ast.Constant)
        fn = copy.deepcopy(right)
        fn.args.args.pop()
        fn.decorator_list.pop()
        kept = []
        aliases = {}
        for stmt in fn.body:
            if (
                isinstance(stmt, ast.If)
                and isinstance(stmt.test, ast.Name)
                and stmt.test.id == name
                and not row.value
                and not stmt.orelse
            ):
                continue
            if (
                isinstance(stmt, ast.Assign)
                and len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)
            ):
                dest = stmt.targets[0].id
                val = stmt.value
                if (
                    isinstance(val, ast.IfExp)
                    and isinstance(val.test, ast.Name)
                    and val.test.id == name
                ):
                    val = val.body if row.value else val.orelse
                elif (
                    isinstance(val, ast.BinOp)
                    and isinstance(val.op, ast.Div)
                    and isinstance(val.right, ast.Name)
                    and val.right.id == name
                    and row.value == "."
                    and isinstance(val.left, ast.Name)
                    and val.left.id in paths
                ):
                    val = val.left
                if (
                    val is not stmt.value
                    and isinstance(val, ast.Name)
                    and counts[dest] == 1
                    and counts[val.id] <= 1
                ):
                    aliases[dest] = val.id
                    continue
            for node in ast.walk(stmt):
                if isinstance(node, ast.Name) and node.id in aliases:
                    node.id = aliases[node.id]
            kept.append(stmt)
        fn.body = kept
        if aliases and ast.dump(fn) == ast.dump(left):
            # Preserve every added branch, fixture and marker for the other passes.
            old = [s for s in left.body if isinstance(s, ast.Assert)]
            new = [s for s in right.body if isinstance(s, ast.Assert)]
            for a, b in zip(old, new, strict=True):
                a.test = ast.copy_location(copy.deepcopy(b.test), a.test)
            return


def _align(left: Function, right: Function, case: bool) -> None:
    if ast.dump(left) == ast.dump(right):
        return
    _retained_case(left, right)
    if len(left.body) != len(right.body):
        _fold_local(*((left, right) if len(left.body) > len(right.body) else (right, left)))
    body = _renamed(left, right, case)
    if body is not None:
        left.body = body
    a, b = _Checks(case), _Checks(case)
    for stmt in left.body:
        a.visit(stmt)
    for stmt in right.body:
        b.visit(stmt)
    replacements: dict[ast.stmt, ast.Assert] = {}
    contains_ok: bool | None = None
    for key in a.forms.keys() & b.forms.keys():
        for (old, first), (new, last) in zip(a.forms[key], b.forms[key], strict=False):
            if ast.dump(old) != ast.dump(new):
                if any(
                    isinstance(n, ast.Attribute) and n.attr == "__contains__"
                    for stmt in (old, new)
                    for n in ast.walk(stmt)
                ):
                    if contains_ok is None:
                        contains_ok = _setup(left, case) == _setup(right, case) and not any(
                            isinstance(n, ast.Attribute)
                            and n.attr == "__contains__"
                            and not isinstance(n.ctx, ast.Load)
                            or isinstance(n, ast.Constant)
                            and n.value == "__contains__"
                            for n in ast.walk(right)
                        )
                    if not contains_ok:
                        continue
                replacements[old] = first
                replacements[new] = last
    if replacements:
        for fn in (left, right):
            fn.body = [replacements.get(s, s) for s in fn.body]


def align(old: ast.Module, new: ast.Module) -> tuple[ast.Module, ast.Module]:
    """Single ephemeral comparison shared by the static, local and witness passes."""
    first, last = aligned_modules(
        old, new, same_setup=lambda a, b: _renamed(a, b, False) is not None
    )
    a, b = functions(first), functions(last)
    ca, cb = unittest_methods(first), unittest_methods(last)
    resources = _tempfiles(first) & _tempfiles(last)
    _property_migration(a, b, last)
    for name in a.keys() & b.keys():
        left, right = a[name], b[name]
        if resources:
            _resource_view(left, right, resources)
            _resource_view(right, left, resources)
        _align(left, right, left in ca and right in cb)
    return first, last
