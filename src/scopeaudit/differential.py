"""Differential short-circuit and field hypotheses. No captured value is emitted."""

from __future__ import annotations

import ast
import hashlib
import re
from collections import defaultdict
from collections.abc import Iterator

from ._effects import DEFAULT_MASK
from .contrastive import Contrast
from .delta import Delta
from .facts import Fact
from .slicing import Footprint
from .targeted import Function, body_nodes

Location = tuple[str, str]


def transitions(earlier: Fact, later: Fact) -> dict[tuple[str, Location], set[int]]:
    """An old jump matters only if the same decision executed on the other side."""
    if earlier.get("jump_limit") or later.get("jump_limit"):
        return {}
    branches: dict[tuple[str, str, int, int], set[int]] = defaultdict(set)
    for _, path, name, line, src, dest in later.get("jumps", ()):
        branches[path, name, line, src].add(dest)
    diff: dict[tuple[str, Location], set[int]] = defaultdict(set)
    for key, path, name, line, src, dest in earlier.get("jumps", ()):
        other = branches.get((path, name, line, src))
        if other and dest not in other:
            diff[key, (path, name)].add(line)
    return diff


def faults(
    fn: Function,
    path: str,
    source: bytes,
    proof: Delta,
    jumps: set[int],
    scope: Footprint,
    profile: Contrast | None = None,
) -> Iterator[tuple[Fact, int]]:
    lines = source.split(b"\n")
    digest = hashlib.sha256(source).hexdigest()

    def edit(
        n: ast.expr, replacement: str, name: str, value: int
    ) -> Iterator[tuple[Fact, int]]:
        if n.lineno != n.end_lineno or not proof.support.get(n.lineno):
            return
        row = lines[n.lineno - 1]
        raw = row[n.col_offset : n.end_col_offset]
        if not raw or len(raw) > 640 or row.count(raw) != 1:
            return
        try:
            before = raw.decode("utf8")
        except UnicodeError:
            return
        if before != replacement:
            yield (
                {
                    "site": n.lineno,
                    "target": path,
                    "before": before,
                    "after": replacement,
                    "source_sha256": digest,
                    "operator": name,
                },
                value,
            )

    if profile:
        yield from reset(fn, path, lines, digest, proof, profile)
    guards = {n.test for n in body_nodes(fn) if isinstance(n, (ast.If, ast.While, ast.IfExp))}
    for node in body_nodes(fn):
        line = getattr(node, "lineno", 0)
        if not proof.support.get(line):
            continue
        weight, source_kind = scope.score(line)
        novel = line in jumps
        if isinstance(node, ast.BoolOp) and node.end_lineno == line and len(node.values) == 2:
            # Short circuit changes can be invisible to ordinary line coverage.
            # Prefer guarded exceptions to the usual path. A generic
            # truthiness fallback already has an RC1 operation.
            right = node.values[1]
            special = (
                node in guards
                and isinstance(right, ast.Compare)
                and isinstance(node.op, ast.Or)
            )
            # A falsy value explicitly admitted by a disjunction often has
            # identical line coverage to every ordinary truthy value.
            exceptional = (
                special
                and isinstance(right, ast.Compare)
                and isinstance(right.left, ast.Name)
                and isinstance(node.values[0], ast.Name)
                and node.values[0].id == right.left.id
                and len(right.ops) == 1
                and isinstance(right.ops[0], ast.Eq)
                and isinstance(right.comparators[0], ast.Constant)
                and not right.comparators[0].value
            )
            if not (novel or line in proof.diverged or special):
                continue
            first = node.values[0]
            try:
                left = lines[line - 1][first.col_offset : first.end_col_offset].decode()
            except UnicodeError:
                continue
            if left:
                yield from edit(
                    node,
                    "(" + left + ")",
                    "drop-alternative",
                    235 if exceptional else 165 if novel else 59 if special else 35,
                )
        elif (
            isinstance(node, ast.Compare)
            and len(node.ops) == 1
            and (novel or line in proof.diverged)
        ):
            op = node.ops[0]
            last = node.comparators[0]
            if (
                isinstance(op, (ast.Is, ast.IsNot))
                and isinstance(last, ast.Constant)
                and last.value is None
                and isinstance(node.left, ast.Name)
            ):
                expr = "not " if isinstance(op, ast.Is) else ""
                yield from edit(
                    node, "(" + expr + node.left.id + ")", "truth-instead-of-null", 138
                )
        elif (
            isinstance(node, ast.JoinedStr)
            and node.end_lineno == line
            and (weight or novel or proof.one_sided)
        ):
            # Only a real fixed formatting width, never an interpolation captured from a test.
            try:
                text = lines[line - 1][node.col_offset : node.end_col_offset].decode()
            except UnicodeError:
                continue
            fmt = re.search(r":0[1-9]\d?([xXdob])}", text)
            if fmt and any(
                isinstance(n, ast.FormattedValue) and n.format_spec for n in node.values
            ):
                yield from edit(
                    node,
                    text[: fmt.start()] + ":" + fmt.group(1) + "}" + text[fmt.end() :],
                    "lose-field-width",
                    112,
                )
        elif (
            isinstance(node, (ast.Assign, ast.AnnAssign))
            and node.value
            and source_kind == "checked_field"
        ):
            # Drop a checked field only where the old test actually reads it.
            if isinstance(node.value, (ast.Call, ast.Subscript, ast.Name, ast.Attribute)):
                yield from edit(
                    node.value,
                    "(lambda _v: None)(" + ast.unparse(node.value) + ")",
                    "unset-observed-field",
                    38,
                )
        elif (
            isinstance(node, ast.IfExp)
            and novel
            and isinstance(node.orelse, ast.Constant)
            and node.orelse.value is None
        ):
            yield from edit(node.test, "True", "empty-fallback", 80)


def reset(
    fn: Function, path: str, lines: list[bytes], digest: str, proof: Delta, profile: Contrast
) -> Iterator[tuple[Fact, int]]:
    """Ignore a supplied option only if every later observation already had its default."""
    params = fn.args
    positional = [*params.posonlyargs, *params.args]
    args = positional + params.kwonlyargs
    defaults: list[ast.expr | None] = (
        [None] * (len(positional) - len(params.defaults))
        + list(params.defaults)
        + list(params.kw_defaults)
    )
    first = next(
        (
            stmt
            for stmt in fn.body
            if not isinstance(stmt, ast.Expr) or not isinstance(stmt.value, ast.Constant)
        ),
        None,
    )
    if not first or first.lineno <= fn.lineno or not proof.support.get(first.lineno):
        return
    line_no = first.lineno
    try:
        raw_line = lines[line_no - 1].decode()
        padding = lines[line_no - 1][: first.col_offset].decode()
    except UnicodeError:
        return
    if not raw_line or padding.strip() or len(raw_line) > 1024:
        return
    for slot, mask in profile.slots:
        if slot >= 0 or -slot > len(args):
            continue
        idx = -1 - slot
        arg = args[idx].arg
        default = defaults[idx]
        if not isinstance(default, ast.Constant) or arg in {"self", "cls"}:
            continue
        if type(default.value) is int and default.value.bit_length() > 10:
            continue
        literal = repr(default.value)
        if DEFAULT_MASK.get(literal, 0) & mask:
            yield (
                {
                    "target": path,
                    "source_sha256": digest,
                    "site": line_no,
                    "before": raw_line,
                    "after": f"{padding}{arg} = {literal}\n{raw_line}",
                    "operator": "reset-optional-input",
                },
                128,
            )
