"""Construct bounded, source-pinned faults. Never run an upstream predicate.

Fault templates use fixed snippets and checked numeric scalars only. Candidate
descriptions never include repository expressions, arguments, or string literals.
"""

from __future__ import annotations

import ast
import hashlib
import math
from collections.abc import Iterator

from .facts import Fact, dotted, number
from .targeted import Function, body_nodes, return_sites


def _assertion(s: ast.stmt | None) -> ast.expr | None:
    if isinstance(s, ast.Assert):
        return s.test
    if isinstance(s, ast.Expr) and isinstance(s.value, ast.Call) and s.value.args:
        return s.value.args[0]
    return None


def _approx(s: ast.stmt | None) -> tuple[float, float] | None:
    expr = _assertion(s)
    if (
        not isinstance(expr, ast.Compare)
        or len(expr.ops) != 1
        or not isinstance(expr.ops[0], ast.Eq)
    ):
        return None
    left, right = expr.left, expr.comparators[0]
    for call in (left, right):
        if not (
            isinstance(call, ast.Call)
            and dotted(call.func) in {"pytest.approx", "approx"}
            and len(call.args) == 1
        ):
            continue
        x = number(call.args[0])
        opts = {k.arg: number(k.value) for k in call.keywords}
        if (
            x is None
            or set(opts) - {"abs", "rel"}
            or not opts
            or any(v is None or v < 0 for v in opts.values())
        ):
            return None
        tol = max(opts.get("abs") or 0, abs(x) * (opts.get("rel") or 0))
        if math.isfinite(tol) and tol < 1e12:
            return float(x), float(tol)
    return None


def transform(
    signal: Fact, old: ast.stmt | None, new: ast.stmt | None
) -> tuple[str, str] | None:
    family = signal.get("direction")
    a, b = _assertion(old), _assertion(new)
    if family == "tolerance":
        u, v = _approx(old), _approx(new)
        if u and v and u[0] == v[0] and u[1] < v[1]:
            inc = (u[1] + v[1]) / 2
            return "numeric-drift", f"_sa + {inc!r} if type(_sa) in (int,float) else _sa"
    if family in {"multiplicity", "sequence_order", "sequence_member", "sequence_position"}:
        expr = (
            "_sa[::-1]"
            if family in {"sequence_order", "sequence_position"}
            else "_sa + _sa[:1]"
        )
        return (
            "reverse-items" if expr.endswith("]") and "+" not in expr else "duplicate-item",
            expr + " if type(_sa) in (tuple,list) and _sa else _sa",
        )
    if family in {"text", "text_affix", "whitespace"} and a and b:
        suffix = any(isinstance(n, ast.Attribute) and n.attr == "endswith" for n in ast.walk(b))
        pad = "(' ' if type(_sa) is str else b' ')"
        expr = pad + " + _sa" if suffix else "_sa + " + pad
        return "text-padding", expr + " if type(_sa) in (str,bytes) else _sa"
    if family == "mapping_subset" and isinstance(a, ast.Compare) and isinstance(b, ast.Compare):
        if len(b.ops) == 1 and isinstance(b.ops[0], ast.In):
            return "change-field", "dict.fromkeys(_sa, None) if type(_sa) is dict else _sa"
        return "extra-field", "{**_sa, '__scopeaudit_extra__': 0} if type(_sa) is dict else _sa"
    if (
        isinstance(a, ast.Compare)
        and len(a.ops) == 1
        and isinstance(a.ops[0], (ast.Eq, ast.Is))
    ):
        if isinstance(a.left, ast.Call) and dotted(a.left.func) == "len" and family == "scalar":
            return (
                "truncate-sequence",
                "_sa[:-1] if type(_sa) in (tuple,list,str,bytes) and _sa else _sa",
            )
        if signal.get("rule") == "assertion_removed":
            expected = a.comparators[0]
            if isinstance(expected, ast.Constant) and type(expected.value) is bool:
                return "flip-return", "not _sa if type(_sa) is bool else _sa"
            if isinstance(expected, ast.Dict):
                return (
                    "extra-field",
                    "{**_sa, '__scopeaudit_extra__': 0} if type(_sa) is dict else _sa",
                )
        if family == "scalar" or signal.get("rule") in {
            "exact_to_truth",
            "exact_to_type",
            "assertion_removed",
        }:
            expected = a.comparators[0]
            if isinstance(expected, ast.Constant):
                val = expected.value
                if type(val) is bool and not isinstance(b, ast.Compare):
                    return (
                        "truthy-return",
                        "2 if _sa is True else (None if _sa is False else _sa)",
                    )
                if type(val) in (int, float):
                    return "numeric-drift", "_sa + 1 if type(_sa) in (int,float) else _sa"
                if type(val) in (str, bytes):
                    return (
                        "text-padding",
                        "_sa + (' ' if type(_sa) is str else b' ') if type(_sa) in (str,bytes) else _sa",
                    )
            if isinstance(expected, (ast.List, ast.Tuple)):
                return "duplicate-item", "_sa + _sa[:1] if type(_sa) in (list,tuple) else _sa"
    return None


def faults(
    fn: Function,
    path: str,
    content: bytes,
    signal: Fact,
    old: ast.stmt | None,
    new: ast.stmt | None,
    *,
    semantic: bool = False,
) -> Iterator[Fact]:
    a = _assertion(old)
    is_len = (
        isinstance(a, ast.Compare)
        and isinstance(a.left, ast.Call)
        and dotted(a.left.func) == "len"
    )
    from .directed import drift

    template = drift(old, new) if semantic else None
    if signal.get("bounds") and not is_len:
        native = list(return_sites(fn, path, content, signal["bounds"]))
        if native:
            yield from native
            return
    nodes = list(body_nodes(fn))
    if any(isinstance(n, (ast.Yield, ast.YieldFrom)) for n in nodes):
        return
    lines = content.split(b"\n")
    origin = hashlib.sha256(content).hexdigest()
    if signal.get("rule") == "exception_broadened" or signal.get("direction") == "exception":
        # Only replace a narrowly identified built-in exception with a
        # sibling that the edited check explicitly accepts.
        if not isinstance(new, ast.With) or len(new.items) != 1:
            return
        catch = new.items[0].context_expr
        if not isinstance(catch, ast.Call) or not catch.args:
            return
        allow = catch.args[0]
        types = {dotted(q) for q in (allow.elts if isinstance(allow, ast.Tuple) else [allow])}
        for node in nodes:
            if not isinstance(node, ast.Raise) or not isinstance(node.exc, ast.Call):
                continue
            expr = node.exc.func
            if not isinstance(expr, ast.Name) or expr.id not in {
                "ValueError",
                "TypeError",
                "RuntimeError",
                "KeyError",
                "IndexError",
                "AttributeError",
            }:
                continue
            choices = [
                "RuntimeError",
                "ValueError",
                "TypeError",
                "KeyError",
                "IndexError",
                "AttributeError",
            ]
            change = next(
                (
                    c
                    for c in choices
                    if c != expr.id and (c in types or {"BaseException", "Exception"} & types)
                ),
                None,
            )
            if change and lines[expr.lineno - 1].count(expr.id.encode()) == 1:
                yield {
                    "target": path,
                    "operator": "exception-kind",
                    "source_sha256": origin,
                    "site": expr.lineno,
                    "before": expr.id,
                    "after": change,
                }
        return
    template = template or transform(signal, old, new)
    if not template:
        return
    op, expr_code = template
    for site in sorted(
        (n for n in nodes if isinstance(n, ast.Return)),
        key=lambda n: (n not in fn.body, -n.lineno),
    )[:8]:
        if site.value is None or site.end_lineno != site.lineno:
            continue
        line = lines[site.lineno - 1]
        chunk = line[site.col_offset : site.end_col_offset]
        if not chunk.startswith(b"return ") or len(chunk) > 768 or line.count(chunk) != 1:
            continue
        try:
            before = chunk.decode("utf8")
        except UnicodeError:
            continue
        if isinstance(site.value, ast.Constant) and site.value.value is None:
            continue
        after = f"return (lambda _sa: {expr_code})(({before[7:]}))"
        yield {
            "target": path,
            "operator": op,
            "source_sha256": origin,
            "site": site.lineno,
            "before": before,
            "after": after,
        }
