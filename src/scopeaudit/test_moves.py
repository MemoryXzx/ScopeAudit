"""Conservative same-file test refactoring views.

Only substitute a direct call to a newly introduced or removed assertion
helper. Keep shared helper edits visible to the existing data-flow analysis.
No module imports, method dispatch, evaluation or project execution.
"""

from __future__ import annotations

import ast
import copy
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass

from .facts import dotted, number, sig
from .flow import BUILTINS, Replace
from .localinfo import Function, bindings_in

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_MAX_NODES = 40000
_MAX_EXPANSIONS = 256
_MAX_CHECKS = 12
_SameSetup = Callable[[Function, Function], bool]


@dataclass(frozen=True)
class _Helper:
    args: tuple[str, ...]
    positional: int
    defaults: dict[str, ast.expr]
    checks: tuple[ast.Assert, ...]
    predicate: bool


def _helper(fn: ast.FunctionDef, writes: Counter[str]) -> _Helper | None:
    args = fn.args
    formals = [*args.posonlyargs, *args.args, *args.kwonlyargs]
    params = tuple(p.arg for p in formals)
    positional = len(params) - len(args.kwonlyargs)
    required = positional - len(args.defaults)
    if (
        fn.name.startswith(("test", "__"))
        or fn.decorator_list
        or getattr(fn, "type_params", None)
        or any(
            hint is not None
            and not (
                isinstance(hint, ast.Name)
                and hint.id in BUILTINS
                and not writes[hint.id]
                or isinstance(hint, ast.Constant)
                and (hint.value is None or type(hint.value) is str)
            )
            for hint in (fn.returns, *(a.annotation for a in formals))
        )
        or required < 1
        or required < len(args.posonlyargs)
        or args.vararg
        or args.kwarg
        or not 1 <= len(params) <= 8
        or len(set(params)) != len(params)
        or writes[fn.name] != 1
    ):
        return None
    # Omitted arguments must be literal values, never shared mutable
    # objects, names or expressions evaluated when the helper was defined.
    defaults: dict[str, ast.expr] = {}
    for name, value in zip(params[required:], [*args.defaults, *args.kw_defaults], strict=True):
        if value is None or (not isinstance(value, ast.Constant) and number(value) is None):
            return None
        defaults[name] = value
    items = fn.body[1:] if ast.get_docstring(fn, clean=False) is not None else fn.body
    if not 1 <= len(items) <= _MAX_CHECKS:
        return None
    checks = tuple(s for s in items if isinstance(s, ast.Assert))
    predicate = not checks
    if predicate:
        first = items[0]
        if len(items) != 1 or not isinstance(first, ast.Return) or first.value is None:
            return None
        checks = (ast.Assert(test=first.value, msg=None),)
    elif len(items) != len(checks):
        return None
    trusted = BUILTINS - writes.keys() - set(params)
    used: set[str] = set()
    for i, n in enumerate(ast.walk(ast.Module(body=list(checks), type_ignores=[]))):
        if i >= 384 or isinstance(
            n,
            (ast.NamedExpr, ast.Lambda, ast.comprehension, ast.Await, ast.Yield, ast.YieldFrom),
        ):
            return None
        if isinstance(n, ast.Name):
            if n.id in params:
                used.add(n.id)
            elif n.id not in trusted:
                return None
        if isinstance(n, ast.Call) and (
            not isinstance(n.func, ast.Name) or n.func.id not in trusted
        ):
            return None
    if used != set(params):
        return None
    return _Helper(params, positional, defaults, checks, predicate)


def _scope(tree: ast.Module, helpers: dict[str, _Helper]) -> tuple[str, dict[str, Function]]:
    """Compare the enclosing non-test context including class fixtures and marks."""
    tests: dict[str, Function] = {}
    counts: Counter[str] = Counter()

    def walk(body: list[ast.stmt], prefix: str) -> list[ast.stmt]:
        result: list[ast.stmt] = []
        for n in body:
            if (
                isinstance(n, _FUNCTIONS)
                and n.name.startswith("test")
                and not any(
                    dotted(d.func if isinstance(d, ast.Call) else d).rsplit(".", 1)[-1]
                    in {"fixture", "yield_fixture"}
                    for d in n.decorator_list
                )
            ):
                counts[prefix + n.name] += 1
                tests[prefix + n.name] = n
            elif not prefix and isinstance(n, ast.FunctionDef) and n.name in helpers:
                continue
            elif isinstance(n, ast.ClassDef) and (
                n.name.startswith(("Test", "test_"))
                or n.name.endswith(("Test", "Tests", "TestCase"))
                or any(dotted(b).endswith("TestCase") for b in n.bases)
            ):
                cls = copy.copy(n)
                cls.body = walk(n.body, prefix + n.name + "::")
                result.append(cls)
            else:
                result.append(n)
        return result

    shell = ast.Module(body=walk(tree.body, ""), type_ignores=[])
    return sig(shell), {k: v for k, v in tests.items() if counts[k] == 1}


def _single_observation(info: _Helper, arg: ast.expr) -> bool:
    # A dynamic expression can be forwarded only when it appears at the start
    # of the sole check and is evaluated exactly once, even on failure.
    if len(info.checks) != 1 or not isinstance(arg, (ast.Call, ast.Attribute, ast.Subscript)):
        return False
    check = info.checks[0]
    root = check.test
    if isinstance(root, ast.Compare):
        root = root.left
    while isinstance(root, (ast.Attribute, ast.Subscript)):
        root = root.value
    return (
        isinstance(root, ast.Name)
        and root.id == info.args[0]
        and sum(isinstance(n, ast.Name) and n.id == root.id for n in ast.walk(check)) == 1
        and _safe_value(arg)
    )


def _safe_value(value: ast.expr) -> bool:
    for i, n in enumerate(ast.walk(value)):
        if i >= 64 or isinstance(
            n,
            (ast.NamedExpr, ast.comprehension, ast.Lambda, ast.Yield, ast.YieldFrom, ast.Await),
        ):
            return False
    return True


def _inline(fn: Function, helpers: dict[str, _Helper]) -> Function:
    if not helpers:
        return fn
    # Never duplicate a call or property read during substitution.
    bound = {a.arg for a in [*fn.args.args, *fn.args.posonlyargs, *fn.args.kwonlyargs]}
    output: list[ast.stmt] = []
    changed = False
    for stmt in fn.body:
        expr = (
            stmt.test
            if isinstance(stmt, ast.Assert)
            else stmt.value
            if isinstance(stmt, ast.Expr)
            else None
        )
        if not (
            isinstance(expr, ast.Call)
            and isinstance(expr.func, ast.Name)
            and expr.func.id in helpers
        ):
            if isinstance(stmt, ast.Assign):
                bound.update(t.id for t in stmt.targets if isinstance(t, ast.Name))
            elif (
                isinstance(stmt, ast.AnnAssign)
                and stmt.value
                and isinstance(stmt.target, ast.Name)
            ):
                bound.add(stmt.target.id)
            output.append(stmt)
            continue
        info = helpers[expr.func.id]
        if (
            info.predicate != isinstance(stmt, ast.Assert)
            or not len(info.args) - len(info.defaults) <= len(expr.args) <= info.positional
        ):
            return fn
        if len(output) + len(info.checks) > _MAX_EXPANSIONS:
            return fn
        values = dict(zip(info.args, expr.args, strict=False))
        for kw in expr.keywords:
            if not kw.arg or kw.arg not in info.defaults or kw.arg in values:
                return fn
            values[kw.arg] = kw.value
        if not all(
            isinstance(x, ast.Constant)
            or isinstance(x, ast.Name)
            and x.id in bound
            or len(values) == 1
            and _single_observation(info, x)
            for x in values.values()
        ):
            return fn
        values = info.defaults | values
        for check in info.checks:
            # Copy the substitutions too. Replacement references its input
            # values and every substituted node must point to the call site.
            cloned = Replace(copy.deepcopy(values)).visit(copy.deepcopy(check))
            if not isinstance(cloned, ast.Assert):
                return fn
            for n in ast.walk(cloned):
                ast.copy_location(n, stmt)
            if isinstance(stmt, ast.Assert):
                cloned.msg = stmt.msg
            output.append(cloned)
        changed = True
    if not changed:
        return fn
    replacement = copy.copy(fn)
    replacement.body = output
    return replacement


def _other_statements(fn: Function) -> str:
    return sig(
        ast.Module(body=[s for s in fn.body if not isinstance(s, ast.Assert)], type_ignores=[])
    )


def _shape(fn: Function) -> str:
    stripped = copy.copy(fn)
    stripped.name = "_"
    return sig(stripped)


def _replace(tree: ast.Module, changes: dict[Function, Function]) -> ast.Module:
    if not changes:
        return tree

    def walk(items: list[ast.stmt]) -> list[ast.stmt]:
        result: list[ast.stmt] = []
        for stmt in items:
            if isinstance(stmt, _FUNCTIONS):
                result.append(changes.get(stmt, stmt))
            elif isinstance(stmt, ast.ClassDef):
                cls = copy.copy(stmt)
                cls.body = walk(stmt.body)
                result.append(cls)
            else:
                result.append(stmt)
        return result

    output = copy.copy(tree)
    output.body = walk(tree.body)
    return output


@dataclass
class _View:
    tests: dict[str, Function]
    helpers: dict[str, _Helper]
    shell: str


def _view(tree: ast.Module, peer_names: set[str]) -> _View:
    writes = bindings_in(tree)
    helpers = {}
    if not writes["*"]:
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name not in peer_names:
                helper = _helper(node, writes)
                if helper:
                    helpers[node.name] = helper
    # Once a defaulted helper escapes as a value, another statement might
    # change its runtime defaults before the call (including via getattr).
    if any(h.defaults for h in helpers.values()):
        direct = {n.func for n in ast.walk(tree) if isinstance(n, ast.Call)}
        for ref in ast.walk(tree):
            if (
                isinstance(ref, ast.Name)
                and ref not in direct
                and ref.id in helpers
                and helpers[ref.id].defaults
            ):
                del helpers[ref.id]
    shell, tests = _scope(tree, helpers)
    visible = {
        k: v for k, v in tests.items() if all(writes[part] == 1 for part in k.split("::"))
    }
    return _View(visible, helpers, shell)


def _symbols(tree: ast.Module) -> set[str] | None:
    names = set()
    for i, n in enumerate(ast.walk(tree)):
        if i >= _MAX_NODES:
            return None
        if isinstance(n, ast.Attribute) and n.attr in {
            "setattr",
            "delattr",
            "patch",
            "__dict__",
            "__defaults__",
            "__kwdefaults__",
        }:
            return None
        if isinstance(n, ast.Name):
            if n.id in {
                "eval",
                "exec",
                "globals",
                "locals",
                "vars",
                "setattr",
                "delattr",
                "__dict__",
            }:
                return None
            names.add(n.id)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(n.name)
    return names


def _same_boundary(
    left: Function, right: Function, same_setup: _SameSetup | None = None
) -> bool:
    # Pay attention to disabling statements before a call as well as to
    # decorators. Never hoist a check from within a branch, loop or handler.
    if _shape(left) != _shape(right):
        # A flat assertion match cannot track a moved check across a write.
        for fn in (left, right):
            checking = False
            for stmt in fn.body:
                if isinstance(stmt, ast.Assert):
                    checking = True
                elif checking:
                    return False
    return (
        type(left) is type(right)
        and sig(left.args) == sig(right.args)
        and sig(ast.Tuple(elts=left.decorator_list, ctx=ast.Load()))
        == sig(ast.Tuple(elts=right.decorator_list, ctx=ast.Load()))
        and all(
            isinstance(s, (ast.Assign, ast.AnnAssign, ast.Assert, ast.Pass))
            or isinstance(s, ast.Expr)
            and isinstance(s.value, ast.Constant)
            for fn in (left, right)
            for s in fn.body
        )
        and (
            _other_statements(left) == _other_statements(right)
            or same_setup is not None
            and same_setup(left, right)
        )
    )


def _without_unused_references(fn: Function, helpers: dict[str, _Helper]) -> Function:
    # A reference to a known helper does not execute the helper. Ignore it
    # only for the setup comparison, never turn it into an assertion.
    body = [
        s
        for s in fn.body
        if not (
            isinstance(s, ast.Expr) and isinstance(s.value, ast.Name) and s.value.id in helpers
        )
    ]
    if len(body) == len(fn.body):
        return fn
    view = copy.copy(fn)
    view.body = body
    return view


def _eligible_rename(fn: Function) -> bool:
    return not any(
        isinstance(n, ast.Name)
        and n.id in {fn.name, "request", "__name__", "__qualname__"}
        or isinstance(n, ast.Attribute)
        and n.attr in {"_testMethodName", "nodeid", "__name__", "__qualname__"}
        for n in ast.walk(fn)
    )


def _renamed_oracle(
    old: ast.Module, new: ast.Module, before: set[str], after: set[str]
) -> ast.Module | None:
    """Align a single closed helper rename, including non-trivial reference algorithms."""
    gone = [n for n in old.body if isinstance(n, ast.FunctionDef) and n.name not in after]
    added = [n for n in new.body if isinstance(n, ast.FunctionDef) and n.name not in before]
    if len(gone) != 1 or len(added) != 1:
        return None
    source, target = gone[0], added[0]
    if (
        source.decorator_list
        or any(
            fn.name.startswith(("test", "__", "setup", "teardown", "pytest_"))
            for fn in (source, target)
        )
        or _shape(source) != _shape(target)
    ):
        return None
    for tree, name in ((old, source.name), (new, target.name)):
        writes = bindings_in(tree)
        if writes["*"] or writes[name] != 1:
            return None

    # Require direct calls in assertions. Aliasing or passing the function
    # itself can make its identity or metadata observable to other code.
    view = copy.deepcopy(old)
    references = set()
    calls: set[ast.Name] = set()
    for n in ast.walk(view):
        if isinstance(n, ast.FunctionDef) and n.name == source.name:
            n.name = target.name
        elif isinstance(n, ast.Name):
            if n.id in {"dir", "getattr", "inspect", "_getframe", "currentframe"}:
                return None
            if n.id == source.name:
                references.add(n)
        elif isinstance(n, ast.Attribute) and n.attr in {
            "__name__",
            "__qualname__",
            "__code__",
            "co_name",
            "currentframe",
            "_getframe",
        }:
            return None
        elif isinstance(n, ast.Assert):
            calls.update(
                expr.func
                for expr in ast.walk(n.test)
                if isinstance(expr, ast.Call)
                and isinstance(expr.func, ast.Name)
                and expr.func.id == source.name
            )
    if not calls or references != calls:
        return None
    for reference in references:
        reference.id = target.name
    # A single extra edit anywhere, even a marker or one argument, must
    # leave the original comparator in charge.
    return view if ast.dump(view) == ast.dump(new) else None


def _compare(
    old: ast.Module,
    new: ast.Module,
    same_setup: _SameSetup | None = None,
    detached: frozenset[str] = frozenset(),
) -> tuple[dict[str, str], ast.Module, ast.Module]:
    before, after = _symbols(old), _symbols(new)
    if before is None or after is None:
        return {}, old, new
    oracle = _renamed_oracle(old, new, before, after)
    if oracle is not None:
        return {}, oracle, new
    a, b = _view(old, after - detached), _view(new, before - detached)
    if a.shell != b.shell or not detached <= (a.helpers.keys() & b.helpers.keys()):
        return {}, old, new
    pairs = {}
    changes: dict[Function, Function] = {}
    limit = _MAX_EXPANSIONS
    expanded: dict[Function, Function] = {}
    for view in (a, b):
        if not view.helpers:
            continue
        for key, fn in view.tests.items():
            if detached and (
                key not in b.tests
                or not any(
                    isinstance(s, ast.Expr)
                    and isinstance(s.value, ast.Name)
                    and s.value.id in detached
                    for s in b.tests[key].body
                )
            ):
                continue
            value = _inline(fn, view.helpers)
            if value is not fn:
                limit -= len(value.body)
                if limit < 0:
                    return {}, old, new
                expanded[fn] = value
    for name in sorted(a.tests.keys() & b.tests.keys()):
        prev, current = a.tests[name], b.tests[name]
        if prev not in expanded and current not in expanded:
            continue
        first, last = expanded.get(prev, prev), expanded.get(current, current)
        boundary = _without_unused_references(last, b.helpers) if prev in expanded else last
        if not _same_boundary(first, boundary, same_setup):
            continue
        if prev in expanded:
            changes[prev] = first
        if current in expanded:
            changes[current] = last
        if _shape(first) == _shape(last):
            pairs[name] = name

    missing: dict[tuple[str, str], list[str]] = defaultdict(list)
    added: dict[tuple[str, str], list[str]] = defaultdict(list)
    for index, prior, later in ((missing, a, b), (added, b, a)):
        for name in sorted(prior.tests.keys() - later.tests.keys()):
            fn = prior.tests[name]
            candidate = expanded.get(fn, fn)
            if _eligible_rename(candidate):
                index[(name.rpartition("::")[0], _shape(candidate))].append(name)
    for identity in sorted(missing.keys() & added.keys()):
        x, y = missing[identity], added[identity]
        if len(x) == len(y) == 1:
            old_fn, new_fn = a.tests[x[0]], b.tests[y[0]]
            if (old_fn in expanded or new_fn in expanded) and not _same_boundary(
                expanded.get(old_fn, old_fn), expanded.get(new_fn, new_fn)
            ):
                continue
            pairs[x[0]] = y[0]
            for original in (a.tests[x[0]], b.tests[y[0]]):
                if original in expanded:
                    changes[original] = expanded[original]

    lhs = {fn: changes[fn] for fn in a.tests.values() if fn in changes}
    rhs = {fn: changes[fn] for fn in b.tests.values() if fn in changes}
    return pairs, _replace(old, lhs), _replace(new, rhs)


def equivalent_tests(old: ast.Module, new: ast.Module) -> dict[str, str]:
    """Match unique same-owner moves and exact extractions. Never consume duplicate tests."""
    try:
        return _compare(old, new)[0]
    except (RecursionError, ValueError, OverflowError):
        return {}


def aligned_modules(
    old: ast.Module, new: ast.Module, *, same_setup: _SameSetup | None = None
) -> tuple[ast.Module, ast.Module]:
    """Expose checks inside new/deleted helpers so partial changes remain comparable.

    The comparison views share unaffected nodes with the input trees. They are
    for static comparison only and must never be compiled or executed.
    """

    # The equal-body test rename path is handled separately by compare_sources.
    # Ordinary edits need no expression traversal. In files with helpers,
    # inspect direct statements only for a suspicious unused function name.
    def candidates(tree: ast.Module) -> dict[str, ast.FunctionDef]:
        return {
            n.name: n
            for n in tree.body
            if isinstance(n, ast.FunctionDef) and not n.name.startswith(("test", "__"))
        }

    def references(body: list[ast.stmt]) -> set[str]:
        names: set[str] = set()
        for node in body:
            if isinstance(node, ast.ClassDef):
                names.update(references(node.body))
            elif isinstance(node, _FUNCTIONS) and node.name.startswith("test"):
                names.update(
                    s.value.id
                    for s in node.body
                    if isinstance(s, ast.Expr) and isinstance(s.value, ast.Name)
                )
        return names

    try:
        before, after = candidates(old), candidates(new)
        detached: frozenset[str] = frozenset()
        if before.keys() == after.keys():
            if not before:
                return old, new
            detached = frozenset(
                name
                for name in references(new.body) & after.keys()
                if sig(before[name]) == sig(after[name])
            )
            if not detached:
                return old, new
        _, first, last = _compare(old, new, same_setup, detached)
        return first, last
    except (RecursionError, ValueError, OverflowError):
        return old, new
