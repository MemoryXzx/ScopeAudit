"""Direction of a single edited assertion, conditional on the same observation.

Never run test expressions. Use only bounded built-in literals and a small set
of operations. The accepted domain here is a model, not a reachability claim.
"""

from __future__ import annotations

import ast
import math
import operator
from collections import Counter
from dataclasses import dataclass
from typing import Any

from .facts import Fact
from .witness import METHODS, Unsupported, functions

OPS: dict[str, Any] = {
    "Eq": operator.eq,
    "NotEq": operator.ne,
    "Lt": operator.lt,
    "LtE": operator.le,
    "Gt": operator.gt,
    "GtE": operator.ge,
    "Is": operator.is_,
    "IsNot": operator.is_not,
    "In": lambda x, y: x in y,
    "NotIn": lambda x, y: x not in y,
    "contains": lambda x, y: y in x,
    "excludes": lambda x, y: y not in x,
    "startswith": lambda x, y: x.startswith(y),
    "endswith": lambda x, y: x.endswith(y),
    "truth": lambda x, y: bool(x),
    "false": lambda x, y: not x,
    "lower": lambda x, y: x.lower() == y,
    "strip": lambda x, y: x.strip() == y,
    "upper": lambda x, y: x.upper() == y,
}
REVERSE = {
    "Eq": "Eq",
    "NotEq": "NotEq",
    "Is": "Is",
    "IsNot": "IsNot",
    "Gt": "Lt",
    "GtE": "LtE",
    "Lt": "Gt",
    "LtE": "GtE",
    "In": "contains",
    "NotIn": "excludes",
}
TEXT = {"contains", "excludes", "startswith", "endswith", "strip", "lower", "upper"}
EXCEPTIONS = {
    c.__name__: c
    for c in (
        Exception,
        BaseException,
        ArithmeticError,
        LookupError,
        ValueError,
        TypeError,
        IndexError,
        KeyError,
        AttributeError,
        RuntimeError,
        NotImplementedError,
        OSError,
        FileNotFoundError,
        PermissionError,
        ConnectionError,
        TimeoutError,
        AssertionError,
        UnicodeError,
        UnicodeDecodeError,
        ImportError,
        ModuleNotFoundError,
        OverflowError,
        ZeroDivisionError,
    )
}


@dataclass
class Predicate:
    subject: str
    op: str
    value: Any


def literal(node: ast.AST) -> Any:
    if isinstance(node, ast.Constant):
        v: Any = node.value
        if (
            v is None
            or type(v) is bool
            or type(v) in (str, bytes)
            and len(v) <= 512
            or type(v) in (int, float)
            and abs(v) <= 10**14
        ):
            return v
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        val = literal(node.operand)
        if type(val) in (int, float):
            return -val
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)) and len(node.elts) <= 24:
        values = [literal(e) for e in node.elts]
        if isinstance(node, ast.Tuple):
            return tuple(values)
        if isinstance(node, ast.Set):
            return set(values)
        return values
    raise Unsupported


def key(expr: ast.expr) -> str:
    if not isinstance(expr, (ast.Name, ast.Subscript, ast.Call, ast.Attribute)):
        raise Unsupported
    return ast.dump(expr)


def comparison(a: ast.expr, op: str, b: ast.expr) -> Predicate:
    try:
        value = literal(b)
    except Unsupported:
        if op not in REVERSE:
            raise
        value = literal(a)
        a, op = b, REVERSE[op]
    if op in ("Is", "IsNot") and value is not None and type(value) is not bool:
        raise Unsupported
    if (
        isinstance(a, ast.Call)
        and isinstance(a.func, ast.Attribute)
        and not a.args
        and not a.keywords
        and a.func.attr in {"lower", "strip", "upper"}
        and op == "Eq"
        and type(value) in (str, bytes)
    ):
        return Predicate(key(a.func.value), a.func.attr, value)
    if op in TEXT and type(value) not in (str, bytes):
        raise Unsupported
    if op not in OPS:
        raise Unsupported
    return Predicate(key(a), op, value)


def predicate(stmt: ast.stmt) -> Predicate:
    if sum(1 for _ in ast.walk(stmt)) > 180:
        raise Unsupported
    if isinstance(stmt, ast.Assert):
        x = stmt.test
        if isinstance(x, ast.Compare) and len(x.ops) == 1:
            return comparison(x.left, type(x.ops[0]).__name__, x.comparators[0])
        if isinstance(x, ast.UnaryOp) and isinstance(x.op, ast.Not):
            return Predicate(key(x.operand), "false", None)
        if (
            isinstance(x, ast.Call)
            and isinstance(x.func, ast.Attribute)
            and x.func.attr in ("startswith", "endswith")
            and len(x.args) == 1
            and not x.keywords
        ):
            s = literal(x.args[0])
            if type(s) not in (str, bytes):
                raise Unsupported
            return Predicate(key(x.func.value), x.func.attr, s)
        return Predicate(key(x), "truth", None)
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
        c = stmt.value
        if (
            not isinstance(c.func, ast.Attribute)
            or not isinstance(c.func.value, ast.Name)
            or c.func.value.id != "self"
            or c.keywords
        ):
            raise Unsupported
        name = c.func.attr
        if len(c.args) == 2 and name in METHODS:
            return comparison(c.args[0], METHODS[name].__name__, c.args[1])
        other = {
            "assertTrue": "truth",
            "assertFalse": "false",
            "assertIsNone": "Is",
            "assertIsNotNone": "IsNot",
        }
        if name in other and len(c.args) == 1:
            return Predicate(key(c.args[0]), other[name], None)
    raise Unsupported


def pool(a: Predicate, b: Predicate) -> list[Any]:
    values: list[Any] = [
        None,
        False,
        True,
        0,
        1,
        2,
        -1,
        "",
        "x",
        "X",
        " ",
        b"",
        b"x",
        [],
        [0],
        (),
        (1,),
    ]
    for p in [a, b]:
        values.append(p.value)
        if type(p.value) in (set, list, tuple):
            values.extend(p.value)
        if type(p.value) in (str, bytes):
            s = p.value
            x = b"x" if type(s) is bytes else "x"
            space = b" " if type(s) is bytes else " "
            values.extend(
                [s + x, x + s, x + s + x, space + s + space, s.lower(), s.upper(), s[:-1]]
            )
        if type(p.value) in (float, int):
            v = p.value
            values.extend([v + 1, v - 1])
            if type(v) is float:
                values.extend([math.nextafter(v, math.inf), math.nextafter(v, -math.inf)])
    if a.op in TEXT or b.op in TEXT:
        kind = type(a.value if a.op in TEXT else b.value)
        values = [v for v in values if type(v) is kind]
        if type(a.value) is type(b.value) is kind:
            values.extend([a.value + b.value, b.value + a.value])
    return values


def direction(a: Predicate, b: Predicate) -> Fact | None:
    if a.subject != b.subject:
        return None
    both = added = removed = 0
    witness: Fact | None = None
    for x in pool(a, b):
        try:
            old = bool(OPS[a.op](x, a.value))
            new = bool(OPS[b.op](x, b.value))
        except (TypeError, ValueError, AttributeError, OverflowError):
            continue
        both += int(old and new)
        removed += int(old and not new)
        if new and not old:
            if not added:
                witness = {"type": type(x).__name__}
                if x is None or type(x) in (float, int, bool):
                    witness["value"] = x
                else:
                    witness["length"] = len(x)
            added += 1
    if not (both or added) or not (both or removed):
        return None
    relation = (
        "mixed"
        if added and removed
        else "wider"
        if added
        else "narrower"
        if removed
        else "no_difference_found"
    )
    family = "text" if (a.op in TEXT or b.op in TEXT) else "scalar"
    return {"relation": relation, "family": family, "example": witness}


def exception(node: ast.stmt) -> tuple[str, str | None]:
    if not isinstance(node, ast.With) or len(node.items) != 1:
        raise Unsupported
    c = node.items[0].context_expr
    if (
        not isinstance(c, ast.Call)
        or not c.args
        or ast.unparse(c.func)
        not in ("pytest.raises", "self.assertRaises", "self.assertRaisesRegex")
    ):
        raise Unsupported
    match = next((v.value for v in c.keywords if v.arg == "match"), None)
    if ast.unparse(c.func) == "self.assertRaisesRegex" and len(c.args) == 2:
        match = c.args[1]
    if match is None:
        return ast.unparse(c.args[0]), None
    val = literal(match)
    if type(val) is not str or not val or val in (".*", "^", "$"):
        raise Unsupported
    # Do not compile or run arbitrary regular expressions.
    return ast.unparse(c.args[0]), val


def infer(a: ast.stmt, b: ast.stmt) -> Fact | None:
    try:
        if isinstance(a, ast.With) and isinstance(b, ast.With):
            x, u = exception(a)
            y, v = exception(b)
            if x == y and (u is None) != (v is None):
                return {"relation": "wider" if v is None else "narrower", "family": "message"}
            if x != y and u == v and x in EXCEPTIONS and y in EXCEPTIONS:
                old, new = EXCEPTIONS[x], EXCEPTIONS[y]
                return {
                    "relation": "wider"
                    if issubclass(old, new)
                    else "narrower"
                    if issubclass(new, old)
                    else "mixed",
                    "family": "exception",
                }
            return None
        # Identity versus equality is conditional on reflexive, non-singleton
        # built-in values. Skip user-defined type comparisons and constants.
        if (
            isinstance(a, ast.Assert)
            and isinstance(b, ast.Assert)
            and isinstance(a.test, ast.Compare)
            and isinstance(b.test, ast.Compare)
        ):
            lhs, rhs = a.test, b.test
            if len(lhs.ops) == len(rhs.ops) == 1 and {type(lhs.ops[0]), type(rhs.ops[0])} == {
                ast.Is,
                ast.Eq,
            }:
                pair = [lhs.left, lhs.comparators[0]]
                if (
                    all(isinstance(v, (ast.Attribute, ast.Name, ast.Subscript)) for v in pair)
                    and ast.dump(lhs.left) == ast.dump(rhs.left)
                    and ast.dump(lhs.comparators[0]) == ast.dump(rhs.comparators[0])
                    and not any(
                        isinstance(v, ast.Name)
                        and v.id
                        in (
                            "int",
                            "float",
                            "str",
                            "type",
                            "bool",
                            "bytes",
                            "dict",
                            "tuple",
                            "list",
                            "object",
                        )
                        for v in pair
                    )
                ):
                    return {
                        "relation": "wider" if isinstance(lhs.ops[0], ast.Is) else "narrower",
                        "family": "identity",
                        "assumption": "reflexive_non_singleton",
                    }
        return direction(predicate(a), predicate(b))
    except (Unsupported, ValueError, OverflowError, RecursionError, TypeError):
        return None


def _checks(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.stmt]:
    return [
        s
        for s in fn.body
        if isinstance(s, (ast.Assert, ast.With))
        or isinstance(s, ast.Expr)
        and isinstance(s.value, ast.Call)
        and isinstance(s.value.func, ast.Attribute)
        and s.value.func.attr.startswith("assert")
    ]


def _residual(a: list[ast.stmt], b: list[ast.stmt]) -> list[ast.stmt]:
    remain = Counter(ast.dump(s) for s in b)
    out = []
    for node in a:
        shape = ast.dump(node)
        if remain[shape]:
            remain[shape] -= 1
        else:
            out.append(node)
    return out


def analyze(left: bytes, right: bytes) -> list[Fact]:
    """Only pair unique top-level changes inside the same named test."""
    try:
        old, new = functions(left), functions(right)
        rows = []
        for name in sorted(old.keys() & new.keys()):
            a, b = _checks(old[name]), _checks(new[name])
            if not a or not b:
                continue
            removed, added = _residual(a, b), _residual(b, a)
            if len(removed) == len(added) == 1:
                p, q = removed[0], added[0]
                row = infer(p, q)
                if row:
                    rows.append(
                        {
                            **row,
                            "test": name,
                            "previous_line": p.lineno,
                            "line": q.lineno,
                            "scope": "local_predicate",
                        }
                    )
        return rows
    except (RecursionError, SyntaxError, ValueError, Unsupported, LookupError, OverflowError):
        return []


def priority(diff: Fact, changes: list[Fact], skip: str = "") -> bool:
    """A directional review queue, preserving all original raw findings."""
    suppress = set()
    for r in changes:
        if r["family"] == skip:
            continue
        if r["relation"] == "wider":
            return True
        if r["relation"] in ("mixed", "narrower"):
            suppress.add((r.get("path", "test_case.py"), r["test"], r["previous_line"]))
    return any(
        f["severity"] == "high"
        and (
            f["rule"]
            not in {
                "assertion_removed",
                "constraint_relaxed",
                "exact_to_truth",
                "exception_broadened",
            }
            or (f["path"], f["test"], f["previous_line"]) not in suppress
        )
        for f in diff["findings"]
    )
