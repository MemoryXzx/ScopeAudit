"""One static hop from a direct test call to a changed helper in a test module."""

from __future__ import annotations

import ast
from collections.abc import Callable

from . import flow, oracle
from .facts import Fact, dotted, sig
from .links import Modules, imports, parse, qualify
from .localinfo import bindings_in
from .meaning import bindings
from .witness import functions

Peers = Callable[[], dict[str, bytes]]


def _changes(
    before: dict[str, bytes], after: dict[str, bytes], changed: set[str]
) -> dict[tuple[str, str], tuple[flow.Helper, flow.Helper]]:
    found = {}
    for path in sorted(changed & before.keys() & after.keys()):
        if (
            not path.endswith(".py")
            or b"def " not in before[path]
            or b"def " not in after[path]
        ):
            continue
        old, new = parse(before[path]), parse(after[path])
        if old is None or new is None:
            continue

        def simple(m: ast.Module) -> dict[str, ast.FunctionDef]:
            return {
                s.name: s
                for s in m.body
                if isinstance(s, ast.FunctionDef)
                and not s.name.startswith("test")
                and not s.decorator_list
            }

        x, y = simple(old), simple(new)
        if not any(sig(x[k]) != sig(y[k]) for k in x.keys() & y.keys()):
            continue
        left = flow.helpers(old, bindings(old))
        right = flow.helpers(new, bindings(new))
        for name in left.keys() & right.keys():
            if left[name].digest != right[name].digest:
                found[path, name] = left[name], right[name]
    return found


def compare(
    before: dict[str, bytes],
    after: dict[str, bytes],
    changed: set[str],
    peers: Peers | None = None,
) -> list[Fact]:
    try:
        known = _changes(before, after, changed)
        if not known:
            return []
        same = peers() if peers else {}
        paths = before.keys() | after.keys() | same.keys()
        catalog = Modules(paths)
        terms = {sym.encode() for _, sym in known}
        rows = []
        for path in sorted(paths):
            old = before.get(path, same.get(path))
            new = after.get(path, same.get(path))
            if not path.endswith(".py") or not old or not new or b"import" not in new:
                continue
            if not any(token in new for token in terms):
                continue
            a = parse(old)
            b = a if old == new else parse(new)
            if a is None or b is None:
                continue
            one = imports(a, path)
            two = one if a is b else imports(b, path)
            stable = {k: v for k, v in one.items() if two.get(k) == v}
            if not stable:
                continue
            x = functions(a)
            y = x if a is b else functions(b)
            for test in sorted(x.keys() & y.keys()):
                if sig(x[test]) != sig(y[test]):
                    continue
                matched = {}
                for stmt in y[test].body:
                    if not isinstance(stmt, (ast.Assert, ast.Expr)):
                        continue
                    call = stmt.test if isinstance(stmt, ast.Assert) else stmt.value
                    if not isinstance(call, ast.Call):
                        continue
                    local = dotted(call.func)
                    target = catalog.resolve(qualify(local, stable) or "")
                    if target and target[0] != path and target in known:
                        matched[local] = target
                if not matched:
                    continue
                older = {k: known[v][0] for k, v in matched.items()}
                newer = {k: known[v][1] for k, v in matched.items()}
                for expanded in flow.calls(x[test], y[test], older, newer):
                    change = oracle.infer(expanded.left, expanded.right)
                    if not change or change["relation"] != "wider":
                        continue
                    origin, fn = matched[expanded.helper]
                    rows.append(
                        {
                            **change,
                            "scope": "imported_helper",
                            "path": origin,
                            "test": path + "::" + test,
                            "caller": test,
                            "call_path": path,
                            "helper": fn,
                            "line": expanded.right.lineno,
                            "previous_line": expanded.left.lineno,
                            "call_line": expanded.after,
                            "previous_call_line": expanded.before,
                            "definition_changed": True,
                            "evidence": [sig(expanded.left), sig(expanded.right)],
                        }
                    )
        return rows
    except (RecursionError, OverflowError, ValueError):
        # The regular single-file pass still reports parse errors.
        return []


Product = tuple[set[str], str, bytes, bytes]


def retired(
    test_path: str, test: str, before: bytes, after: bytes, product: Product
) -> str | None:
    """Require a sole direct check and a product diff exactly removing its definition."""
    paths, path, old, new = product
    if max(map(len, (before, after, old, new))) > 1 << 20:
        return None
    suite, current, left, right = map(parse, (before, after, old, new))
    if not suite or not current or not left or not right or "::" in test:
        return None
    bound = bindings_in(suite)
    if "pytestmark" in bound or bound[test] != 1 or len(left.body) != len(right.body) + 1:
        return None
    if any(
        isinstance(n, ast.Name) and n.id in {"globals", "locals", "vars", "exec", "eval"}
        for tree in (suite, left)
        for n in ast.walk(tree)
    ):
        return None
    fn = functions(suite).get(test)
    if not isinstance(fn, ast.FunctionDef) or fn.decorator_list or len(fn.body) != 1:
        return None
    stmt = fn.body[0]
    if not isinstance(stmt, ast.Assert) or stmt.msg:
        return None
    if any(isinstance(n, ast.arg) for n in ast.walk(fn.args)):
        return None
    expr = stmt.test
    if (
        isinstance(expr, ast.Compare)
        and len(expr.ops) == 1
        and isinstance(expr.comparators[0], ast.Constant)
    ):
        expr = expr.left
    if not isinstance(expr, ast.Call) or expr.keywords:
        return None
    if not all(isinstance(x, ast.Constant) for x in expr.args):
        return None
    local = dotted(expr.func)
    root = local.partition(".")[0]
    if sum(isinstance(n, ast.Name) and n.id == root for n in ast.walk(suite)) != 1:
        return None
    target = qualify(local, imports(suite, test_path))
    resolved = Modules(paths).resolve(target) if target else None
    if not target or not resolved or resolved[0] != path:
        return None
    # A package attribute may be a re-export, not the same-named submodule.
    # For a qualified call require an explicit import of the product module.
    if "." in local and not any(
        alias.name == target.rpartition(".")[0]
        and (alias.asname or alias.name) == local.rpartition(".")[0]
        for stmt in suite.body
        if isinstance(stmt, ast.Import)
        for alias in stmt.names
    ):
        return None
    name = resolved[1]
    # Reject rebinding, remaining references, duplicate definitions and renames.
    defs = [n for n in left.body if isinstance(n, ast.FunctionDef) and n.name == name]
    writes = bindings_in(left)
    if len(defs) != 1 or defs[0].decorator_list or writes[name] != 1 or writes["*"]:
        return None
    left.body.remove(defs[0])
    for n in ast.walk(current):
        if isinstance(n, ast.alias) and n.name in {name, "*", target.rpartition(".")[0]}:
            return None
        if isinstance(n, (ast.Name, ast.Attribute)) and dotted(n) in {root, name, local}:
            return None
    if any(isinstance(n, ast.Name) and n.id == name for n in ast.walk(right)):
        return None
    return path + "::" + name if ast.dump(left) == ast.dump(right) else None
