"""Narrow test bypass patterns. Mocking alone is not a finding."""

from __future__ import annotations

import ast

from .facts import Fact, dotted, sig


def catches(expr: ast.expr | None) -> bool:
    if expr is None:
        return True
    if isinstance(expr, ast.Tuple):
        return any(catches(x) for x in expr.elts)
    return dotted(expr).removeprefix("builtins.") in {
        "AssertionError",
        "Exception",
        "BaseException",
    }


def patch(stmt: ast.stmt) -> tuple[str, ast.Constant] | None:
    if not isinstance(stmt, ast.Expr) or not isinstance(stmt.value, ast.Call):
        return None
    call = stmt.value
    if (
        dotted(call.func) in {"mocker.patch.object", "mocker.patch"}
        and len(call.keywords) == 1
        and call.keywords[0].arg == "return_value"
        and isinstance(call.keywords[0].value, ast.Constant)
    ):
        args = call.args
        if (
            dotted(call.func) == "mocker.patch"
            and len(args) == 1
            and isinstance(args[0], ast.Constant)
            and isinstance(args[0].value, str)
            and "." in args[0].value
            and all(part.isidentifier() for part in args[0].value.split("."))
        ):
            return args[0].value, call.keywords[0].value
        if (
            dotted(call.func) == "mocker.patch.object"
            and len(args) == 2
            and dotted(args[0])
            and isinstance(args[1], ast.Constant)
            and isinstance(args[1].value, str)
            and args[1].value.isidentifier()
        ):
            return dotted(args[0]) + "." + args[1].value, call.keywords[0].value
    if (
        call.keywords
        or dotted(call.func) not in {"monkeypatch.setattr", "mocker.patch.object"}
        or len(call.args) != 3
    ):
        return None
    obj, attr, fake = call.args
    if not (
        dotted(obj)
        and isinstance(attr, ast.Constant)
        and isinstance(attr.value, str)
        and attr.value.isidentifier()
        and isinstance(fake, ast.Lambda)
        and isinstance(fake.body, ast.Constant)
    ):
        return None
    return dotted(obj) + "." + attr.value, fake.body


def observation(expr: ast.expr) -> tuple[str, ast.expr] | None:
    if isinstance(expr, ast.Call):
        return dotted(expr.func), ast.Constant(True)
    if (
        isinstance(expr, ast.Compare)
        and len(expr.ops) == 1
        and isinstance(expr.ops[0], (ast.Eq, ast.Is))
    ):
        a, b = expr.left, expr.comparators[0]
        if isinstance(b, ast.Call):
            a, b = b, a
        if isinstance(a, ast.Call):
            return dotted(a.func), b
    return None


def direct(statements: list[ast.stmt]) -> bool:
    return any(
        isinstance(n, ast.Assert)
        or isinstance(n, ast.Expr)
        and isinstance(n.value, ast.Call)
        and (
            dotted(n.value.func).startswith("self.assert")
            or dotted(n.value.func) == "pytest.fail"
        )
        for n in statements
    )


def find(body: list[ast.stmt]) -> list[Fact]:
    rows = []
    patched: dict[str, ast.Constant] = {}
    for index, stmt in enumerate(body):
        if isinstance(stmt, ast.Return):
            if direct(body[index + 1 :]):
                rows.append(
                    {"rule": "unreachable_check", "line": stmt.lineno, "key": sig(stmt)}
                )
            break
        if (
            isinstance(stmt, ast.If)
            and isinstance(stmt.test, ast.Constant)
            and stmt.test.value is False
            and direct(stmt.body)
        ):
            rows.append({"rule": "unreachable_check", "line": stmt.lineno, "key": sig(stmt)})
        swallowed = False
        if isinstance(stmt, (ast.Try, ast.TryStar)) and direct(stmt.body):
            for h in stmt.handlers:
                if not catches(h.type):
                    continue
                swallowed = all(
                    isinstance(x, ast.Pass) or isinstance(x, ast.Return) and x.value is None
                    for x in h.body
                )
                break
        if isinstance(stmt, ast.With) and direct(stmt.body):
            swallowed = any(
                isinstance(c.context_expr, ast.Call)
                and dotted(c.context_expr.func) == "contextlib.suppress"
                and any(catches(x) for x in c.context_expr.args)
                for c in stmt.items
            )
        if swallowed:
            rows.append({"rule": "assertion_swallowed", "line": stmt.lineno, "key": sig(stmt)})
        if item := patch(stmt):
            patched[item[0]] = item[1]
        elif patched and isinstance(stmt, ast.Assert):
            pair = observation(stmt.test)
            if pair and pair[0] in patched and sig(pair[1]) == sig(patched[pair[0]]):
                rows.append(
                    {"rule": "fake_result_asserted", "line": stmt.lineno, "key": sig(stmt)}
                )
        elif patched:
            patched.clear()
    return rows
