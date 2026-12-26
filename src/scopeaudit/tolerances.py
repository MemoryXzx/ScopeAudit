"""Conservative comparisons for pytest.approx without importing pytest."""

from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Container
from functools import cached_property
from typing import Any

from .localinfo import bindings_in
from .meaning import _scalar

Profile = dict[str, Any]
DEFAULT = frozenset({"pytest.approx"})


def names(module: ast.Module, bound: frozenset[str]) -> Container[str]:
    """Resolve only direct imports with no competing binding in the file."""
    imported = {}
    for item in module.body:
        if isinstance(item, ast.ImportFrom) and item.level == 0 and item.module == "pytest":
            for name in item.names:
                if name.name == "approx":
                    alias = name.asname or name.name
                    imported[alias] = alias
        elif isinstance(item, ast.Import):
            for mod in item.names:
                if mod.name == "pytest":
                    alias = mod.asname or mod.name
                    imported[alias] = alias + ".approx"
    if "*" in bound:
        return frozenset()
    result = set(DEFAULT) if "pytest" not in bound else set()
    if not imported:
        return frozenset(result)
    return _LazyNames(module, imported, result)


class _LazyNames:
    """Defer a full shadowing audit until a possible approx call is actually seen.

    The container is local to one pass. It never escapes into a report or the
    editor cache. No global table holds modules or original text.
    """

    def __init__(self, module: ast.Module, imports: dict[str, str], defaults: set[str]) -> None:
        self.module = module
        self.imports = imports
        self.defaults = defaults
        self.candidates = defaults | set(imports.values())

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and key in self.candidates and key in self.verified

    @cached_property
    def verified(self) -> frozenset[str]:
        module, imported = self.module, self.imports
        result = self.defaults.copy()
        count = bindings_in(module)
        # Re-importing the same function/module (including inside another
        # function) is not a competing binding. Aliases to other objects are.
        identical: Counter[str] = Counter()
        for node in ast.walk(module):
            if isinstance(node, ast.Import):
                for item_name in node.names:
                    key = item_name.asname or item_name.name
                    if item_name.name == "pytest" and imported.get(key) == key + ".approx":
                        identical[key] += 1
            elif (
                isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "pytest"
            ):
                for item_name in node.names:
                    key = item_name.asname or item_name.name
                    if item_name.name == "approx" and imported.get(key) == key:
                        identical[key] += 1
        result.update(name for key, name in imported.items() if count[key] == identical[key])
        for n in ast.walk(module):
            if (
                isinstance(n, ast.Attribute)
                and isinstance(n.value, ast.Name)
                and n.attr == "approx"
                and isinstance(n.ctx, (ast.Store, ast.Del))
            ):
                result.discard(n.value.id + ".approx")
        return frozenset(result)


def profile(call: ast.Call) -> Profile | None:
    """Model plain numeric reference values, never run expressions."""
    if len(call.args) != 1 or not isinstance(
        call.args[0], (ast.Name, ast.Attribute, ast.Subscript, ast.Constant, ast.UnaryOp)
    ):
        return None
    reference = call.args[0]
    fixed = _scalar(reference)
    if fixed is None and isinstance(reference, (ast.Constant, ast.UnaryOp)):
        return None
    opts: dict[str, int | float] = {}
    nan = False
    seen = set()
    for kw in call.keywords:
        name = kw.arg
        if name not in ("rel", "abs", "nan_ok") or name in seen:
            return None
        seen.add(name)
        if name == "nan_ok":
            if not isinstance(kw.value, ast.Constant) or type(kw.value.value) is not bool:
                return None
            nan = kw.value.value
        elif not (isinstance(kw.value, ast.Constant) and kw.value.value is None):
            n = _scalar(kw.value)
            if n is None or n < 0:
                return None
            opts[name] = n
    # pytest disables the relative tolerance when only abs is set.
    a = opts.get("abs", 1e-12)
    r = opts.get("rel", 0 if "abs" in opts else 1e-6)
    if fixed is not None:
        # For a finite reference, only the effective radius matters. nan_ok
        # cannot change the acceptance of any observation in that case.
        return {"absolute": max(a, r * abs(fixed)), "relative": 0, "nan": False}
    return {"absolute": a, "relative": r, "nan": nan}


def direction(a: Profile | None, b: Profile | None) -> str | None:
    if a is None or b is None:
        return None
    up = any(a[k] < b[k] for k in a)
    down = any(a[k] > b[k] for k in a)
    if up and down:
        return "mixed"
    if up or down:
        return "wider" if up else "narrower"
    return "no_difference_found"


def _call(node: ast.expr, allowed: Container[str]) -> ast.Call | None:
    if not isinstance(node, ast.Call):
        return None
    fn = node.func
    if isinstance(fn, ast.Name):
        return node if fn.id in allowed else None
    if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name):
        return node if fn.value.id + "." + fn.attr in allowed else None
    return None


def compare(
    a: tuple[str, ast.expr, ast.expr],
    b: tuple[str, ast.expr, ast.expr],
    before: Container[str],
    after: Container[str],
) -> Profile | None:
    if a[0] != "Eq" or b[0] != "Eq":
        return None
    for x, y, other_a, other_b in ((a[1], b[1], a[2], b[2]), (a[2], b[2], a[1], b[1])):
        u, v = _call(x, before), _call(y, after)
        if not (
            u
            and v
            and len(u.args) == len(v.args) == 1
            and ast.dump(u.args[0]) == ast.dump(v.args[0])
        ):
            continue
        if ast.dump(other_a) != ast.dump(other_b):
            continue
        first, last = profile(u), profile(v)
        state = direction(first, last)
        if state and first and last:
            nan = first["nan"] != last["nan"]
            return {
                "family": "tolerance",
                "relation": state,
                "assumption": "pytest_approx_nan_reference" if nan else "pytest_numeric_approx",
                "tolerance_before": first,
                "tolerance_after": last,
            }
    return None


def unittest_tolerance(call: ast.Call) -> tuple[str, int | float] | None:
    """unittest compares rounded differences or an explicit delta, never pytest's relative radius."""
    if not 2 <= len(call.args) <= 5 or any(isinstance(x, ast.Starred) for x in call.args):
        return None
    options = {k.arg: k.value for k in call.keywords}
    if set(options) - {"delta", "places", "msg"}:
        return None
    if ("places" in options and len(call.args) >= 3) or (
        "delta" in options and len(call.args) >= 5
    ):
        return None
    places = call.args[2] if len(call.args) >= 3 else options.get("places")
    delta = call.args[4] if len(call.args) >= 5 else options.get("delta")
    if isinstance(places, ast.Constant) and places.value is None:
        places = None
    if isinstance(delta, ast.Constant) and delta.value is None:
        delta = None
    if delta is not None:
        n = _scalar(delta)
        return ("delta", n) if places is None and n is not None and n >= 0 else None
    if places is None:
        return ("places", 7)
    n = _scalar(places)
    return ("places", n) if type(n) is int and -300 <= n <= 300 else None
