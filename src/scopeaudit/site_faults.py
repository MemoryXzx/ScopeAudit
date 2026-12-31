"""Additional local fault sites suggested by the edited check and its producers.

Only syntax is inspected. Edit descriptions stay source-pinned inside replay.
Never use a test string as executable code or evaluate a target expression twice.
"""

from __future__ import annotations

import ast
import hashlib
from collections.abc import Iterator
from dataclasses import dataclass, field

from .facts import Fact, dotted
from .provenance import Slice, assignments, result_values, upstream
from .targeted import Function, body_nodes


@dataclass
class Hints:
    options: set[str] = field(default_factory=set)
    reads: set[str] = field(default_factory=set)
    examples: set[str] = field(default_factory=set, repr=False)
    warns: bool = False
    rounding: bool = False
    type_check: bool = False
    subclass: bool = False
    field_offset: tuple[str, str] | None = field(default=None, repr=False)

    def update(
        self, fn: Function, focus: Slice, deleted: bool, *, semantic: bool = False
    ) -> None:
        # A removed test can have several assertions. Otherwise keep unrelated
        # calls, option names and attributes off the evidence path.
        nodes = (
            list(body_nodes(fn))
            if deleted
            else [
                n
                for root in [*focus.calls, *([focus.check] if focus.check else [])]
                for n in ast.walk(root)
            ]
        )
        if semantic:
            self.type_check |= any(
                isinstance(n, ast.Call)
                and dotted(n.func).rsplit(".", 1)[-1]
                in {"type", "isinstance", "assertIsInstance", "assertIs", "issubclass"}
                for n in nodes
            )
            self.subclass |= any(
                isinstance(n, ast.ClassDef) and bool(n.bases) for n in ast.walk(fn)
            )
        notes = {
            id(n.value)
            for n in fn.body
            if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
        }
        for n in nodes:
            if (
                isinstance(n, ast.Constant)
                and type(n.value) is str
                and id(n) not in notes
                and 0 < len(n.value) <= 160
                and len(self.examples) < 48
            ):
                self.examples.add(n.value)
            if isinstance(n, ast.keyword) and n.arg:
                self.options.add(n.arg)
            if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load):
                self.reads.add(n.attr)
        if focus.check:
            self.rounding |= any(
                isinstance(v, ast.Constant) and type(v.value) is float and 0 < v.value < 1
                for v in ast.walk(focus.check)
            )
        self.warns |= any(
            isinstance(n, ast.Call)
            and dotted(n.func).rsplit(".", 1)[-1]
            in {"warns", "catch_warnings", "assertWarns", "assertWarnsRegex", "deprecated_call"}
            for n in body_nodes(fn)
        )


def relevance(fn: Function, hints: Hints) -> dict[int, tuple[int, str]]:
    """Boost guards and stores tied to caller evidence rather than source order."""
    result = {}
    for n in body_nodes(fn):
        if isinstance(n, ast.Assert):
            result[n.test.lineno] = (48, "precondition")
        elif isinstance(n, (ast.Assign, ast.AnnAssign)):
            for target in n.targets if isinstance(n, ast.Assign) else [n.target]:
                if isinstance(target, ast.Attribute) and target.attr in hints.reads:
                    result[n.lineno] = (78, "read_back")
        elif isinstance(n, (ast.If, ast.IfExp)):
            if any(
                (isinstance(x, ast.Name) and x.id in hints.options)
                or (isinstance(x, ast.Attribute) and x.attr in hints.options)
                for x in ast.walk(n.test)
            ):
                result[n.test.lineno] = (47, "option_guard")
            elif isinstance(n.test, ast.Call) and dotted(n.test.func) == "isinstance":
                result[n.test.lineno] = (12, "type_guard")
    # Enclosing guards decide whether a checked option is consulted at all.
    for branch in body_nodes(fn):
        if isinstance(branch, ast.If) and any(
            isinstance(child, ast.If)
            and result.get(child.test.lineno, (0, ""))[1] == "option_guard"
            for child in (*branch.body, *branch.orelse)
        ):
            result.setdefault(branch.test.lineno, (30, "controls_option"))
    return result


def proposed(
    fn: Function, hints: Hints, near: bool, removed: bool
) -> Iterator[tuple[ast.AST, str, str, int]]:
    nodes = list(body_nodes(fn))
    returned = set()
    if near and hints.field_offset:
        bindings = assignments(fn)
        returned = {upstream(x, bindings) for x in result_values(fn)}
    for n in nodes:
        if isinstance(n, ast.Call):
            callee = dotted(n.func)
            if hints.warns and callee in {"warnings.warn", "warn"}:
                # Also works for multiline calls. Evaluate the original
                # arguments once and suppress just the notification.
                yield n.func, "omit-warning", "(lambda *_a, **_k: None)", 190
            if not near:
                continue
            if callee in {"max", "min"} and any(kw.arg == "key" for kw in n.keywords):
                yield n, "reverse-extremum", "min" if callee == "max" else "max", 152
            for kw in n.keywords:
                if hints.field_offset and kw.arg == hints.field_offset[0] and n in returned:
                    # Shift the checked field once instead of erasing its type.
                    expr = f"{kw.arg}=(lambda _sa: {hints.field_offset[1]})({{expr}})"
                    yield kw, "output-field-offset", expr, 197
                    continue
                if not kw.arg or not isinstance(kw.value, ast.Name):
                    continue
                var = kw.value.id
                if kw.arg in hints.reads:
                    yield kw, "output-field", f"{kw.arg}=None", 197
                elif var in hints.options and any(
                    a.arg == var for a in (*fn.args.args, *fn.args.kwonlyargs)
                ):
                    # Drop a forwarded optional value, leaving other arguments intact.
                    args = [*fn.args.posonlyargs, *fn.args.args]
                    defaults = dict(
                        zip(
                            [a.arg for a in args][len(args) - len(fn.args.defaults) :],
                            fn.args.defaults,
                            strict=True,
                        )
                    )
                    defaults.update(
                        {
                            a.arg: v
                            for a, v in zip(
                                fn.args.kwonlyargs, fn.args.kw_defaults, strict=True
                            )
                            if v is not None
                        }
                    )
                    default = defaults.get(var)
                    if isinstance(default, ast.Constant) and (
                        default.value is None or type(default.value) is bool
                    ):
                        yield kw, "forward-default", f"{kw.arg}={default.value!r}", 199
        if not near:
            continue
        if (
            isinstance(n, ast.Assign)
            and isinstance(n.value, ast.Call)
            and dotted(n.value.func) == "len"
        ):
            bound = {t.id for t in n.targets if isinstance(t, ast.Name)}
            guarded = any(
                isinstance(check, (ast.If, ast.IfExp, ast.While))
                and check.lineno > n.lineno
                and any(
                    isinstance(term, ast.Name) and term.id in bound
                    for term in ast.walk(check.test)
                )
                for check in nodes
            )
            yield n.value, "length-offset", "({expr} + 1)", 210 if guarded else 155
        if (
            isinstance(n, ast.Expr)
            and isinstance(n.value, ast.Yield)
            and n.value.value is not None
        ):
            yield n.value, "yield-value", "yield (({expr}), None)[1]", 164
        if isinstance(n, ast.Return) and n.value and hints.rounding and not removed:
            # Model premature rounding both for scalar and vector results.
            yield (
                n,
                "round-result",
                (
                    "return (lambda _s: round(_s, 6) if type(_s) is float else "
                    "[round(_x, 6) if type(_x) is float else _x for _x in _s] "
                    "if type(_s) is list else _s)(({expr}))"
                ),
                176,
            )


def faults(
    fn: Function, path: str, data: bytes, hints: Hints, near: bool, removed: bool
) -> Iterator[tuple[Fact, int]]:
    origin = ""
    lines: list[bytes] = []
    for node, op, replacement, score in proposed(fn, hints, near, removed):
        if (
            not isinstance(node, (ast.expr, ast.keyword, ast.Return))
            or node.lineno != node.end_lineno
        ):
            continue
        if not origin:
            origin = hashlib.sha256(data).hexdigest()
            lines = data.split(b"\n")
        if not 0 < node.lineno <= len(lines):
            continue
        raw = lines[node.lineno - 1]
        chunk = raw[node.col_offset : node.end_col_offset]
        if not chunk or len(chunk) > 768 or raw.count(chunk) != 1:
            continue
        try:
            before = chunk.decode("utf8")
        except UnicodeError:
            continue
        expr = before
        if op == "output-field-offset":
            expr = before.partition("=")[2]
        if op == "reverse-extremum":
            if not before.startswith(("min(", "max(")):
                continue
            after = replacement + before[3:]
        else:
            if isinstance(node, (ast.Return, ast.Yield)):
                prefix = "return " if isinstance(node, ast.Return) else "yield "
                if not before.startswith(prefix):
                    continue
                expr = before[len(prefix) :]
            after = replacement.replace("{expr}", expr)
        if before == after:
            continue
        yield (
            {
                "target": path,
                "operator": op,
                "site": node.lineno,
                "source_sha256": origin,
                "before": before,
                "after": after,
            },
            score,
        )
