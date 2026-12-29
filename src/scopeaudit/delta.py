"""Evidence and fault operators for lines reached by a changed test.

The ranking uses no Git product diff, arguments, return values or labels. An
uncovered line is evidence about the selected scope, never a proof of loss.
"""

from __future__ import annotations

import ast
import hashlib
from collections.abc import Iterator
from dataclasses import dataclass

from .facts import Fact, dotted
from .site_faults import Hints
from .targeted import Function, body_nodes


@dataclass(frozen=True)
class Delta:
    uncovered: set[int]
    diverged: set[int]
    support: dict[int, int]
    anchored: bool
    one_sided: bool

    def bonus(self, line: int) -> tuple[int, list[str]]:
        why = []
        score = 0
        if self.one_sided:
            why.append("single_side")
        if line in self.uncovered:
            why.append("lost_line")
            score += 355
        elif line in self.diverged:
            why.append("lost_edge")
            score += 283
        elif self.one_sided:
            score += round(115 / (1 + self.support.get(line, 0)))
            why.append("prior_execution")
            if self.uncovered or self.diverged:
                why.append("shared_alternative")
        else:
            why.append("line_reached")
        if self.anchored:
            score += 16
        return score, why


def literal_guards(fn: Function, hints: Hints) -> set[int]:
    """Match a discriminating literal or a token pair, never generic punctuation."""
    matches: set[int] = set()
    if not hints.examples:
        return matches
    for node in body_nodes(fn):
        if not isinstance(node, (ast.If, ast.IfExp)):
            continue
        tokens = {
            n.value
            for n in ast.walk(node.test)
            if isinstance(n, ast.Constant) and type(n.value) is str and 0 < len(n.value) < 40
        }
        for sample in hints.examples:
            parts = [t for t in tokens if t in sample]
            if len(parts) > 1 or any(len(t) > 1 or t == sample for t in parts):
                matches.add(node.test.lineno)
                break
    return matches


def proposals(
    fn: Function, hints: Hints, delta: Delta
) -> Iterator[tuple[ast.expr | ast.stmt, str, str, int]]:
    """Only alter a single, observed expression. Keep the original evaluation once."""
    for node in body_nodes(fn):
        line = getattr(node, "lineno", 0)
        if line not in delta.support:
            continue
        exclusive = line in delta.uncovered
        rare = exclusive or line in delta.diverged or delta.support[line] <= 3
        if not rare and not delta.one_sided:
            continue
        if (
            isinstance(node, (ast.If, ast.IfExp))
            and isinstance(node.test, ast.BoolOp)
            and len(node.test.values) == 2
        ):
            yield node.test, "omit-guard", "{first_guard}", 147
        if isinstance(node, ast.Return) and node.value is not None:
            val = node.value
            if isinstance(val, ast.Constant) and (val.value is None or type(val.value) is bool):
                continue
            if isinstance(val, ast.Call) and dotted(val.func) in {
                "bool",
                "all",
                "any",
                "isinstance",
                "issubclass",
            }:
                yield val, "negate-result", "not ({expr})", 156
            elif isinstance(val, ast.BinOp) and isinstance(
                val.op, (ast.BitAnd, ast.BitOr, ast.BitXor)
            ):
                yield val, "clear-bits", "(({expr}) & 0)", 155
            elif rare:
                yield (
                    val,
                    "change-result",
                    (
                        "(lambda _x: not _x if type(_x) is bool else _x + 1 if type(_x) in (int,float) "
                        "else _x[:-1] if type(_x) in (str,bytes,list,tuple) else None)(({expr}))"
                    ),
                    126,
                )
        elif isinstance(node, (ast.For, ast.comprehension)) and isinstance(node.iter, ast.Call):
            it = node.iter
            if (
                dotted(it.func) == "range"
                and 1 <= len(it.args) <= 3
                and not any(isinstance(a, ast.Starred) for a in it.args)
            ):
                yield it.args[0 if len(it.args) == 1 else 1], "range-end", "(({expr}) - 1)", 164
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if len(targets) != 1:
                continue
            target = targets[0]
            read = isinstance(target, ast.Attribute) and target.attr in hints.reads
            rhs = node.value
            if (
                isinstance(target, ast.Attribute)
                and isinstance(rhs, ast.Constant)
                and rhs.value is None
            ):
                if read or exclusive:
                    yield node, "omit-reset", "pass", 214 if read else 122
            elif (
                isinstance(rhs, (ast.Constant, ast.UnaryOp))
                and (
                    type(getattr(rhs, "value", None)) in (float, int)
                    or isinstance(rhs, ast.UnaryOp)
                    and isinstance(rhs.operand, ast.Constant)
                    and type(rhs.operand.value) in (int, float)
                )
                and (read or exclusive)
            ):
                yield (
                    rhs,
                    "scalar-field",
                    "(lambda _x: 0 if _x else 1)(({expr}))",
                    218 if read else 98,
                )
            elif (
                isinstance(rhs, ast.Call)
                and isinstance(rhs.func, ast.Attribute)
                and rhs.func.attr
                in {"replace", "removesuffix", "removeprefix", "strip", "lstrip", "rstrip"}
            ):
                if (
                    rare
                    and not rhs.keywords
                    and all(isinstance(a, ast.Constant) for a in rhs.args)
                ):
                    yield rhs, "omit-transform", "{receiver}", 161
            elif isinstance(rhs, ast.ListComp) and (rare or delta.one_sided):
                yield rhs, "skip-element", "({expr})[1:]", 150
            elif (
                isinstance(rhs, ast.Subscript)
                and isinstance(rhs.slice, ast.Constant)
                and type(rhs.slice.value) is int
                and (rare or delta.one_sided)
            ):
                yield rhs, "next-element", "{next_index}", 151
        elif isinstance(node, (ast.List, ast.Tuple)) and rare and 1 < len(node.elts) <= 24:
            if not isinstance(node.ctx, ast.Load):
                continue
            for child in node.elts:
                if (
                    isinstance(child, ast.Call)
                    and child.lineno in delta.support
                    and isinstance(child.func, (ast.Name, ast.Attribute))
                ):
                    yield child, "omit-alternative", "{remove}", 118


def faults(
    fn: Function, path: str, data: bytes, delta: Delta, hints: Hints
) -> Iterator[tuple[Fact, int]]:
    if not delta.one_sided and not (delta.uncovered or delta.diverged):
        return
    rows = data.split(b"\n")
    origin = hashlib.sha256(data).hexdigest()
    for node, kind, template, score in proposals(fn, hints, delta):
        if (
            node.lineno != node.end_lineno
            or node.lineno not in delta.support
            or node.end_col_offset is None
        ):
            continue
        if not 0 < node.lineno <= len(rows):
            continue
        row = rows[node.lineno - 1]
        raw = row[node.col_offset : node.end_col_offset]
        if not raw or len(raw) > 768:
            continue
        try:
            before = raw.decode()
            if (
                template == "{receiver}"
                and isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
            ):
                v = node.func.value
                after = "(" + row[v.col_offset : v.end_col_offset].decode() + ")"
            elif template == "{first_guard}" and isinstance(node, ast.BoolOp):
                term = node.values[0]
                after = "(" + row[term.col_offset : term.end_col_offset].decode() + ")"
            elif template == "{next_index}" and isinstance(node, ast.Subscript):
                s = node.slice
                if s.end_col_offset is None:
                    continue
                after = (
                    row[node.col_offset : s.col_offset]
                    + b"("
                    + row[s.col_offset : s.end_col_offset]
                    + b"+1)"
                    + row[s.end_col_offset : node.end_col_offset]
                ).decode()
            elif template == "{remove}":
                if row[node.end_col_offset : node.end_col_offset + 1] != b",":
                    continue
                before += ","
                after = ""
            else:
                after = template.replace("{expr}", before)
        except UnicodeError:
            continue
        if before == after or row.count(before.encode()) != 1:
            continue
        yield (
            {
                "target": path,
                "source_sha256": origin,
                "operator": kind,
                "site": node.lineno,
                "before": before,
                "after": after,
            },
            score,
        )
