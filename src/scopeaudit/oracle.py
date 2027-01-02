"""Direction of a single edited assertion, conditional on the same observation.

Never run test expressions. Use only bounded built-in literals and a small set
of operations. The accepted domain here is a model, not a reachability claim.
"""

from __future__ import annotations

import ast
import math
import operator
from collections.abc import Container
from csv import Error as CSVError
from dataclasses import dataclass
from io import UnsupportedOperation
from json import JSONDecodeError
from pickle import PickleError, PicklingError, UnpicklingError
from typing import Any

from . import collection_rules, flow, tolerances
from .alignment import collections_in, constants, fold, member_of_container, pairs, subject
from .facts import Fact, sig
from .localinfo import CONTAINERS, Environment
from .meaning import (
    bindings,
    duration_relation,
    key_flip,
    relation,
    sequence_relation,
    timedelta_names,
    truth_form,
    truth_wrapper,
)
from .relations import symbolic, triple
from .type_evidence import Hints, mapping
from .witness import METHODS, Changes, Unsupported, functions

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
EXCEPTIONS: dict[str, type[BaseException]] = {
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


# Built-in exception relationships for a bounded list of standard modules.
EXCEPTIONS.update(
    {
        "pickle.PickleError": PickleError,
        "pickle.PicklingError": PicklingError,
        "pickle.UnpicklingError": UnpicklingError,
        "json.JSONDecodeError": JSONDecodeError,
        "io.UnsupportedOperation": UnsupportedOperation,
        "csv.Error": CSVError,
    }
)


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
    if not isinstance(expr, (ast.Name, ast.Subscript, ast.Call, ast.Attribute, ast.BinOp)):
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
    detail: Fact = {"relation": relation, "family": family, "example": witness}
    symbols = {"Lt": "<", "LtE": "<=", "Eq": "==", "NotEq": "!=", "Gt": ">", "GtE": ">="}
    if relation == "wider" and all(
        p.op in symbols and type(p.value) in (int, float) and abs(p.value) <= 10**9
        for p in (a, b)
    ):
        detail["bounds"] = [f"{symbols[p.op]} {p.value}" for p in (a, b)]
    return detail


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
    if any(kw.arg not in {"match", "msg"} for kw in c.keywords):
        raise Unsupported
    match = next((v.value for v in c.keywords if v.arg == "match"), None)
    if ast.unparse(c.func) == "self.assertRaisesRegex" and len(c.args) == 2:
        match = c.args[1]
    if match is None or isinstance(match, ast.Constant) and match.value is None:
        return ast.unparse(c.args[0]), None
    val = literal(match)
    if type(val) is not str or not val or val in (".*", "^", "$"):
        raise Unsupported
    # Do not compile or run arbitrary regular expressions.
    return ast.unparse(c.args[0]), val


def exception_types(node: ast.With) -> tuple[type[BaseException], ...]:
    c = node.items[0].context_expr
    if not isinstance(c, ast.Call) or not c.args:
        raise Unsupported
    arg = c.args[0]
    elems = arg.elts if isinstance(arg, ast.Tuple) else [arg]
    keys = [ast.unparse(t).removeprefix("builtins.") for t in elems]
    if not keys or len(keys) > 16 or not all(k in EXCEPTIONS for k in keys):
        raise Unsupported
    return tuple(EXCEPTIONS[k] for k in keys)


def boolean_clause(a: ast.stmt, b: ast.stmt) -> Fact | None:
    """Detect a pure trailing alternative, or the loss of a conjunct.

    Preserve evaluation order. Restrict to independent operands so a redundant
    comparison on the same variable is never treated as a new outcome here.
    """
    if not (isinstance(a, ast.Assert) and isinstance(b, ast.Assert)):
        return None
    for early, late, trend in ((a.test, b.test, "wider"), (b.test, a.test, "narrower")):
        for whole, part, kind in ((late, early, ast.Or), (early, late, ast.And)):
            if not (isinstance(whole, ast.BoolOp) and isinstance(whole.op, kind)):
                continue
            prefix = (
                part.values
                if isinstance(part, ast.BoolOp) and isinstance(part.op, kind)
                else [part]
            )
            if len(prefix) >= len(whole.values) or any(
                sig(lhs) != sig(rhs) for lhs, rhs in zip(prefix, whole.values, strict=False)
            ):
                continue
            seen: set[str] = set()
            for expr in whole.values:
                names = {n.id for n in ast.walk(expr) if isinstance(n, ast.Name)}
                if (
                    not names
                    or names & seen
                    or any(
                        isinstance(
                            n,
                            (ast.Call, ast.NamedExpr, ast.Lambda, ast.Await, ast.comprehension),
                        )
                        for n in ast.walk(expr)
                    )
                ):
                    break
                seen.update(names)
            else:
                return {
                    "family": "boolean_clause",
                    "relation": trend,
                    "assumption": "independent_boolean_operands",
                }
    return None


def infer(
    a: ast.stmt,
    b: ast.stmt,
    *,
    bound: frozenset[str] = frozenset(),
    clock_names: set[str] | None = None,
    known_bool: frozenset[str] = frozenset(),
    approx: tuple[Container[str], Container[str]] = (tolerances.DEFAULT, tolerances.DEFAULT),
) -> Fact | None:
    try:
        if row := boolean_clause(a, b):
            return row
        sequence = sequence_relation(a, b, bound)
        if sequence:
            return sequence
        a, b = truth_wrapper(a, bound), truth_wrapper(b, bound)
        if key_flip(a, b):
            return {
                "family": "key_presence",
                "relation": "mixed",
                "assumption": "mapping_lookup",
            }
        lhs, rhs = truth_form(a, bound, known_bool), truth_form(b, bound, known_bool)
        if lhs and rhs and lhs[0] == rhs[0]:
            return {
                "family": "boolean",
                "relation": "no_difference_found" if lhs == rhs else "mixed",
                "assumption": "local_boolean" if known_bool else "builtin_boolean",
            }
        raw_a, raw_b = triple(a), triple(b)
        for count_check, truth in ((raw_a, b), (raw_b, a)):
            if count_check and isinstance(truth, ast.Assert):
                op, count, minimum = count_check
                if (
                    op == "Gt"
                    and isinstance(minimum, ast.Constant)
                    and type(minimum.value) is int
                    and minimum.value == 0
                    and isinstance(count, ast.Attribute)
                    and count.attr in {"call_count", "await_count"}
                    and sig(count) == sig(truth.test)
                ):
                    return {
                        "relation": "no_difference_found",
                        "family": "mock_count",
                        "assumption": "nonnegative_count",
                    }
        if raw_a and raw_b:
            row = (
                tolerances.compare(raw_a, raw_b, *approx)
                or duration_relation(raw_a, raw_b, clock_names or set())
                or relation(raw_a, raw_b, bound)
            )
            if row:
                return row
        if isinstance(a, ast.With) and isinstance(b, ast.With):
            x, u = exception(a)
            y, v = exception(b)
            if x == y and (u is None) != (v is None):
                return {"relation": "wider" if v is None else "narrower", "family": "message"}
            if x == y and u and v and u != v:
                # A plain search shortened at either end or one dropped trailing
                # wildcard. No compilation or execution of untrusted patterns.
                for longer, shorter, trend in ((u, v, "wider"), (v, u, "narrower")):
                    if (
                        shorter in longer
                        and not any(k in longer for k in "\\^$*+?{}[]|()")
                        and (
                            "." not in longer or longer == shorter + "." and "." not in shorter
                        )
                    ):
                        return {
                            "relation": trend,
                            "family": "message",
                            "assumption": "plain_regex_search",
                        }
            if x != y and u == v:
                old_types, new_types = exception_types(a), exception_types(b)
                accepts_old = all(issubclass(c, new_types) for c in old_types)
                accepts_new = all(issubclass(c, old_types) for c in new_types)
                if accepts_old and accepts_new:
                    return {"relation": "no_difference_found", "family": "exception"}
                return {
                    "relation": "wider"
                    if accepts_old
                    else "narrower"
                    if accepts_new
                    else "mixed",
                    "family": "exception",
                }
            return None
        try:
            result = direction(predicate(a), predicate(b))
            if result:
                return result
        except Unsupported:
            pass
        return symbolic(a, b)
    except (Unsupported, ValueError, OverflowError, RecursionError, TypeError):
        return None


def analyze(
    left: bytes,
    right: bytes,
    *,
    changes: Changes | None = None,
    updated_helpers: list[str] | None = None,
) -> list[Fact]:
    """Align checks within their branch and test, keeping both source locations."""
    try:
        if changes:
            tree_a, tree_b, old, new, bound = (
                changes.a,
                changes.b,
                changes.old,
                changes.new,
                changes.bound,
            )
        else:
            from .assertions import normalize

            tree_a, tree_b = normalize(ast.parse(left)), normalize(ast.parse(right))
            old, new = functions(tree_a), functions(tree_b)
            bound = bindings(tree_a) | bindings(tree_b)
        hints_a, hints_b = Hints(tree_a), Hints(tree_b)
        old_values, new_values = constants(tree_a), constants(tree_b)
        clocks = timedelta_names(tree_a) & timedelta_names(tree_b)
        approx = (tolerances.names(tree_a, bound), tolerances.names(tree_b, bound))
        rows = []
        ha, hb = flow.helpers(tree_a, bound), flow.helpers(tree_b, bound)
        helpers_changed = sorted(
            n for n in ha.keys() & hb.keys() if ha[n].digest != hb[n].digest
        )
        if updated_helpers is not None:
            updated_helpers.extend(helpers_changed)
        candidates = (
            changes.names
            if changes and not helpers_changed
            else sorted(old.keys() & new.keys())
        )
        directly = set(changes.names) if changes else set()
        for name in candidates:
            x, y = old[name], new[name]
            changed = name in directly if changes else ast.dump(x) != ast.dump(y)
            if not changed and not helpers_changed:
                continue
            first, last = Environment(x, bound, hints_a), Environment(y, bound, hints_b)
            if ha and hb:
                for call in flow.calls(x, y, ha, hb):
                    detail = infer(call.left, call.right, bound=bound, clock_names=clocks)
                    if (
                        detail
                        and detail["family"] == "text"
                        and (
                            member_of_container(
                                call.left, set(first.typed(CONTAINERS, call.before))
                            )
                            or member_of_container(
                                call.right, set(last.typed(CONTAINERS, call.after))
                            )
                        )
                    ):
                        continue
                    if detail:
                        rows.append(
                            {
                                **detail,
                                "test": name,
                                "previous_line": call.left.lineno,
                                "line": call.right.lineno,
                                "scope": "local_helper",
                                "helper": call.helper,
                                "evidence": [sig(call.left), sig(call.right)],
                                "call_line": call.after,
                                "previous_call_line": call.before,
                                "definition_changed": call.changed_definition,
                            }
                        )
            if not changed:
                continue
            container_a, container_b = collections_in(x), collections_in(y)
            aligned = list(pairs(x, y))
            aligned.extend((u, v, True) for u, v in flow.unchanged_checks(x, y, first, last))
            for p, q, balanced in aligned:
                if sum(1 for _ in ast.walk(p)) > 280 or sum(1 for _ in ast.walk(q)) > 280:
                    continue
                typed = first.typed(frozenset({"bool"}), p.lineno) & last.typed(
                    frozenset({"bool"}), q.lineno
                )
                lvalue, rvalue = subject(p), subject(q)
                if lvalue and rvalue and sig(lvalue) == sig(rvalue):
                    kind = first.kind(lvalue, p.lineno)
                    if kind and kind == last.kind(rvalue, q.lineno):
                        if kind == "bool":
                            typed = typed | frozenset({"@" + ast.dump(lvalue)})
                        if (
                            kind == "match_or_none"
                            and isinstance(p, ast.Assert)
                            and isinstance(q, ast.Assert)
                        ):

                            def match_truth(s: ast.Assert, expr: ast.expr = lvalue) -> bool:
                                e = s.test
                                return (
                                    sig(e) == sig(expr)
                                    or isinstance(e, ast.Compare)
                                    and len(e.ops) == 1
                                    and isinstance(e.ops[0], ast.IsNot)
                                    and isinstance(e.comparators[0], ast.Constant)
                                    and e.comparators[0].value is None
                                )

                            if match_truth(p) and match_truth(q):
                                continue
                row = (
                    mapping(p, q)
                    or collection_rules.compare(p, q, first, last)
                    or infer(
                        p, q, bound=bound, clock_names=clocks, known_bool=typed, approx=approx
                    )
                )
                if (
                    row is None
                    or row["relation"] == "no_difference_found"
                    and row["family"] != "boolean"
                ):
                    u, ta = flow.aliases(p, first)
                    v, tb = flow.aliases(q, last)
                    if (ta or tb) and sig(u) != sig(v):
                        trace_row = infer(
                            fold(u, {}), fold(v, {}), bound=bound, clock_names=clocks
                        )
                        if trace_row:
                            row = {
                                **trace_row,
                                "origin": "local_assignment",
                                "hops": max(len(ta), len(tb)),
                                "evidence": [sig(u), sig(v)],
                            }
                if row is None:
                    row = infer(
                        fold(p, old_values), fold(q, new_values), bound=bound, approx=approx
                    )
                    if row:
                        row["assumption"] = (
                            "single_module_number"
                            if any(
                                isinstance(t, ast.Name) and t.id in names
                                for node, names in ((p, old_values), (q, new_values))
                                for t in ast.walk(node)
                            )
                            else "constant_arithmetic"
                        )
                container_a.update(first.typed(CONTAINERS, p.lineno))
                container_b.update(last.typed(CONTAINERS, q.lineno))
                if (
                    row
                    and row["family"] == "text"
                    and (
                        member_of_container(p, container_a)
                        or member_of_container(q, container_b)
                    )
                ):
                    # Difference of member keys in a known container is not
                    # evidence of a broader substring search.
                    if member_of_container(p, container_a) and member_of_container(
                        q, container_b
                    ):
                        row = {"relation": "mixed", "family": "membership"}
                    else:
                        continue
                if (
                    row
                    and "origin" not in row
                    and any(vars(stmt).get("_scopeaudit_folded") for stmt in (p, q))
                ):
                    row = {
                        **row,
                        "origin": "local_assignment",
                        "hops": 1,
                        "evidence": [sig(p), sig(q)],
                    }
                # A unique anchor can expose relaxation amid extra additions,
                # but in that case never use a mixed result to suppress a raw alert.
                if row and (
                    balanced or row["relation"] == "wider" or row["family"] == "key_presence"
                ):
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


def raw_priority(rule: str, suppressed: bool) -> bool:
    return not suppressed or rule not in {
        "assertion_removed",
        "constraint_relaxed",
        "exact_to_truth",
        "exception_broadened",
    }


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
        and raw_priority(f["rule"], (f["path"], f["test"], f["previous_line"]) in suppress)
        for f in diff["findings"]
    )
