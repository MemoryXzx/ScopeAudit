"""One static hop from a direct test call to a changed helper in a test module."""

from __future__ import annotations

import ast
from collections.abc import Callable

from . import flow, oracle
from .facts import Fact, dotted, sig
from .links import Modules, imports, parse, qualify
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
