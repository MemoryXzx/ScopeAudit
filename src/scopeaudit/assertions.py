"""Normalize a closed set of explicitly imported assertion-library forms."""

from __future__ import annotations

import ast

from .facts import dotted
from .links import imports, qualify

OPS: dict[str, type[ast.cmpop]] = {
    "is_equal_to": ast.Eq,
    "is_not_equal_to": ast.NotEq,
    "is_less_than": ast.Lt,
    "is_less_than_or_equal_to": ast.LtE,
    "is_greater_than": ast.Gt,
    "is_greater_than_or_equal_to": ast.GtE,
    "is_at_most": ast.LtE,
    "is_at_least": ast.GtE,
    "equal_to": ast.Eq,
    "greater_than": ast.Gt,
    "greater_than_or_equal_to": ast.GtE,
    "less_than": ast.Lt,
    "less_than_or_equal_to": ast.LtE,
}


def may_rewrite(tree: ast.Module) -> bool:
    return any(
        isinstance(n, ast.ImportFrom)
        and n.module in {"assertpy", "hamcrest"}
        or isinstance(n, ast.Import)
        and any(i.name in {"hamcrest", "assertpy"} for i in n.names)
        for n in tree.body
    )


def normalize(tree: ast.Module) -> ast.Module:
    if not may_rewrite(tree):
        return tree
    env = imports(tree, "checks.py")

    def known(f: ast.expr) -> str:
        return qualify(dotted(f), env) or ""

    class Rewrite(ast.NodeTransformer):
        def visit_Expr(self, stmt: ast.Expr) -> ast.stmt:
            expr = stmt.value
            if not isinstance(expr, ast.Call) or expr.keywords:
                return stmt
            method = ""
            arg: ast.expr | None = None
            subject: ast.expr
            if isinstance(expr.func, ast.Attribute) and isinstance(expr.func.value, ast.Call):
                base = expr.func.value
                if (
                    known(base.func) != "assertpy.assert_that"
                    or base.keywords
                    or len(base.args) != 1
                    or len(expr.args) > 1
                ):
                    return stmt
                subject = base.args[0]
                method = expr.func.attr
                arg = expr.args[0] if expr.args else None
            elif (
                known(expr.func) == "hamcrest.assert_that"
                and len(expr.args) == 2
                and isinstance(expr.args[1], ast.Call)
            ):
                subject = expr.args[0]
                matcher = expr.args[1]
                kind = known(matcher.func)
                if (
                    not kind.startswith("hamcrest.")
                    or matcher.keywords
                    or len(matcher.args) > 1
                ):
                    return stmt
                method = kind.partition(".")[2]
                arg = matcher.args[0] if matcher.args else None
            else:
                return stmt
            if isinstance(subject, ast.Starred) or isinstance(arg, ast.Starred):
                return stmt
            if method in OPS and arg is not None:
                test: ast.expr = ast.Compare(subject, [OPS[method]()], [arg])
            elif method in {"is_not_none", "not_none", "is_none", "none"} and arg is None:
                op = ast.IsNot() if "not" in method else ast.Is()
                test = ast.Compare(subject, [op], [ast.Constant(None)])
            elif method in {"contains_string", "has_item", "contains"} and arg is not None:
                test = ast.Compare(arg, [ast.In()], [subject])
            elif method in {"starts_with", "ends_with"} and arg is not None:
                test = ast.Call(
                    ast.Attribute(subject, method.replace("_", ""), ast.Load()), [arg], []
                )
            else:
                return stmt
            return ast.fix_missing_locations(ast.copy_location(ast.Assert(test, None), stmt))

    Rewrite().visit(tree)
    return tree
