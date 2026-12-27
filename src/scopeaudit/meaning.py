"""Small, explicitly conditional relations for changes to one observation.

No import, evaluation, regular expression execution or test discovery happens here.
"""

from __future__ import annotations

import ast
import math
from dataclasses import dataclass
from typing import Any

BOOLEAN_CALLS = frozenset(
    {"hasattr", "isinstance", "issubclass", "callable", "any", "all", "bool"}
)
ALIASES = {
    "assert_": "assertTrue",
    "failUnless": "assertTrue",
    "failIf": "assertFalse",
    "assertEquals": "assertEqual",
    "assertNotEquals": "assertNotEqual",
    "failUnlessEqual": "assertEqual",
    "failIfEqual": "assertNotEqual",
    "assertRegexpMatches": "assertRegex",
    "assertNotRegexpMatches": "assertNotRegex",
}


def bindings(tree: ast.Module) -> frozenset[str]:
    """Conservatively disable an optimization if its name could have been rebound."""
    found: set[str] = set()
    for item in ast.walk(tree):
        if isinstance(item, ast.Name) and isinstance(item.ctx, (ast.Store, ast.Del)):
            found.add(item.id)
        elif isinstance(item, ast.arg):
            found.add(item.arg)
        elif isinstance(item, ast.alias):
            if item.name == "*":
                found.update(BOOLEAN_CALLS)
                # Module star imports cannot rebind an attribute on self.
            found.add(item.asname or item.name.partition(".")[0])
        elif (
            isinstance(item, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            or isinstance(item, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar))
            and item.name
        ):
            found.add(str(item.name))
        elif isinstance(item, ast.MatchMapping) and item.rest:
            found.add(item.rest)
        elif (
            isinstance(item, ast.Attribute)
            and isinstance(item.ctx, (ast.Store, ast.Del))
            and (item.attr in ALIASES or item.attr in BOOLEAN_CALLS)
        ):
            found.add(item.attr)
    return frozenset(found)


def boolean(node: ast.expr, bound: frozenset[str]) -> bool:
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
        return False
    name = node.func.id
    if (
        name not in BOOLEAN_CALLS
        or name in bound
        or node.keywords
        or any(isinstance(x, ast.Starred) for x in node.args)
    ):
        return False
    return len(node.args) == (2 if name in {"isinstance", "issubclass", "hasattr"} else 1)


def truth_form(
    stmt: ast.stmt, bound: frozenset[str], known: frozenset[str] = frozenset()
) -> tuple[str, bool] | None:
    def certain(x: ast.expr) -> bool:
        return (
            boolean(x, bound)
            or (isinstance(x, ast.Name) and x.id in known)
            or (bool(known) and "@" + ast.dump(x) in known)
        )

    if isinstance(stmt, ast.Assert):
        e = stmt.test
        if (
            isinstance(e, ast.Compare)
            and len(e.ops) == 1
            and isinstance(e.ops[0], (ast.Eq, ast.Is, ast.IsNot, ast.NotEq))
        ):
            left, right = e.left, e.comparators[0]
            if isinstance(left, ast.Constant):
                left, right = right, left
            if certain(left) and isinstance(right, ast.Constant) and type(right.value) is bool:
                return ast.dump(left), bool(right.value) != isinstance(
                    e.ops[0], (ast.NotEq, ast.IsNot)
                )
        if isinstance(e, ast.UnaryOp) and isinstance(e.op, ast.Not) and certain(e.operand):
            return ast.dump(e.operand), False
        if certain(e):
            return ast.dump(e), True
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
        c = stmt.value
        if (
            isinstance(c.func, ast.Attribute)
            and isinstance(c.func.value, ast.Name)
            and c.func.value.id == "self"
            and c.args
            and certain(c.args[0])
        ):
            name = c.func.attr
            if name in ("assertTrue", "assertFalse"):
                return ast.dump(c.args[0]), name == "assertTrue"
            if (
                name in ("assertEqual", "assertIs")
                and len(c.args) > 1
                and isinstance(c.args[1], ast.Constant)
                and type(c.args[1].value) is bool
            ):
                return ast.dump(c.args[0]), bool(c.args[1].value)
    return None


def key_access(expr: ast.expr) -> tuple[ast.expr, ast.expr, bool] | None:
    """Positive direct lookup vs explicit absence of the very same literal key."""
    if isinstance(expr, ast.Compare) and len(expr.ops) == 1:
        if (
            isinstance(expr.ops[0], ast.NotIn)
            and isinstance(expr.left, ast.Constant)
            and isinstance(expr.left.value, (str, bytes))
        ):
            return expr.comparators[0], expr.left, False
        expr = expr.left
    if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute):
        expr = expr.func.value
    if (
        isinstance(expr, ast.Subscript)
        and isinstance(expr.slice, ast.Constant)
        and isinstance(expr.slice.value, (str, bytes))
    ):
        return expr.value, expr.slice, True
    return None


def key_flip(a: ast.stmt, b: ast.stmt) -> bool:
    if not isinstance(a, ast.Assert) or not isinstance(b, ast.Assert):
        return False
    x, y = key_access(a.test), key_access(b.test)
    return bool(
        x
        and y
        and x[2] != y[2]
        and ast.dump(x[0]) == ast.dump(y[0])
        and ast.dump(x[1]) == ast.dump(y[1])
    )


def _scalar(x: ast.expr) -> int | float | None:
    if isinstance(x, ast.UnaryOp) and isinstance(x.op, (ast.UAdd, ast.USub)):
        n = _scalar(x.operand)
        if n is not None:
            return -n if isinstance(x.op, ast.USub) else n
    if (
        isinstance(x, ast.Constant)
        and isinstance(x.value, (int, float))
        and not isinstance(x.value, bool)
        and abs(x.value) <= 10**9
        and math.isfinite(x.value)
    ):
        return x.value
    return None


@dataclass(frozen=True)
class Term:
    expr: str
    offset: int | float
    integer: bool


def _offset(node: ast.expr, bound: frozenset[str]) -> Term | None:
    # Keep one opaque dynamic term. Do not cancel or reorder multiple calls.
    value: int | float = 0
    for _ in range(6):
        if not isinstance(node, ast.BinOp) or not isinstance(node.op, (ast.Sub, ast.Add)):
            break
        right = _scalar(node.right)
        if right is not None:
            value += -right if isinstance(node.op, ast.Sub) else right
            node = node.left
            continue
        left = _scalar(node.left)
        if left is None or not isinstance(node.op, ast.Add):
            break
        value += left
        node = node.right
    if not isinstance(node, (ast.Call, ast.Name, ast.Attribute, ast.Subscript)):
        return None
    if boolean(node, bound):
        return None
    integer = (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "len"
        and "len" not in bound
    )
    return Term(ast.dump(node), value, integer and isinstance(value, int))


Triple = tuple[str, ast.expr, ast.expr]
Result = dict[str, Any]


def offset_relation(a: Triple, b: Triple, bound: frozenset[str]) -> Result | None:
    """Compare x + i < y + j by comparing the two j - i bounds."""

    def normalize(t: Triple) -> tuple[Term, Term, bool] | None:
        op, x, y = t
        if op not in {"Lt", "LtE", "Gt", "GtE"}:
            return None
        if op in ("Gt", "GtE"):
            x, y = y, x
        left, right = _offset(x, bound), _offset(y, bound)
        if left is None or right is None or left.expr == right.expr:
            return None
        return left, right, op in ("LtE", "GtE")

    # An exact change in a counter can be relaxed to a one-sided bound.
    # Compare offsets only for the same two observations, under the additive
    # domain assumption already used by this pass.
    for eq, limit, direction in ((a, b, "wider"), (b, a, "narrower")):
        condition = normalize(limit)
        if eq[0] != "Eq" or condition is None:
            continue
        left, right, inclusive = condition
        for x0, y0 in ((eq[1], eq[2]), (eq[2], eq[1])):
            x1, y1 = _offset(x0, bound), _offset(y0, bound)
            if not x1 or not y1 or (x1.expr, y1.expr) != (left.expr, right.expr):
                continue
            delta = y1.offset - x1.offset
            upper = right.offset - left.offset
            if delta == upper == 0:
                continue
            if delta < upper or delta == upper and inclusive:
                return {
                    "relation": direction,
                    "family": "offset_equality",
                    "assumption": "ordered_additive_domain",
                    "exact_difference": delta,
                    "upper_bound": upper,
                    "inclusive": inclusive,
                }
    before, after = normalize(a), normalize(b)
    if not before or not after:
        return None
    x, y, i = before
    u, v, j = after
    if (x.expr, y.expr) != (u.expr, v.expr):
        return None
    old, new = y.offset - x.offset, v.offset - u.offset
    integer = x.integer and y.integer and u.integer and v.integer
    if integer and i != j:
        old -= int(not i)
        new -= int(not j)
    elif i != j:
        # An unknown discrete domain can make adjacent thresholds equivalent.
        return None
    if old == new:
        return {"relation": "no_difference_found", "family": "offset"}
    return {
        "relation": "wider" if new > old else "narrower",
        "family": "offset",
        "assumption": "integer_lengths" if integer else "ordered_additive_domain",
        "old_bound": old,
        "new_bound": new,
        "inclusive": (integer and i != j) or i,
    }


def _normalizes(node: ast.expr, subject: ast.expr, needle: str | bytes) -> bool:
    space = b" " if isinstance(needle, bytes) else " "
    if not (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "join"
        and isinstance(node.func.value, ast.Constant)
        and node.func.value.value == space
        and len(node.args) == 1
        and not node.keywords
    ):
        return False
    source = node.args[0]
    return (
        isinstance(source, ast.Call)
        and isinstance(source.func, ast.Attribute)
        and source.func.attr == "split"
        and not source.args
        and not source.keywords
        and ast.dump(source.func.value) == ast.dump(subject)
    )


def _word_relation(a: Triple, b: Triple) -> Result | None:
    op, needle, subject = a
    mode, updated, rewrite = b
    if op != mode or op not in ("In", "NotIn", "Eq"):
        return None
    if op == "Eq":
        if isinstance(subject, ast.Constant):
            needle, subject = subject, needle
        if isinstance(rewrite, ast.Constant):
            updated, rewrite = rewrite, updated
    if not (
        isinstance(needle, ast.Constant)
        and isinstance(needle.value, (str, bytes))
        and 0 < len(needle.value) <= 512
        and ast.dump(needle) == ast.dump(updated)
        and _normalizes(rewrite, subject, needle.value)
    ):
        return None
    term = needle.value
    if isinstance(term, str):
        canonical = term == " ".join(term.split())
        multi = " " in term
    else:
        canonical = term == b" ".join(term.split())
        multi = b" " in term
    if not canonical:
        return None
    kind = (
        "no_difference_found"
        if not multi and op != "Eq"
        else "narrower"
        if op == "NotIn"
        else "wider"
    )
    return {"relation": kind, "family": "whitespace", "assumption": "standard_text_split_join"}


def _affix(a: Triple, b: Triple) -> Result | None:
    op, x, y = a
    new, u, v = b
    if op != "Eq" or new not in ("In", "startswith", "endswith"):
        return None
    subj, part = (v, u) if new == "In" else (u, v)
    if (
        not isinstance(part, ast.Constant)
        or not isinstance(part.value, (str, bytes))
        or not part.value
    ):
        return None
    if ast.dump(subj) == ast.dump(y):
        x, y = y, x
    if (
        ast.dump(subj) != ast.dump(x)
        or not isinstance(y, ast.BinOp)
        or not isinstance(y.op, ast.Add)
    ):
        return None
    if ast.dump(y.left) == ast.dump(part) and new != "endswith":
        other = y.right
    elif ast.dump(y.right) == ast.dump(part) and new != "startswith":
        other = y.left
    else:
        return None
    if not (
        isinstance(other, ast.Constant)
        and type(other.value) is type(part.value)
        or isinstance(other, ast.Attribute)
        and other.attr == "linesep"
        and isinstance(other.value, ast.Name)
        and other.value.id == "os"
        and type(part.value) is str
    ):
        return None
    return {"relation": "wider", "family": "text_affix", "assumption": "text_concatenation"}


def relation(a: Triple, b: Triple, bound: frozenset[str]) -> Result | None:
    row = offset_relation(a, b, bound)
    if row:
        return row
    for left, right, reverse in ((a, b, False), (b, a, True)):
        row = _word_relation(left, right) or _affix(left, right)
        if row:
            if reverse:
                row["relation"] = {"wider": "narrower", "narrower": "wider"}.get(
                    row["relation"], row["relation"]
                )
            return row
    return None


def truth_wrapper(stmt: ast.stmt, bound: frozenset[str]) -> ast.stmt:
    """Re-use the assertion model for unittest's unary wrappers."""
    if not isinstance(stmt, ast.Expr) or not isinstance(stmt.value, ast.Call):
        return stmt
    call = stmt.value
    if not (
        isinstance(call.func, ast.Attribute)
        and isinstance(call.func.value, ast.Name)
        and call.func.value.id == "self"
        and call.func.attr not in bound
        and len(call.args) in (1, 2)
        and all(k.arg == "msg" for k in call.keywords)
    ):
        return stmt
    name = ALIASES.get(call.func.attr, call.func.attr)
    if name == "assertTrue":
        return ast.Assert(test=call.args[0], msg=None)
    if name == "assertFalse":
        return ast.Assert(test=ast.UnaryOp(op=ast.Not(), operand=call.args[0]), msg=None)
    return stmt


def sequence_relation(a: ast.stmt, b: ast.stmt, bound: frozenset[str]) -> Result | None:
    """Dropping order permits permutations with the same element counts."""
    if not (
        isinstance(a, ast.Expr)
        and isinstance(b, ast.Expr)
        and isinstance(a.value, ast.Call)
        and isinstance(b.value, ast.Call)
    ):
        return None
    x, y = a.value, b.value
    kinds = []
    for c in (x, y):
        if not (
            isinstance(c.func, ast.Attribute)
            and isinstance(c.func.value, ast.Name)
            and c.func.value.id == "self"
            and c.func.attr not in bound
            and len(c.args) == 2
            and not c.keywords
        ):
            return None
        kinds.append(c.func.attr)
    ordered = {"assertSequenceEqual", "assertListEqual", "assertTupleEqual", "assertEqual"}
    if kinds[0] in ordered and kinds[1] == "assertCountEqual":
        state = "wider"
    elif kinds[1] in ordered and kinds[0] == "assertCountEqual":
        state = "narrower"
    else:
        return None
    if not all(ast.dump(i) == ast.dump(j) for i, j in zip(x.args, y.args, strict=True)):
        return None
    expected = x.args[1]
    if (
        not isinstance(expected, (ast.Tuple, ast.List))
        or len(expected.elts) < 2
        or any(isinstance(e, ast.Starred) for e in expected.elts)
    ):
        return None
    if len({ast.dump(e) for e in expected.elts}) < 2:
        return None
    if (
        all(isinstance(e, ast.Constant) for e in expected.elts)
        and len({e.value for e in expected.elts if isinstance(e, ast.Constant)}) < 2
    ):
        return None
    return {
        "relation": state,
        "family": "sequence_order",
        "assumption": "sequence_with_distinct_elements",
    }


def timedelta_names(tree: ast.Module) -> set[str]:
    """Resolve only unambiguous, direct stdlib imports. Never call the constructor."""
    imports: dict[str, str] = {}
    for s in tree.body:
        if isinstance(s, ast.ImportFrom) and s.module == "datetime" and not s.level:
            for a in s.names:
                if a.name == "timedelta":
                    k = a.asname or a.name
                    imports[k] = k
        if isinstance(s, ast.Import):
            for a in s.names:
                if a.name == "datetime":
                    k = a.asname or a.name
                    imports[k] = k + ".timedelta"
    if not imports:
        return set()
    occurrences: dict[str, int] = {}
    for n in ast.walk(tree):
        name = None
        if isinstance(n, ast.alias):
            if n.name == "*":
                return set()
            name = n.asname or n.name.partition(".")[0]
        elif isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            name = n.id
        elif isinstance(n, ast.arg):
            name = n.arg
        elif isinstance(
            n,
            (
                ast.FunctionDef,
                ast.AsyncFunctionDef,
                ast.ClassDef,
                ast.MatchAs,
                ast.MatchStar,
                ast.ExceptHandler,
            ),
        ):
            name = n.name
        elif isinstance(n, ast.MatchMapping):
            name = n.rest
        elif (
            isinstance(n, ast.Attribute)
            and n.attr == "timedelta"
            and isinstance(n.ctx, (ast.Store, ast.Del))
        ):
            return set()
        if name in imports:
            occurrences[name] = occurrences.get(name, 0) + 1
    return {v for k, v in imports.items() if occurrences.get(k) == 1}


_UNITS = {
    "days": 86_400_000_000,
    "seconds": 1_000_000,
    "microseconds": 1,
    "milliseconds": 1000,
    "minutes": 60_000_000,
    "hours": 3_600_000_000,
    "weeks": 604_800_000_000,
}


def _duration(n: ast.expr, names: set[str]) -> int | None:
    if (
        not isinstance(n, ast.Call)
        or len(n.args) > len(_UNITS)
        or ast.unparse(n.func) not in names
    ):
        return None
    args = dict(zip(list(_UNITS)[: len(n.args)], n.args, strict=True))
    for k in n.keywords:
        if k.arg not in _UNITS or k.arg in args:
            return None
        args[k.arg] = k.value
    total = 0
    for name, expr in args.items():
        num = _scalar(expr)
        if type(num) is not int:
            return None
        total += num * _UNITS[name]
    return (
        total
        if -999_999_999 * _UNITS["days"] <= total < 1_000_000_000 * _UNITS["days"]
        else None
    )


def duration_relation(a: Triple, b: Triple, names: set[str]) -> Result | None:
    op, x, y = a
    mode, u, v = b
    if (
        not names
        or op != mode
        or op not in {"Lt", "Gt", "LtE", "GtE"}
        or ast.dump(x) != ast.dump(u)
    ):
        return None
    left, right = _duration(y, names), _duration(v, names)
    if left is None or right is None or left == right:
        return None
    return {
        "relation": "wider" if (right > left) == op.startswith("Lt") else "narrower",
        "family": "duration",
        "assumption": "stdlib_timedelta",
        "before_us": left,
        "after_us": right,
    }
