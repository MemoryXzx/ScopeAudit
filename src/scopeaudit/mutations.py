"""Small, deterministic, source-preserving Python mutation catalogue."""

from __future__ import annotations

import ast
import io
import tokenize
from dataclasses import dataclass

from .gitio import InputError

BOUNDARIES = {
    ast.GtE: (">=", ">"),
    ast.LtE: ("<=", "<"),
    ast.Gt: (">", ">="),
    ast.Lt: ("<", "<="),
}
EQUALITY = {ast.Eq: ("==", "!="), ast.NotEq: ("!=", "==")}
ARITHMETIC = {ast.Add: ("+", "-"), ast.Sub: ("-", "+"), ast.Mult: ("*", "+")}
ITERATORS = {"zip", "filter", "map", "iter", "enumerate", "range", "reversed"}
OPERATORS = ("boundary", "equality", "arithmetic", "boolean", "condition", "duplicate-items")


@dataclass(frozen=True)
class Mutation:
    operator: str
    line: int
    column: int
    change: str
    start: int
    end: int
    replacement: bytes

    def apply(self, original: bytes) -> bytes:
        return original[: self.start] + self.replacement + original[self.end :]

    def summary(self) -> dict[str, object]:
        return {
            "operator": self.operator,
            "line": self.line,
            "column": self.column,
            "change": self.change,
        }


def generate(
    content: bytes,
    *,
    lines: tuple[int, int] | None = None,
    operator: str = "default",
    _parsed: ast.Module | None = None,
) -> list[Mutation]:
    """Column numbers in reports are 1-based UTF-8 byte columns, as in ast."""
    if operator not in ("default", *OPERATORS):
        raise InputError("Unknown mutation operator")
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(content).readline)
        if encoding not in ("utf-8", "utf-8-sig"):
            raise InputError("Mutation targets must use UTF-8")
        root = ast.parse(content) if _parsed is None else _parsed
        source = content.decode("utf-8-sig")
        text = source.split("\n")
        starts = [len(content) - len(source.encode())]
        for s in text:
            starts.append(starts[-1] + len(s.encode()) + 1)

        def offset(line: int, col: int) -> int:
            return starts[line - 1] + col

        tokens = [
            (
                offset(t.start[0], len(text[t.start[0] - 1][: t.start[1]].encode())),
                t.string,
                t.start[0],
            )
            for t in tokenize.generate_tokens(io.StringIO(source).readline)
            if t.type == tokenize.OP
        ]
    except (SyntaxError, UnicodeError, RecursionError, tokenize.TokenError) as exc:
        raise InputError("Cannot parse mutation target") from exc
    found: list[Mutation] = []

    def endof(node: ast.expr) -> int:
        assert node.end_lineno is not None and node.end_col_offset is not None
        return offset(node.end_lineno, node.end_col_offset)

    def add(kind: str, line: int, i: int, end: int, replacement: bytes, label: str) -> None:
        if operator != kind and not (operator == "default" and kind != "duplicate-items"):
            return
        if lines and not lines[0] <= line <= lines[1]:
            return
        found.append(Mutation(kind, line, i - starts[line - 1] + 1, label, i, end, replacement))

    def replace(left: ast.expr, right: ast.expr, kind: str, pair: tuple[str, str]) -> None:
        from bisect import bisect_left

        first, stop = endof(left), offset(right.lineno, right.col_offset)
        i = bisect_left(tokens, (first, "", 0))
        while i < len(tokens) and tokens[i][0] < stop:
            pos, s, lineno = tokens[i]
            if s == pair[0]:
                add(kind, lineno, pos, pos + len(s), pair[1].encode(), s + " → " + pair[1])
                break
            i += 1

    for node in ast.walk(root):
        if isinstance(node, ast.Compare):
            prev = node.left
            for op, right in zip(node.ops, node.comparators, strict=True):
                if type(op) in BOUNDARIES:
                    replace(prev, right, "boundary", BOUNDARIES[type(op)])
                if type(op) in EQUALITY:
                    replace(prev, right, "equality", EQUALITY[type(op)])
                prev = right
        elif isinstance(node, ast.BinOp) and type(node.op) in ARITHMETIC:
            replace(node.left, node.right, "arithmetic", ARITHMETIC[type(node.op)])
        elif isinstance(node, ast.Constant) and type(node.value) is bool:
            pos = offset(node.lineno, node.col_offset)
            add(
                "boolean",
                node.lineno,
                pos,
                endof(node),
                str(not node.value).encode(),
                "flip bool",
            )
        elif isinstance(node, (ast.If, ast.IfExp)):
            test = node.test
            pos = offset(test.lineno, test.col_offset)
            add(
                "condition",
                test.lineno,
                pos,
                endof(test),
                b"not (" + content[pos : endof(test)] + b")",
                "negate condition",
            )
        elif (
            operator == "duplicate-items"
            and isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in ITERATORS
        ):
            # Explicit opt-in. Simulate a stream yielding every item twice, lazily.
            pos = offset(node.lineno, node.col_offset)
            replacement = (
                b"(_sa_y for _sa_x in "
                + content[pos : endof(node)]
                + b" for _sa_y in (_sa_x, _sa_x))"
            )
            add(
                "duplicate-items",
                node.lineno,
                pos,
                endof(node),
                replacement,
                "emit each " + node.func.id + " item twice",
            )
    return sorted(found, key=lambda x: (x.line, x.column, x.operator))
