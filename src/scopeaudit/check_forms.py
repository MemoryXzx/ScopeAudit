"""Canonical acceptance predicates for simple Python and TestCase checks.

The caller must establish TestCase dispatch with unittest_methods() before
rewriting a self.assert* call. These ASTs are for comparison in an enabled
assertion context only. They are never executed or written to a test file.
"""

from __future__ import annotations

import ast
import copy

from .localinfo import Function, bindings_in
from .meaning import ALIASES

_METHODS: dict[str, type[ast.cmpop]] = {
    "assertEqual": ast.Eq,
    "assertNotEqual": ast.NotEq,
    "assertIs": ast.Is,
    "assertIsNot": ast.IsNot,
    "assertLess": ast.Lt,
    "assertLessEqual": ast.LtE,
    "assertGreater": ast.Gt,
    "assertGreaterEqual": ast.GtE,
    "assertIn": ast.In,
    "assertNotIn": ast.NotIn,
}
_FLIP: dict[type[ast.cmpop], type[ast.cmpop]] = {
    ast.Eq: ast.Eq,
    ast.NotEq: ast.NotEq,
    ast.Lt: ast.Gt,
    ast.Gt: ast.Lt,
    ast.LtE: ast.GtE,
    ast.GtE: ast.LtE,
    ast.Is: ast.Is,
    ast.IsNot: ast.IsNot,
}
_NEGATE: dict[type[ast.cmpop], type[ast.cmpop]] = {
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
}
_UNARY = {"assertTrue", "assertFalse", "assertIsNone", "assertIsNotNone"}
_BASES = {
    "unittest.TestCase",
    "unittest.case.TestCase",
    "unittest.IsolatedAsyncioTestCase",
    "unittest.async_case.IsolatedAsyncioTestCase",
}
_HOOKS = {
    *_METHODS,
    *_UNARY,
    *ALIASES,
    "fail",
    "failureException",
    "__getattr__",
    "__getattribute__",
    "_baseAssertEqual",
    "_getAssertEqualityFunc",
    "assertDictEqual",
    "assertListEqual",
    "assertTupleEqual",
    "assertSequenceEqual",
    "assertSetEqual",
    "assertMultiLineEqual",
    "addTypeEqualityFunc",
    "_type_equality_funcs",
}


def _leaf(target: ast.expr) -> str:
    if isinstance(target, ast.Name):
        return target.id
    return target.attr if isinstance(target, ast.Attribute) else ""


def _changed_dispatch(node: ast.AST) -> bool:
    if isinstance(node, ast.Attribute):
        return node.attr in {"addTypeEqualityFunc", "_type_equality_funcs"} or (
            node.attr in _HOOKS and not isinstance(node.ctx, ast.Load)
        )
    if (
        isinstance(node, ast.Subscript)
        and not isinstance(node.ctx, ast.Load)
        and isinstance(node.value, ast.Attribute)
        and node.value.attr == "__dict__"
    ):
        return not isinstance(node.slice, ast.Constant) or node.slice.value in _HOOKS
    if not isinstance(node, ast.Call) or not node.args:
        return False
    target = node.func
    leaf = _leaf(target)
    if leaf in {"__setattr__", "__delattr__"}:
        return True
    if leaf == "patch":
        path = node.args[0]
        return (
            isinstance(path, ast.Constant)
            and isinstance(path.value, str)
            and path.value.rsplit(".", 1)[-1] in _HOOKS
        )
    if leaf in {"setattr", "delattr"} or (
        leaf == "object"
        and isinstance(target, ast.Attribute)
        and _leaf(target.value) == "patch"
    ):
        if len(node.args) < 2:
            return True
        name = node.args[1]
        return not isinstance(name, ast.Constant) or name.value in _HOOKS
    return False


def unittest_methods(tree: ast.Module) -> set[Function]:
    """Find direct TestCase methods with an unambiguous self binding.

    Inherit only from a single, explicitly imported standard base. Opt out on
    local overrides and obvious runtime changes to the comparison machinery.
    """
    from .facts import dotted
    from .links import imports, qualify

    classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    if not classes:
        return set()
    env = imports(tree, "test.py")
    if not env or any(_changed_dispatch(n) for n in ast.walk(tree)):
        return set()
    result: set[Function] = set()
    for cls in classes:
        if (
            len(cls.bases) != 1
            or cls.decorator_list
            or cls.keywords
            or qualify(dotted(cls.bases[0]), env) not in _BASES
            or _HOOKS.intersection(bindings_in(cls))
        ):
            continue
        for method in cls.body:
            if not isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            args = method.args.posonlyargs + method.args.args
            if (
                args
                and args[0].arg == "self"
                and not method.decorator_list
                and bindings_in(method)["self"] == 1
            ):
                result.add(method)
    return result


def _literal(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) or (
        isinstance(node, ast.UnaryOp)
        and isinstance(node.op, (ast.UAdd, ast.USub))
        and isinstance(node.operand, ast.Constant)
        and type(node.operand.value) in (int, float)
    )


def _predicate(test: ast.expr) -> ast.expr:
    # Only membership and identity have an exact complementary predicate.
    # In particular, NaN and user-defined comparisons defeat ordered negation.
    negated = isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not)
    inner = test.operand if isinstance(test, ast.UnaryOp) and negated else test
    if (
        isinstance(inner, ast.Call)
        and isinstance(inner.func, ast.Attribute)
        and inner.func.attr == "__contains__"
        and not inner.keywords
        and len(inner.args) == 1
        and _literal(inner.args[0])
        and isinstance(inner.func.value, (ast.Name, ast.Subscript))
    ):
        # Assert checks truth only. Moving this literal past the receiver
        # cannot move a producer call or evaluate the receiver twice.
        inner = ast.copy_location(
            ast.Compare(inner.args[0], [ast.In()], [inner.func.value]), inner
        )
    if not isinstance(inner, ast.Compare) or len(inner.ops) != 1:
        return test
    left, right = inner.left, inner.comparators[0]
    kind = type(inner.ops[0])
    if negated:
        if kind not in _NEGATE:
            return test
        kind = _NEGATE[kind]
    # A scalar literal can be moved without reordering two observations.
    if kind in _FLIP and _literal(left) and not _literal(right):
        left, right, kind = right, left, _FLIP[kind]
    return ast.copy_location(ast.Compare(left, [kind()], [right]), test)


def _argument_names(method: str) -> tuple[str, ...]:
    if method in {"assertTrue", "assertFalse"}:
        return ("expr",)
    if method in {"assertIsNone", "assertIsNotNone"}:
        return ("obj",)
    if method in {"assertIn", "assertNotIn"}:
        return ("member", "container")
    if method in {"assertIs", "assertIsNot"}:
        return ("expr1", "expr2")
    if method in {"assertEqual", "assertNotEqual"}:
        return ("first", "second")
    return ("a", "b")


def _unwrap(call: ast.Call) -> ast.expr | None:
    if not (
        isinstance(call.func, ast.Attribute)
        and isinstance(call.func.value, ast.Name)
        and call.func.value.id == "self"
    ):
        return None
    method = ALIASES.get(call.func.attr, call.func.attr)
    if method not in _METHODS and method not in _UNARY:
        return None
    names = _argument_names(method)
    args = list(call.args)
    if any(isinstance(a, ast.Starred) for a in args):
        return None
    for kw in call.keywords:
        # Bind only in the original evaluation order, rejecting * and **.
        if len(args) > len(names) or kw.arg != (*names, "msg")[len(args)]:
            return None
        args.append(kw.value)
    if len(args) == len(names) + 1 and isinstance(args[-1], ast.Constant):
        args.pop()
    if len(args) != len(names):
        return None
    if method == "assertTrue":
        return args[0]
    if method == "assertFalse":
        return ast.copy_location(ast.UnaryOp(ast.Not(), args[0]), call)
    if method in {"assertIsNone", "assertIsNotNone"}:
        op = ast.Is() if method == "assertIsNone" else ast.IsNot()
        return ast.copy_location(ast.Compare(args[0], [op], [ast.Constant(None)]), call)
    return ast.copy_location(ast.Compare(args[0], [_METHODS[method]()], [args[1]]), call)


def normalized(stmt: ast.stmt) -> ast.Assert | None:
    """Convert one supported statement under the caller's TestCase assumption."""
    if isinstance(stmt, ast.Assert):
        if stmt.msg is not None and not isinstance(stmt.msg, ast.Constant):
            return None
        test = stmt.test
    elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
        expr = _unwrap(stmt.value)
        if expr is None:
            return None
        test = expr
    else:
        return None
    for i, n in enumerate(ast.walk(test)):
        if i >= 180 or isinstance(n, (ast.NamedExpr, ast.Yield, ast.YieldFrom)):
            return None
    try:
        check = ast.Assert(_predicate(copy.deepcopy(test)), None)
        return ast.fix_missing_locations(ast.copy_location(check, stmt))
    except RecursionError:
        return None


def equivalent(before: ast.stmt, after: ast.stmt) -> bool:
    """Compare fully aligned acceptance predicates, never just their operators."""
    old, new = normalized(before), normalized(after)
    return old is not None and new is not None and ast.dump(old.test) == ast.dump(new.test)
