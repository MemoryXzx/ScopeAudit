"""Allocate a small fault budget by differential evidence and distinct effects."""

from __future__ import annotations

import ast
import hashlib
from collections import defaultdict
from collections.abc import Iterator
from typing import TYPE_CHECKING

from .contrastive import _apply
from .facts import Fact
from .slicing import Footprint
from .targeted import Function, body_nodes

if TYPE_CHECKING:
    from .planner import Choice

Point = tuple[int, int, int, int]
Location = tuple[str, str]


def changes(left: Fact, right: Fact) -> dict[tuple[str, Location], list[Point]]:
    if left.get("local_limit") or right.get("local_limit"):
        return {}
    after = {
        (p, f, line, a, b): (valid, change)
        for p, f, line, a, b, valid, change, _ in right.get("local_effects", ())
    }
    result: dict[tuple[str, Location], list[Point]] = defaultdict(list)
    for p, f, line, a, b, valid, _, owners in left.get("local_effects", ()):
        domain, effect = after.get((p, f, line, a, b), (0, 0))
        mask = valid & domain & ~effect
        if not mask:
            continue
        for key, old in owners.items():
            if old & mask:
                result[key, (p, f)].append((line, a, b, old & mask))
    return result


_MUTATORS = frozenset(
    [
        "append",
        "extend",
        "insert",
        "remove",
        "clear",
        "pop",
        "popitem",
        "setdefault",
        "update",
        "sort",
        "reverse",
        "add",
        "discard",
        "difference_update",
        "symmetric_difference_update",
        "intersection_update",
        "popleft",
        "appendleft",
        "extendleft",
        "rotate",
        "push",
        "put",
        "get_nowait",
        "write",
        "writelines",
        "read",
        "readinto",
        "readline",
        "seek",
        "truncate",
        "close",
        "send",
        "throw",
    ]
)


def stateful_reads(fn: Function) -> set[ast.AST]:
    # Replacing a receiver with a transformed copy can leave a loop's
    # original progress variable untouched. Never mutate that use site.
    blocked: set[ast.AST] = set()
    for n in body_nodes(fn):
        obj = None
        if isinstance(n, ast.Call):
            if isinstance(n.func, ast.Attribute) and n.func.attr in _MUTATORS:
                obj = n.func.value
            elif n.args and (
                (
                    isinstance(n.func, ast.Name)
                    and n.func.id in {"next", "anext", "heappop", "heappush", "shuffle"}
                )
                or isinstance(n.func, ast.Attribute)
                and n.func.attr in {"heappop", "heappush", "shuffle"}
            ):
                obj = n.args[0]
        elif isinstance(n, (ast.Attribute, ast.Subscript)) and isinstance(
            n.ctx, (ast.Store, ast.Del)
        ):
            obj = n.value
        if obj is not None:
            blocked.update(ast.walk(obj))
    return blocked


def probes(
    fn: Function, path: str, body: bytes, points: list[Point], flow: Footprint
) -> Iterator[tuple[Fact, int]]:
    """Only wrap a unique name read at the exact observed UTF-8 span."""
    if not points:
        return
    blocked = stateful_reads(fn)
    names = {
        (n.lineno, n.col_offset, n.end_col_offset): n.id
        for n in body_nodes(fn)
        if n not in blocked
        and isinstance(n, ast.Name)
        and isinstance(n.ctx, ast.Load)
        and n.lineno == n.end_lineno
    }
    rows = body.split(b"\n")
    digest = hashlib.sha256(body).hexdigest()
    seen: set[tuple[str, str]] = set()
    for line, a, b, bits in sorted(
        points, key=lambda t: (-flow.score(t[0], t[1] + 1)[0], t[:3])
    )[:40]:
        name = names.get((line, a, b))
        if not name or not 1 <= line <= len(rows):
            continue
        row = rows[line - 1]
        if row[a:b] != name.encode() or len(row) > 1300:
            continue
        # Anchor the complete physical line to distinguish repeated names.
        try:
            before = row.decode("utf8")
        except UnicodeError:
            continue
        for op, transform, priority in _apply(name, bits, argument=True):
            if (name, op) in seen:
                continue
            seen.add((name, op))
            replacement = (row[:a] + b"(" + transform.encode() + b")" + row[b:]).decode("utf8")
            yield (
                {
                    "target": path,
                    "operator": "local-" + op,
                    "site": line,
                    "source_sha256": digest,
                    "before": before,
                    "after": replacement,
                },
                priority + 14,
            )
            if len(seen) >= 12:
                return


def category(operator: str) -> str:
    for prefix in ("local-", "input-", "output-"):
        if operator.startswith(prefix):
            family = operator[len(prefix) :]
            if family in {"strip", "leading-strip", "right-strip", "collapse-spaces"}:
                family = "whitespace"
            return "value/" + family
    if operator in {"pin-branch", "drop-alternative", "omit-guard", "condition", "boolean"}:
        return "branch"
    return operator


def weight(c: Choice, selected: list[Choice], gain: int) -> float:
    """Prefer grounded edits without concentrating the budget on a repeated transform."""
    reasons = c.reasons
    op = c.mutation.operator
    category_ = category(op)
    if "lost_line" in reasons:
        return 0.25
    if op == "pin-branch" and "lost_edge" in reasons:
        value = 1.46
    elif category_.startswith("value/"):
        value = 1.35 if op.startswith("output-") else 1.22 if op.startswith("input-") else 1.14
    elif "decision_contrast" in reasons or "semantic_boundary" in reasons:
        value = 1.19
    elif "contrast_fault" in reasons:
        value = 1.03 if "slice_guard" in reasons or "checked_field" in reasons else 0.98
    else:
        value = 1.0
    if not gain:
        for other in selected:
            if not other.evidence.intersection(c.evidence):
                continue
            same = category(other.mutation.operator) == category_
            if same and category_.startswith("value/"):
                value *= (
                    0.61 if other.target == c.target and other.function == c.function else 0.79
                )
            if same and (c.target, c.mutation.line) == (other.target, other.mutation.line):
                value *= 0.62
    return max(0.2, value)
