"""Align *observations* before comparing checks, never silence a whole diff.

The two input trees are private to file_review. No rewritten code is executed,
cached or sent to the mutation planner. Keep the head spelling for reviewers.
"""

from __future__ import annotations

import ast
import copy
from collections import defaultdict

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


def _align(left: Function, right: Function, case: bool) -> None:
    if ast.dump(left) == ast.dump(right):
        return
    body = _renamed(left, right, case)
    if body is not None:
        left.body = body
    a, b = _Checks(case), _Checks(case)
    for stmt in left.body:
        a.visit(stmt)
    for stmt in right.body:
        b.visit(stmt)
    replacements: dict[ast.stmt, ast.Assert] = {}
    for key in a.forms.keys() & b.forms.keys():
        for (old, first), (new, last) in zip(a.forms[key], b.forms[key], strict=False):
            if ast.dump(old) != ast.dump(new):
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
    for name in a.keys() & b.keys():
        left, right = a[name], b[name]
        _align(left, right, left in ca and right in cb)
    return first, last
