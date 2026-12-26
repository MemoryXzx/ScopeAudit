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
                found.update(ALIASES)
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


def truth_form(stmt: ast.stmt, bound: frozenset[str]) -> tuple[str, bool] | None:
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
            if (
                boolean(left, bound)
                and isinstance(right, ast.Constant)
                and type(right.value) is bool
            ):
                return ast.dump(left), bool(right.value) != isinstance(
                    e.ops[0], (ast.NotEq, ast.IsNot)
                )
        if (
            isinstance(e, ast.UnaryOp)
            and isinstance(e.op, ast.Not)
            and boolean(e.operand, bound)
        ):
            return ast.dump(e.operand), False
        if boolean(e, bound):
            return ast.dump(e), True
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
        c = stmt.value
        if (
            isinstance(c.func, ast.Attribute)
            and isinstance(c.func.value, ast.Name)
            and c.func.value.id == "self"
            and c.args
            and boolean(c.args[0], bound)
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
