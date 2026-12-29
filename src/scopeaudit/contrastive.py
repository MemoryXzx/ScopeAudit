"""Plan faults from differences in the effects of ordinary operations.

The trace retains only bit sets. Edits never embed a test value or condition on
a caller, a case identifier, or a captured sample. They are still hypotheses.
"""

from __future__ import annotations

import ast
import hashlib
import warnings
from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ._effects import OPS
from .facts import Fact, dotted
from .site_faults import Hints
from .targeted import Function, body_nodes

if TYPE_CHECKING:
    from .delta import Delta

Location = tuple[str, str]
Slot = tuple[int, int]


@dataclass(frozen=True)
class Contrast:
    slots: tuple[Slot, ...]
    old_only: frozenset[tuple[int, int]]
    later: frozenset[tuple[int, int]]


def eligible(before: Fact, after: Fact) -> dict[tuple[str, Location], tuple[Slot, ...]]:
    """Keep only earlier effects with applicable, unchanged later observations."""
    if before.get("effects_limited") or after.get("effects_limited"):
        return {}
    later = {
        (p, name, slot): (ok, changed)
        for p, name, slot, ok, changed, _ in after.get("effects", ())
    }
    result: dict[tuple[str, Location], list[Slot]] = {}
    for p, name, slot, domain, _, owners in before.get("effects", ()):
        other = later.get((p, name, slot))
        if not other:
            continue
        inert = domain & other[0] & ~other[1]
        if not inert:
            continue
        for test, mask in owners.items():
            if inert & mask:
                result.setdefault((test, (p, name)), []).append((slot, inert & mask))
    return {k: tuple(v) for k, v in result.items()}


def _apply(value: str, mask: int, *, argument: bool) -> Iterator[tuple[str, str, int]]:
    """Avoid spending all slots on close variants of a single transformation."""
    offered = 0
    whitespace = False
    for idx, op in sorted(enumerate(OPS), key=lambda t: -t[1].priority):
        if not (1 << idx) & mask or (argument and op.output_only):
            continue
        space = op.name in {
            "strip",
            "leading-strip",
            "right-strip",
            "collapse-spaces",
            "line-endings",
        }
        if space and whitespace:
            continue
        whitespace |= space
        yield op.name, op.transform.replace("$", value), op.priority
        offered += 1
        if offered >= 3:
            break


def _first(fn: Function) -> ast.stmt | None:
    if not fn.body:
        return None
    i = 0
    if (
        isinstance(fn.body[0], ast.Expr)
        and isinstance(fn.body[0].value, ast.Constant)
        and isinstance(fn.body[0].value.value, str)
    ):
        i += 1
    return fn.body[i] if i < len(fn.body) else None


def _line_expr(node: ast.expr, rows: list[bytes]) -> str | None:
    if (
        node.lineno != node.end_lineno
        or not (1 <= node.lineno <= len(rows))
        or node.end_col_offset is None
    ):
        return None
    raw = rows[node.lineno - 1][node.col_offset : node.end_col_offset]
    if not 0 < len(raw) <= 768:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeError:
        return None


def _branch(node: ast.If, profile: Contrast, proof: Delta) -> bool | None:
    """Only decide single-line guards with observed, unambiguous successors."""
    line = node.lineno
    if (
        not node.body
        or node.body[0].lineno <= line
        or node.test.end_lineno != line
        or not proof.support.get(line)
        or line not in proof.diverged
    ):
        return None
    a = {v for u, v in profile.old_only if u == line and v > line}
    b = {v for u, v in profile.later if u == line and v > line}
    if len(a) != 1 or len(b) != 1:
        return None
    first = node.body[0].lineno
    # A first step into the body must differ from a step past the body.
    end = node.body[-1].end_lineno
    if not end or first not in a | b or any(v <= end for v in (a | b) - {first}):
        return None
    return first in b


def _candidates(
    fn: Function, rows: list[bytes], proof: Delta, profile: Contrast, hints: Hints
) -> Iterator[tuple[int, str, str, str, int]]:
    args = (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs)
    first = _first(fn)
    slots = dict(profile.slots)
    if first and first.lineno > fn.lineno and proof.support.get(first.lineno):
        row = rows[first.lineno - 1].decode("utf8")
        indent = rows[first.lineno - 1][: first.col_offset].decode("utf8")
        if not indent.strip() and len(row) < 1024:
            for slot, bits in profile.slots:
                if slot >= 0 or -slot > len(args):
                    continue
                name = args[-1 - slot].arg
                if name in {"self", "cls"}:
                    continue
                for op, transform, priority in _apply(name, bits, argument=True):
                    # Keep the docstring and all original body statements.
                    after = f"{indent}{name} = {transform}\n{row}"
                    yield first.lineno, "input-" + op, row, after, priority + 12
    for node in body_nodes(fn):
        if not proof.support.get(getattr(node, "lineno", 0)):
            continue
        if isinstance(node, ast.Return) and node.value is not None:
            source = _line_expr(node.value, rows)
            if source is None:
                continue
            for op, transform, priority in _apply(
                "(" + source + ")", slots.get(node.lineno, 0), argument=False
            ):
                yield node.value.lineno, "output-" + op, source, transform, priority + 28
        elif isinstance(node, ast.If):
            cond = (
                node.test.operand
                if isinstance(node.test, ast.UnaryOp) and isinstance(node.test.op, ast.Not)
                else node.test
            )
            if (
                isinstance(cond, ast.Attribute)
                and isinstance(cond.value, ast.Name)
                and cond.value.id not in {"self", "cls"}
            ) and (raw := _line_expr(cond, rows)):
                yield cond.lineno, "object-truth", raw, cond.value.id, 60
            later = _branch(node, profile, proof)
            if later is None:
                continue
            source = _line_expr(node.test, rows)
            if source:
                yield (
                    node.lineno,
                    "pin-branch",
                    source,
                    f"({later} if ({source}) else {later})",
                    87,
                )
        # A factory can lose its subclass by constructing the defining class.
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "cls"
            and args
            and args[0].arg == "cls"
            and proof.support.get(node.lineno)
            and any(dotted(d) == "classmethod" for d in fn.decorator_list)
        ):
            if hints.subclass or hints.type_check:
                yield node.lineno, "base-constructor", "cls", "__class__", 123
        elif (
            isinstance(node, ast.BoolOp)
            and len(node.values) == 2
            and isinstance(node.op, ast.Or)
        ):
            # Missing a fallback is visible at zero or another empty value.
            fallback = node.values[-1]
            if isinstance(fallback, (ast.Constant, ast.List, ast.Dict, ast.Tuple)):
                expr = _line_expr(node, rows)
                lhs = _line_expr(node.values[0], rows)
                if expr and lhs:
                    yield node.lineno, "omit-fallback", expr, "(" + lhs + ")", 77
        elif isinstance(node, ast.Call) and len(node.args) == 1 and not node.keywords:
            child = node.args[0]
            if isinstance(child, ast.Starred):
                continue
            name = dotted(node.func).rsplit(".", 1)[-1]
            if hints.type_check and name in {
                "int",
                "float",
                "str",
                "tuple",
                "list",
                "bool",
                "bytes",
                "set",
            }:
                expr = _line_expr(node, rows)
                source = _line_expr(child, rows)
                if expr and source:
                    yield node.lineno, "omit-conversion", expr, "(" + source + ")", 119
            if (
                name in {"Decimal", "Fraction"}
                and isinstance(child, ast.Call)
                and len(child.args) == 1
                and not child.keywords
                and dotted(child.func) in {"str", "repr"}
            ):
                # Removing a text round trip is a common precision regression.
                source = _line_expr(child.args[0], rows)
                expr = _line_expr(child, rows)
                if expr and source:
                    yield child.lineno, "omit-roundtrip", expr, "(" + source + ")", 116
            if (
                name == "join"
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Constant)
                and type(node.func.value.value) is str
            ) and any("\n" in text for text in hints.examples):
                sep = node.func.value
                original = _line_expr(sep, rows)
                if original is not None and sep.value in ("", "\n", " "):
                    yield (
                        sep.lineno,
                        "join-separator",
                        original,
                        repr("\n" if not sep.value else ""),
                        99,
                    )
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            for child in (node.left, node.right):
                if (
                    isinstance(child, ast.List)
                    and len(child.elts) == 1
                    and isinstance(child.elts[0], ast.Constant)
                ):
                    default = child.elts[0]
                    if type(default.value) is int and default.value in (0, 1):
                        raw = _line_expr(child, rows)
                        if raw:
                            yield (
                                child.lineno,
                                "array-default",
                                raw,
                                "[" + str(1 - default.value) + "]",
                                75,
                            )
        elif isinstance(node, ast.Dict) and 3 <= len(node.keys) <= 32:
            # A set of named integral priorities. A changed expression should
            # exercise several of its entries before we change a whole tier.
            keys = [
                k.value
                for k in node.keys
                if isinstance(k, ast.Constant) and type(k.value) is str and k.value
            ]
            values = [
                n.value
                for n in node.values
                if isinstance(n, ast.Constant)
                and type(n.value) is int
                and n.value.bit_length() < 20
            ]
            if len(keys) != len(node.keys) or len(values) != len(keys) or len(set(values)) < 3:
                continue
            if not any(sum(k in text for k in keys) >= 2 for text in hints.examples):
                continue
            extreme = max(values)
            if values.count(extreme) != 1:
                continue
            idx = values.index(extreme)
            item = node.values[idx]
            key = node.keys[idx]
            if not key or key.lineno != item.lineno or item.end_col_offset is None:
                continue
            raw = rows[key.lineno - 1][key.col_offset : item.end_col_offset].decode()
            before = rows[key.lineno - 1][key.col_offset : item.col_offset].decode()
            yield item.lineno, "priority-floor", raw, before + str(min(values)), 78


def faults(
    fn: Function,
    path: str,
    data: bytes,
    proof: Delta,
    profile: Contrast,
    hints: Hints | None = None,
) -> Iterator[tuple[Fact, int]]:
    """Use only pinned, executable rows. The replay code verifies the edit digest."""
    rows = data.split(b"\n")
    digest = hashlib.sha256(data).hexdigest()
    try:
        for line, name, before, after, weight in _candidates(
            fn, rows, proof, profile, hints or Hints()
        ):
            if not proof.support.get(line) or not before or before == after:
                continue
            row = rows[line - 1]
            if row.count(before.encode()) != 1:
                continue
            yield (
                {
                    "target": path,
                    "source_sha256": digest,
                    "operator": name,
                    "site": line,
                    "before": before,
                    "after": after,
                },
                weight,
            )
    except (UnicodeError, IndexError):
        return


def valid(content: bytes) -> bool:
    """Reject a syntactically invalid generated change without importing it."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            compile(content, "<candidate>", "exec", dont_inherit=True)
    except (SyntaxError, UnicodeError, ValueError, OverflowError, RecursionError):
        return False
    return True
