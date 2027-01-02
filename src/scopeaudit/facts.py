"""Parse Python, without importing tests or evaluating their expressions.

Store structural summaries only. Hashes compare syntax, not semantic equivalence.
"""

from __future__ import annotations

import ast
import hashlib
import math
from collections.abc import Container
from typing import Any

from . import tolerances
from .localinfo import Environment
from .meaning import ALIASES, bindings, boolean, key_access
from .model import BASE_FORMAT as BASE_FORMAT

Fact = dict[str, Any]
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _shape(x: object) -> object:
    """Serialize syntax, independent of ast.dump's changing empty-field policy.

    Keep list positions (including missing keyword defaults), distinguish types
    of constants and omit optional fields added empty by newer Python parsers.
    """
    if isinstance(x, ast.AST):
        return (
            type(x).__name__,
            tuple(
                (key, _shape(value))
                for key, value in ast.iter_fields(x)
                if value is not None and not (isinstance(value, list) and not value)
            ),
        )
    if isinstance(x, list):
        return [_shape(value) for value in x]
    return x


def sig(x: ast.AST | None) -> str:
    if x is None:
        return ""
    return hashlib.sha256(ascii(_shape(x)).encode("ascii")).hexdigest()[:24]


def dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return dotted(node.value) + "." + node.attr
    return ""


def number(expr: ast.AST | None) -> int | float | None:
    if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.USub):
        value = number(expr.operand)
        return -value if value is not None else None
    if (
        isinstance(expr, ast.Constant)
        and isinstance(expr.value, (float, int))
        and not isinstance(expr.value, bool)
    ):
        n: int | float = expr.value
        if abs(n) <= 10**9 and math.isfinite(n):
            return n
    return None


def keyword(call: ast.Call, name: str) -> ast.expr | None:
    return next((kw.value for kw in call.keywords if kw.arg == name), None)


def _fixed(expr: ast.expr) -> bool:
    # Identify a constant repetition without constructing it.
    return isinstance(expr, ast.Constant) or (
        isinstance(expr, ast.BinOp)
        and isinstance(expr.op, ast.Mult)
        and isinstance(expr.left, ast.Constant)
        and isinstance(expr.left.value, (str, bytes))
        and isinstance(expr.right, ast.Constant)
        and type(expr.right.value) is int
    )


def check(
    kind: str,
    left: ast.expr,
    right: ast.expr | None,
    line: int,
    approx: Container[str] = tolerances.DEFAULT,
) -> Fact:
    if (
        kind == "Eq"
        and isinstance(right, ast.Call)
        and dotted(right.func) in approx
        and right.args
    ):
        fact = check("approx", left, right.args[0], line)
        fact["abs"] = number(keyword(right, "abs"))
        fact["rel"] = number(keyword(right, "rel"))
        fact["tolerance"] = tolerances.profile(right)
        fact["options"] = sig(right)
        return fact
    # Canonicalize e.g. 2 == result to result == 2.
    if (
        _fixed(left)
        and right is not None
        and not _fixed(right)
        and kind in ("Eq", "NotEq", "Lt", "Gt", "LtE", "GtE")
    ):
        left, right = right, left
        kind = {"Lt": "Gt", "Gt": "Lt", "LtE": "GtE", "GtE": "LtE"}.get(kind, kind)
    ident = sig(left)
    fact = {"kind": kind, "left": ident, "right": sig(right), "line": line}
    if isinstance(left, ast.Call):
        fact["callee"] = sig(left.func)
    if kind == "raises":
        fact["broad"] = dotted(left) in (
            "Exception",
            "BaseException",
            "builtins.Exception",
            "builtins.BaseException",
        )
    if right is not None:
        value = number(right)
        if value is not None:
            fact["number"] = value
        if isinstance(right, ast.Constant):
            fact["rhs_type"] = type(right.value).__name__
            fact["literal"] = True
            if right.value is None:
                fact["none"] = True
            if right.value is True:
                fact["true"] = True
            if type(right.value) in (str, int, float, bytes, bool):
                fact["truth"] = bool(right.value)
        if isinstance(right, (ast.Set, ast.Tuple, ast.List)):
            fact["allowed"] = sorted({sig(e) for e in right.elts})
            if all(isinstance(e, ast.Constant) for e in right.elts):
                fact["literal_options"] = True
        if isinstance(right, (ast.Name, ast.Attribute)):
            fact["type_name"] = dotted(right) in (
                "int",
                "float",
                "str",
                "bool",
                "dict",
                "list",
                "object",
                "bytes",
            )
    # Inlining an assertion helper can expose a literal at both ends of
    # an equality: no observed return value participates. Never assume that
    # repeated calls, user objects or even x == x are necessarily equal.
    literal_equality = (
        kind == "Eq"
        and isinstance(left, ast.Constant)
        and isinstance(right, ast.Constant)
        and type(left.value) in (str, bytes, int, float, bool, type(None))
        and type(left.value) is type(right.value)
        and left.value == right.value
    )
    if (
        literal_equality
        or (kind == "truth" and isinstance(left, ast.Constant) and bool(left.value))
        or (kind == "Is" and ident == fact["right"] and isinstance(left, ast.Name))
    ):
        fact["vacuous"] = True
    return fact


def assertion(expr: ast.expr, line: int, approx: Container[str] = tolerances.DEFAULT) -> Fact:
    if isinstance(expr, ast.Compare) and len(expr.ops) == 1:
        return check(type(expr.ops[0]).__name__, expr.left, expr.comparators[0], line, approx)
    if isinstance(expr, ast.Call) and dotted(expr.func) == "isinstance" and len(expr.args) == 2:
        return check("type", expr.args[0], expr.args[1], line)
    if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
        return check("false", expr.operand, None, line)
    return check("truth", expr, None, line)


UNIT = {
    "assertEqual": "Eq",
    "assertNotEqual": "NotEq",
    "assertIs": "Is",
    "assertIsNot": "IsNot",
    "assertLess": "Lt",
    "assertLessEqual": "LtE",
    "assertGreater": "Gt",
    "assertGreaterEqual": "GtE",
    "assertIn": "In",
    "assertNotIn": "NotIn",
    "assertIsInstance": "type",
    "assertTrue": "truth",
    "assertFalse": "false",
    "assertAlmostEqual": "approx",
    "assertCountEqual": "multiset",
    "assertListEqual": "Eq",
    "assertTupleEqual": "Eq",
    "assertDictEqual": "Eq",
    "assertSetEqual": "Eq",
    "assertSequenceEqual": "Eq",
    "assertRegex": "regex",
}


def _membership_generator(node: ast.Assert, env: Environment | None) -> str:
    """Compare a bare membership generator with its direct all(...) repair."""
    expr = node.test
    if (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Name)
        and expr.func.id == "all"
        and env
        and "all" not in env.bound
        and len(expr.args) == 1
        and not expr.keywords
    ):
        expr = expr.args[0]
    if not isinstance(expr, ast.GeneratorExp) or len(expr.generators) != 1:
        return ""
    it = expr.generators[0]
    item = expr.elt
    if not (
        isinstance(it.target, ast.Name)
        and not it.ifs
        and not it.is_async
        and isinstance(item, ast.Compare)
        and len(item.ops) == 1
        and isinstance(item.ops[0], ast.In)
        and isinstance(item.left, ast.Name)
        and item.left.id == it.target.id
    ):
        return ""
    allowed = item.comparators[0]
    if isinstance(allowed, ast.Name) and env:
        bound = env.before(allowed.id, node.lineno)
        if bound and bound.value is not None:
            allowed = bound.value
    if any(
        not isinstance(x, (ast.Name, ast.Attribute, ast.Subscript, ast.Constant, ast.Load))
        or isinstance(x, ast.Name)
        and x.id == it.target.id
        for x in ast.walk(allowed)
    ):
        return ""
    return sig(it.iter) + sig(allowed)


class Body(ast.NodeVisitor):
    """Only inspect the executable test body, not nested helper definitions."""

    def __init__(
        self, bound: frozenset[str] = frozenset(), direct: frozenset[int] = frozenset()
    ) -> None:
        self.approx: Container[str] = tolerances.DEFAULT
        self.local: Environment | None = None
        self.bound = bound
        self.direct = direct
        self.checks: list[Fact] = []
        self.unused: list[Fact] = []
        self.guarded = 0
        self.marks: dict[str, int] = {}
        self.loops: dict[str, list[Fact]] = {}

    def visit_For(self, node: ast.For) -> None:
        start = len(self.checks)
        for stmt in node.body:
            self.visit(stmt)
        if (
            len(self.checks) > start
            and isinstance(node.iter, (ast.Tuple, ast.List, ast.Set))
            and not any(isinstance(v, ast.Starred) for v in node.iter.elts)
        ):
            self.loops.setdefault(sig(node.target), []).append(
                {"values": [sig(v) for v in node.iter.elts], "line": node.lineno}
            )
        for stmt in node.orelse:
            self.visit(stmt)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        pass

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        pass

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        pass

    def visit_With(self, node: ast.With | ast.AsyncWith) -> None:
        # A comparison inside raises may intentionally exercise an exception.
        guard = any(
            isinstance(item.context_expr, ast.Call)
            and dotted(item.context_expr.func).split(".")[-1]
            in {
                "raises",
                "assertRaises",
                "assertRaisesRegex",
                "suppress",
                "warns",
                "assertWarns",
                "assertWarnsRegex",
            }
            for item in node.items
        )
        self.guarded += int(guard)
        start = len(self.checks)
        self.generic_visit(node)
        self.guarded -= int(guard)
        if guard and len(node.items) == 1 and start < len(self.checks):
            first = self.checks[start]
            if first["kind"] == "raises" and first["line"] == node.items[0].context_expr.lineno:
                # Do not match repeated identical exception headers to the wrong operation.
                first["raise_site"] = sig(ast.Module(body=node.body, type_ignores=[]))

    visit_AsyncWith = visit_With

    def visit_Try(self, node: ast.Try | ast.TryStar) -> None:
        self.guarded += 1
        for stmt in node.body:
            self.visit(stmt)
        self.guarded -= 1
        for part in (*node.handlers, *node.orelse, *node.finalbody):
            self.visit(part)

    visit_TryStar = visit_Try

    def visit_Expr(self, node: ast.Expr) -> None:
        if isinstance(node.value, ast.Compare) and not self.guarded:
            self.unused.append({"line": node.lineno, "key": sig(node.value)})
        self.generic_visit(node)

    def visit_Assert(self, node: ast.Assert) -> None:
        item = assertion(node.test, node.lineno, self.approx)
        access = key_access(node.test) if id(node) in self.direct else None
        if access:
            item.update(slot=sig(access[0]) + ":" + sig(access[1]), requires=access[2])
        subject = node.test
        if isinstance(subject, ast.Compare) and len(subject.ops) == 1:
            subject = (
                subject.comparators[0]
                if isinstance(subject.left, ast.Constant)
                else subject.left
            )
        if boolean(subject, self.bound) or (
            self.local and self.local.boolean(subject, node.lineno)
        ):
            item["boolean"] = True
        if id(node) in self.direct and (generator := _membership_generator(node, self.local)):
            item["member_generator"] = generator
        if isinstance(node.test, ast.GeneratorExp):
            item["hazard"] = "generator_assert"
        elif isinstance(node.test, ast.Tuple) and any(
            not isinstance(e, ast.Starred) for e in node.test.elts
        ):
            item["hazard"] = "tuple_assert"
        elif isinstance(node.test, ast.Attribute) and node.test.attr in {
            "assert_called",
            "assert_called_once",
            "assert_called_with",
            "assert_called_once_with",
            "assert_has_calls",
            "assert_not_called",
        }:
            item["hazard"] = "uncalled_mock"
        self.checks.append(item)

    def visit_Call(self, node: ast.Call) -> None:
        name = dotted(node.func)
        method = name.split(".")[-1]
        if method not in self.bound:
            method = ALIASES.get(method, method)
        args = node.args
        if name in ("pytest.skip", "pytest.xfail", "pytest.importorskip", "self.skipTest"):
            self.marks["xfail" if "xfail" in method else "skip_call"] = node.lineno
        elif name in ("pytest.raises", "self.assertRaises", "self.assertRaisesRegex") and args:
            pattern = (
                args[1]
                if method == "assertRaisesRegex" and len(args) > 1
                else keyword(node, "match")
            )
            self.checks.append(check("raises", args[0], pattern, node.lineno))
        elif (
            name.startswith("self.assert") or (name.startswith("self.") and method in UNIT)
        ) and args:
            kind = UNIT.get(method, method)
            if method in ("assertIsNone", "assertIsNotNone"):
                self.checks.append(
                    check(
                        "Is" if method == "assertIsNone" else "IsNot",
                        args[0],
                        ast.Constant(None),
                        node.lineno,
                    )
                )
            elif kind == "truth":
                self.checks.append(assertion(args[0], node.lineno, self.approx))
            else:
                other = args[1] if kind != "false" and len(args) > 1 else None
                self.checks.append(check(kind, args[0], other, node.lineno, self.approx))
                if kind == "approx" and method == "assertAlmostEqual":
                    self.checks[-1]["unittest_tolerance"] = tolerances.unittest_tolerance(node)
                    self.checks[-1]["options"] = sig(node)
            if boolean(args[0], self.bound) or (
                self.local and self.local.boolean(args[0], node.lineno)
            ):
                self.checks[-1]["boolean"] = True
        elif (
            isinstance(node.func, ast.Attribute)
            and method
            in {
                "assert_called_once_with",
                "assert_called_with",
                "assert_called_once",
                "assert_called",
                "assert_not_called",
                "assert_any_call",
                "assert_any_await",
                "assert_awaited_once_with",
                "assert_awaited_with",
                "assert_awaited_once",
                "assert_awaited",
                "assert_not_awaited",
            }
            and (
                method.endswith("_with")
                or method.startswith("assert_any_")
                or not (args or node.keywords)
            )
        ):
            # The receiver and argument hashes survive a method-only edit.
            payload = ast.Call(
                func=ast.Name(id="_", ctx=ast.Load()), args=args, keywords=node.keywords
            )
            self.checks.append(
                check("mock:" + method[7:], node.func.value, payload, node.lineno)
            )
        elif name in ("self.fail", "pytest.fail"):
            self.checks.append(check("fail", node.func, None, node.lineno))
        self.generic_visit(node)


def decorators(nodes: list[ast.expr]) -> tuple[dict[str, int], dict[str, list[str]]]:
    marks: dict[str, int] = {}
    params: dict[str, list[str]] = {}
    for dec in nodes:
        target = dec.func if isinstance(dec, ast.Call) else dec
        name = dotted(target)
        leaf = name.rsplit(".", 1)[-1]
        if leaf in ("skip", "skipif", "xfail", "skipIf", "skipUnless", "expectedFailure"):
            if (
                leaf not in ("skip", "expectedFailure")
                and isinstance(dec, ast.Call)
                and dec.args
            ):
                cond = dec.args[0]
                if isinstance(cond, ast.Constant) and cond.value is (leaf == "skipUnless"):
                    continue
            kind = (
                "xfail"
                if leaf in ("xfail", "expectedFailure")
                else "skip"
                if leaf == "skip"
                else "skipif"
            )
            marks[kind] = dec.lineno
        elif name == "pytest.mark.parametrize" and isinstance(dec, ast.Call):
            names = dec.args[0] if dec.args else keyword(dec, "argnames")
            values = dec.args[1] if len(dec.args) > 1 else keyword(dec, "argvalues")
            if isinstance(values, (ast.Tuple, ast.List)):
                params[sig(names)] = [sig(value) for value in values.elts]
    return marks, params


def assignments(statements: list[ast.stmt], checks: list[Fact]) -> dict[str, Fact]:
    """Connect a direct local binding to a check without pretending to do dataflow."""
    subjects = {c["left"] for c in checks}
    bindings: dict[str, Fact] = {}
    repeated = set()
    for stmt in statements:
        if not (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
        ):
            continue
        key = sig(ast.Name(id=stmt.targets[0].id, ctx=ast.Load()))
        if key not in subjects:
            continue
        if key in bindings:
            repeated.add(key)
        bindings[key] = {"value": sig(stmt.value), "line": stmt.lineno}
    return {k: v for k, v in bindings.items() if k not in repeated}


def parse(
    path: str,
    content: bytes,
    *,
    module: ast.Module | None = None,
    bound: frozenset[str] | None = None,
) -> Fact:
    """Summarize top-level test functions and class methods, including async tests."""
    try:
        if module is None:
            module = ast.parse(content, filename=path)
    except (SyntaxError, ValueError, LookupError, RecursionError, OverflowError) as exc:
        return {"error": "parse_error", "line": getattr(exc, "lineno", None), "tests": {}}
    from .assertions import normalize
    from .hazards import find as find_hazards
    from .type_evidence import Hints

    try:
        normalize(module)
        hints = Hints(module)
    except (ValueError, RecursionError, OverflowError):
        return {"error": "parse_error", "line": None, "tests": {}}

    names = bound if bound is not None else bindings(module)
    approx = tolerances.names(module, names)
    tests: dict[str, Fact] = {}

    def walk(
        nodes: list[ast.stmt], prefix: str = "", inherited: list[ast.expr] | None = None
    ) -> None:
        for item in nodes:
            if isinstance(item, ast.ClassDef):
                if (
                    item.name.startswith(("Test", "test_"))
                    or item.name.endswith(("Test", "Tests", "TestCase"))
                    or any(dotted(base).endswith("TestCase") for base in item.bases)
                ):
                    walk(
                        item.body,
                        prefix + item.name + "::",
                        (inherited or []) + item.decorator_list,
                    )
                continue
            if not isinstance(item, FUNCTIONS) or not item.name.startswith("test"):
                continue
            key = prefix + item.name
            decs = (inherited or []) + item.decorator_list
            body = Body(names, frozenset(map(id, item.body)))
            body.approx = approx
            body.local = Environment(item, names, hints)
            statements = item.body[:]
            if ast.get_docstring(item, clean=False) is not None:
                statements = statements[1:]
            for stmt in statements:
                body.visit(stmt)
            marks, params = decorators(decs)
            marks.update(body.marks)
            previous = tests.get(key)
            occurrences = previous["lines"][:] if previous else []
            occurrences.append(item.lineno)
            tests[key] = {
                "line": item.lineno,
                "lines": occurrences,
                "marks": marks,
                "params": params,
                "checks": body.checks,
                "hazards": find_hazards(statements),
                "unused": body.unused,
                "loops": body.loops,
                "bindings": assignments(statements, body.checks),
                "body": sig(ast.Module(body=statements, type_ignores=[])),
                "decorators": sig(ast.List(elts=decs, ctx=ast.Load())),
                "signature": sig(item.args),
                "async": isinstance(item, ast.AsyncFunctionDef),
            }

    try:
        walk(module.body)
    except (ValueError, RecursionError, OverflowError):
        return {"error": "analysis_limit", "line": None, "tests": {}}
    return {"tests": tests}
