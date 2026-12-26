"""Bounded counterexamples for one-subject, straight-line checks.

No eval, project imports or dynamic attribute access. This deliberately small
interpreter only operates on built-in scalars it constructs itself. It never
receives benchmark domains, verdict labels or examples from the scoring layer.
"""

from __future__ import annotations

import ast
import operator
from dataclasses import dataclass
from typing import Any

from .facts import Fact
from .meaning import ALIASES

COMPARE: dict[type[ast.cmpop], Any] = {
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Is: operator.is_,
    ast.IsNot: operator.is_not,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}
METHODS = {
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
TYPES = {"int": int, "bool": bool, "str": str, "float": float, "object": object}
SCALARS = (int, bool, str, type(None))


class Unsupported(Exception):
    pass


def value_of(node: ast.expr, x: object) -> Any:
    if isinstance(node, ast.Name):
        if node.id in {"isinstance", "len", "sorted", "set", *TYPES}:
            raise Unsupported
        return x
    if isinstance(node, ast.Constant) and type(node.value) in SCALARS:
        return node.value
    if isinstance(node, (ast.Tuple, ast.Set, ast.List)):
        values = [value_of(n, x) for n in node.elts]
        if isinstance(node, ast.Set):
            return set(values)
        return tuple(values) if isinstance(node, ast.Tuple) else values
    if isinstance(node, ast.UnaryOp):
        if isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant):
            return -value_of(node.operand, x)
        if isinstance(node.op, ast.Not):
            return not value_of(node.operand, x)
    if isinstance(node, ast.BoolOp):
        for part in node.values:
            v = value_of(part, x)
            if bool(v) == isinstance(node.op, ast.Or):
                return v
        return v
    if isinstance(node, ast.Compare):
        left = value_of(node.left, x)
        for op, right_node in zip(node.ops, node.comparators, strict=True):
            if isinstance(op, (ast.Is, ast.IsNot)) and not (
                isinstance(right_node, ast.Constant)
                and type(right_node.value) in (bool, type(None))
            ):
                raise Unsupported
            right = value_of(right_node, x)
            if not COMPARE[type(op)](left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.Call) and not node.keywords:
        if isinstance(node.func, ast.Name):
            if len(node.args) == 1:
                v = value_of(node.args[0], x)
                if node.func.id == "len":
                    return len(v)
                if node.func.id == "bool":
                    return bool(v)
                if node.func.id == "sorted":
                    return sorted(v)
                if node.func.id == "set":
                    return set(v)
            if (
                node.func.id == "isinstance"
                and len(node.args) == 2
                and isinstance(node.args[1], ast.Name)
                and node.args[1].id in TYPES
            ):
                return isinstance(value_of(node.args[0], x), TYPES[node.args[1].id])
        if isinstance(node.func, ast.Attribute):
            obj = value_of(node.func.value, x)
            if type(obj) is not str:
                raise TypeError
            if not node.args:
                if node.func.attr == "lower":
                    return obj.lower()
                if node.func.attr == "upper":
                    return obj.upper()
                if node.func.attr == "strip":
                    return obj.strip()
            if len(node.args) == 1:
                arg = value_of(node.args[0], x)
                if node.func.attr == "startswith":
                    return obj.startswith(arg)
                if node.func.attr == "endswith":
                    return obj.endswith(arg)
    raise Unsupported


def extract(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.expr]:
    expressions: list[ast.expr] = []
    for stmt in fn.body:
        if isinstance(stmt, ast.Assert):
            expressions.append(stmt.test)
        elif isinstance(stmt, ast.Pass) or (
            isinstance(stmt, ast.Expr)
            and isinstance(stmt.value, ast.Constant)
            and isinstance(stmt.value.value, str)
        ):
            continue
        elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            call = stmt.value
            if not (
                isinstance(call.func, ast.Attribute)
                and isinstance(call.func.value, ast.Name)
                and call.func.value.id == "self"
                and not call.keywords
            ):
                raise Unsupported
            method = ALIASES.get(call.func.attr, call.func.attr)
            if method in METHODS and len(call.args) == 2:
                expressions.append(
                    ast.Compare(
                        left=call.args[0], ops=[METHODS[method]()], comparators=[call.args[1]]
                    )
                )
            elif method == "assertTrue" and len(call.args) == 1:
                expressions.append(call.args[0])
            elif method == "assertFalse" and len(call.args) == 1:
                expressions.append(ast.UnaryOp(op=ast.Not(), operand=call.args[0]))
            elif method == "assertIsInstance" and len(call.args) == 2:
                expressions.append(
                    ast.Call(
                        func=ast.Name(id="isinstance", ctx=ast.Load()),
                        args=call.args,
                        keywords=[],
                    )
                )
            else:
                raise Unsupported
        else:
            raise Unsupported
    return expressions


def _domain(conditions: list[ast.expr]) -> tuple[str, list[Any]]:
    names: set[str] = set()
    nums = {-2, -1, 0, 1, 2}
    strings = {"", "a", "b", "ab", "ba", " "}
    total = 0
    for condition in conditions:
        for node in ast.walk(condition):
            total += 1
            if total > 180:
                raise Unsupported
            if isinstance(node, ast.Name) and node.id not in {
                "isinstance",
                "len",
                "sorted",
                "set",
                *TYPES,
            }:
                names.add(node.id)
            if isinstance(node, ast.Constant):
                c = node.value
                if type(c) is int and abs(c) <= 10**6:
                    for z in (c, -c):
                        nums.update((z - 1, z, z + 1))
                elif type(c) is str and len(c) <= 64:
                    strings.update((c, c.upper(), c.lower(), c + "x", "x" + c, c * 2, c[::-1]))
                elif type(c) not in (bool, type(None)):
                    raise Unsupported
    if len(names) != 1:
        raise Unsupported
    subject = next(iter(names))
    for n in nums:
        if 0 <= n <= 64:
            strings.add("a" * n)
    return subject, [*sorted(nums), False, True, None, *sorted(strings)]


def functions(src: bytes | ast.Module) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    result: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}

    duplicates: set[str] = set()

    def visit(nodes: list[ast.stmt], prefix: str = "") -> None:
        for obj in nodes:
            if isinstance(obj, ast.ClassDef):
                visit(obj.body, prefix + obj.name + "::")
            if isinstance(obj, (ast.FunctionDef, ast.AsyncFunctionDef)) and obj.name.startswith(
                "test"
            ):
                key = prefix + obj.name
                if key in result:
                    duplicates.add(key)
                result[key] = obj

    visit((src if isinstance(src, ast.Module) else ast.parse(src)).body)
    # Duplicate definitions are reported separately. Keep analyzing unrelated tests.
    return {name: fn for name, fn in result.items() if name not in duplicates}


@dataclass
class Changes:
    """Per-file view shared by the three diff analyses; never persisted."""

    a: ast.Module
    b: ast.Module
    old: dict[str, ast.FunctionDef | ast.AsyncFunctionDef]
    new: dict[str, ast.FunctionDef | ast.AsyncFunctionDef]
    names: list[str]
    bound: frozenset[str]

    @classmethod
    def from_parsed(
        cls, a: ast.Module, b: ast.Module, old_file: Fact, new_file: Fact, bound: frozenset[str]
    ) -> Changes:
        before, after = functions(a), functions(b)
        names = []
        for key in sorted(before.keys() & after.keys()):
            x = old_file["tests"].get(key)
            y = new_file["tests"].get(key)
            if x and y:
                if x["body"] != y["body"]:
                    names.append(key)
            elif ast.dump(before[key]) != ast.dump(after[key]):
                names.append(key)
        return cls(a, b, before, after, names, bound)


def search(left: bytes, right: bytes, *, changes: Changes | None = None) -> list[Fact]:
    """Find concrete changes to predicates. A miss means only 'not found here'."""
    try:
        old, new = (
            (changes.old, changes.new) if changes else (functions(left), functions(right))
        )
    except (Unsupported, ValueError, SyntaxError, RecursionError, LookupError, OverflowError):
        return []
    rows = []
    for key in changes.names if changes else sorted(old.keys() & new.keys()):
        before, after = old[key], new[key]
        if (
            before.decorator_list
            or after.decorator_list
            or ast.dump(before.args) != ast.dump(after.args)
            or type(before) is not type(after)
        ):
            continue
        try:
            if not changes and ast.dump(before) == ast.dump(after):
                continue
            a, b = extract(before), extract(after)
            subject, values = _domain(a + b)
            lost = []
            gained = valid = accepted = 0
            for val in values:
                try:
                    la = all(value_of(node, val) for node in a)
                    lb = all(value_of(node, val) for node in b)
                except (TypeError, ValueError):
                    continue
                valid += 1
                accepted += int(la and lb)
                gained += int(la and not lb)
                if lb and not la:
                    lost.append(val)
            if not accepted:
                continue
            row: Fact = {
                "test": key,
                "subject": subject,
                "line": after.lineno,
                "tried": valid,
                "lost": len(lost),
                "gained": gained,
            }
            if lost:
                val = lost[0]
                row["example"] = (
                    val if not isinstance(val, str) else {"string_length": len(val)}
                )
            rows.append(row)
        except (Unsupported, RecursionError, TypeError, ValueError, KeyError):
            continue
    return rows


def priority(diff: Fact, proof: list[Fact]) -> bool:
    """Separate experimental ranking. Original static findings remain visible."""
    by_test = {(v.get("path", "test_case.py"), v["test"]) for v in proof}
    supported = {
        "constraint_relaxed",
        "expectation_changed",
        "exact_to_truth",
        "exact_to_type",
        "assertion_changed",
        "input_changed",
        "assertion_removed",
        "vacuous",
    }
    return any(row["lost"] for row in proof) or any(
        f["severity"] in {"review", "high"}
        and ((f["path"], f["test"]) not in by_test or f["rule"] not in supported)
        for f in diff["findings"]
    )
