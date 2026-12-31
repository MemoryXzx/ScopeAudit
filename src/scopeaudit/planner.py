"""A bounded static call graph and deterministic mutation budget allocation.

Planning never imports the reviewed code. An edge is a hypothesis about the
test target, not execution evidence. Replay still requires clean controls.
"""

from __future__ import annotations

import ast
from bisect import bisect_left, bisect_right
from collections import Counter, deque
from dataclasses import dataclass, field, replace
from functools import cached_property

from . import contrasts, delta, differential, edits, portfolio, site_faults, slicing
from .alignment import subject
from .contrastive import Contrast
from .directed import drift
from .facts import Fact, dotted, number
from .gitio import InputError, relative, test_path
from .links import Modules, imports, parse, qualify
from .localinfo import bindings_in
from .mutations import Mutation, generate
from .prove import ReplayPair
from .provenance import (
    Link,
    Origins,
    Slice,
    assignments,
    dependencies,
    removed_checks,
    result_values,
    upstream,
)
from .source_index import Preview
from .witness import functions

Function = ast.FunctionDef | ast.AsyncFunctionDef
Location = tuple[str, str]
MAX_SIGNALS = 128
MAX_NODES = 96
MAX_FILES = 120
MAX_CHOICES = 6000
MAX_DEPTH = 2


@dataclass
class Unit:
    tree: ast.Module
    names: dict[str, str]
    definitions: dict[str, Function]
    tests: dict[str, Function]
    classes: dict[str, ast.ClassDef]
    rewritten: bool = False

    @cached_property
    def field_builtins_available(self) -> bool:
        # An injected numeric guard must not call a project binding.
        return not ({"type", "int", "float", "*"} & bindings_in(self.tree).keys())


def unit(content: bytes, path: str) -> Unit | None:
    tree = parse(content)
    if not tree:
        return None
    from .assertions import may_rewrite, normalize

    rewritten = may_rewrite(tree)
    if rewritten:
        normalize(tree)
    defs: dict[str, Function] = {}
    ambiguous = set()

    def add(name: str, fn: Function) -> None:
        if name in defs:
            ambiguous.add(name)
        defs[name] = fn

    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            add(stmt.name, stmt)
        elif isinstance(stmt, ast.ClassDef):
            for member in stmt.body:
                if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    add(stmt.name + "." + member.name, member)
    for key in ambiguous:
        del defs[key]
    return Unit(
        tree,
        imports(tree, path, strict=False),
        defs,
        functions(tree),
        {c.name: c for c in tree.body if isinstance(c, ast.ClassDef)},
        rewritten,
    )


def traced_function(unit: Unit, qualname: str, lines: set[int]) -> Function | None:
    """Resolve a nested runtime symbol only when one lexical definition fits."""
    if qualname in unit.definitions:
        return unit.definitions[qualname]
    if "." not in qualname:
        return None
    # Walk immediate lexical owners. A generated or ambiguous qualname
    # never justifies binding an unrelated definition by its last name.
    scope: ast.Module | ast.ClassDef | Function = unit.tree
    names = qualname.split(".")
    while names:
        if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
            names.pop(0) != "<locals>" or not names
        ):
            return None
        name = names.pop(0)
        if not name.isidentifier():
            return None
        matches = [
            s
            for s in scope.body
            if isinstance(s, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and s.name == name
        ]
        if len(matches) != 1:
            return None
        scope = matches[0]
    if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)) and all(
        scope.lineno <= n <= (scope.end_lineno or scope.lineno) for n in lines
    ):
        return scope
    return None


def _calls(fn: Function) -> list[ast.Call]:
    """Exclude the decorator, type annotations, and nested function bodies."""
    pending: list[ast.AST] = list(reversed(fn.body))
    result = []
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(node, ast.Call):
            result.append(node)
        pending.extend(reversed(list(ast.iter_child_nodes(node))))
    return result


def literals(node: ast.AST) -> set[float | int]:
    return {
        v
        for n in ast.walk(node)
        if isinstance(n, (ast.Constant, ast.UnaryOp)) and (v := number(n)) is not None
    }


@dataclass
class Choice:
    target: str
    index: int
    mutation: Mutation
    function: str
    depth: int
    score: int
    reasons: list[str]
    edit: Fact | None = None
    selectors: set[str] = field(default_factory=set)
    evidence: set[str] = field(default_factory=set)
    chain: tuple[str, ...] = ()

    preview_rank: int | None = None

    def identity(self) -> tuple[str, int, int, bytes, tuple[str, ...]]:
        m = self.mutation
        return self.target, m.start, m.end, m.replacement, tuple(sorted(self.selectors))

    def summary(self) -> Fact:
        return {
            "target": self.target,
            "function": self.function,
            **({"preview_rank": self.preview_rank} if self.preview_rank is not None else {}),
            "depth": self.depth,
            "index": self.index if self.edit is None else None,
            **(
                {"return_values": [self.edit["input"], self.edit["output"]]}
                if self.edit and "input" in self.edit
                else {}
            ),
            "score": self.score,
            "reasons": self.reasons,
            "chain": list(self.chain),
            "selectors": sorted(self.selectors),
            "evidence": sorted(self.evidence),
            **self.mutation.summary(),
        }


class Planner:
    def __init__(
        self,
        pair: ReplayPair | Preview,
        extra: tuple[str, ...],
        operator: str,
        depth: int = MAX_DEPTH,
    ) -> None:
        self.pair = pair
        self.operator = operator
        self.extra = extra
        self.depth = depth
        self.legacy_weights = False
        self.hints = site_faults.Hints()
        self.removed = False
        self.targeted = False
        self.unreached = 0
        self.traces: dict[tuple[str, str], dict[Location, set[int]]] = {}
        self.enhanced = True
        self.use_slice = True
        self.use_behavior = True
        self.use_portfolio = True
        self.use_local = True
        self.locals: dict[tuple[tuple[str, str], Location], list[portfolio.Point]] = {}
        self.projection: tuple[frozenset[str], frozenset[int]] = (frozenset(), frozenset())
        self.flows: dict[
            tuple[Function, frozenset[str], frozenset[int]], slicing.Footprint
        ] = {}
        self.call_sites: dict[tuple[tuple[str, str], Location], set[tuple[Location, int]]] = {}
        self.jumps: dict[tuple[tuple[str, str], Location], set[int]] = {}
        self.semantic = True
        self.allocate = True
        self.contrasts: dict[tuple[tuple[str, str], Location], Contrast] = {}
        self.static_slots: int | None = None
        self.retention: Fact = {}
        self.trace_outputs: set[tuple[tuple[str, str], Location]] = set()
        self.one_sided: set[tuple[tuple[str, str], Location]] = set()
        self.deltas: dict[tuple[tuple[str, str], Location], delta.Delta] = {}
        self.trace_routes: dict[tuple[tuple[str, str], Location], tuple[Location, ...]] = {}
        self.return_ids: dict[tuple[str, int, str, str, str], int] = {}
        self.modules = Modules(pair.new.keys() | pair.old.keys())
        self.units: dict[tuple[str, bool], Unit | None] = {}
        self.mutants: dict[str, list[Mutation]] = {}
        self._lines: dict[str, list[int]] = {}
        self.write_cache: dict[Function, dict[str, ast.expr]] = {}
        self.alias_cache: dict[Function, dict[str, str]] = {}
        self._bindings: dict[Function, set[ast.expr]] = {}
        self._edges: dict[
            tuple[str, Function, str, bool, Location | None], list[tuple[Link, ast.Call]]
        ] = {}
        self._comparisons: dict[Function, dict[int, set[float | int]]] = {}
        self._reexports: dict[tuple[str, str, bool], str | None] = {}
        self._sites: dict[
            tuple[Function, tuple[object, ...], bool, bool],
            tuple[dict[int, tuple[int, str]], list[tuple[Fact, int]]],
        ] = {}

        self.choices: dict[tuple[str, int, str], Choice] = {}
        self.truncated = False
        self.unresolved: list[Fact] = []
        self.failures: set[str] = set()

    def module(self, path: str, prior: bool = False) -> Unit | None:
        if path not in (self.pair.old if prior else self.pair.new):
            return None
        if isinstance(self.pair, Preview):
            if self.pair.new.paths.get(path) == self.pair.old.paths.get(path):
                prior = False
        elif self.pair.new.get(path) == self.pair.old.get(path):
            prior = False
        key = path, prior
        if key not in self.units:
            if len(self.units) >= MAX_FILES:
                self.truncated = True
                return None
            try:
                u = unit((self.pair.old if prior else self.pair.new)[path], path)
            except InputError:
                u = None
                self.truncated = True
            if not u:
                self.failures.add(path)
            self.units[key] = u
        return self.units[key]

    def reexport(self, path: str, u: Unit, symbol: str, prior: bool) -> str | None:
        key = path, symbol, prior
        if key not in self._reexports:
            self._reexports[key] = self._exported(path, u, symbol, prior)
        return self._reexports[key]

    def _exported(self, path: str, u: Unit, symbol: str, prior: bool) -> str | None:
        """Resolve one public name across a bounded set of explicit star sources.

        Keep only a unique local origin. An opaque or conflicting export cannot
        justify guessing which object is used.
        """
        first, dot, rest = symbol.partition(".")
        if not first.isidentifier() or first.startswith("_"):
            return None
        stars = [
            n
            for n in u.tree.body
            if isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names)
        ]
        if not 1 <= len(stars) <= 16 or any(
            isinstance(n, ast.Name) and n.id == first and isinstance(n.ctx, ast.Store)
            for stmt in u.tree.body
            for n in ast.iter_child_nodes(stmt)
        ):
            return None
        candidates = set()
        for star in stars:
            explicit = ast.ImportFrom(
                module=star.module, level=star.level, names=[ast.alias(name=first)]
            )
            q = imports(ast.Module(body=[explicit], type_ignores=[]), path, strict=False).get(
                first
            )
            hit = self.modules.resolve(q) if q else None
            if not q or not hit or hit[0] == path:
                return None
            mod = self.module(hit[0], prior)
            if not mod:
                return None
            exports = [
                n.value
                for n in mod.tree.body
                if isinstance(n, ast.Assign) and any(dotted(t) == "__all__" for t in n.targets)
            ]
            if exports:
                if len(exports) != 1 or not isinstance(exports[0], (ast.Tuple, ast.List)):
                    return None
                if not any(
                    isinstance(v, ast.Constant) and v.value == first for v in exports[0].elts
                ):
                    continue
            if first in mod.definitions or first in mod.classes:
                candidates.add(q + dot + rest)
            elif first in mod.names:
                candidates.add(mod.names[first] + dot + rest)
        return next(iter(candidates)) if len(candidates) == 1 else None

    def resolve(
        self, path: str, u: Unit, name: str, aliases: dict[str, str], prior: bool
    ) -> Location | None:
        if name in u.classes or name in u.definitions or name + ".__init__" in u.definitions:
            return path, name
        qualified = qualify(name, aliases) or self.reexport(path, u, name, prior)
        if not qualified:
            return None
        seen = set()
        for _ in range(3):
            hit = self.modules.resolve(qualified)
            if not hit or hit in seen:
                return None
            seen.add(hit)
            p, symbol = hit
            mod = self.module(p, prior)
            if not mod:
                return None
            if (
                symbol in mod.classes
                or symbol in mod.definitions
                or symbol + ".__init__" in mod.definitions
            ):
                return hit
            nxt = qualify(symbol, mod.names) or self.reexport(p, mod, symbol, prior)
            if not nxt:
                return hit
            qualified = nxt
        return None

    def edges(
        self,
        path: str,
        fn: Function,
        owner: str,
        prior: bool,
        focus: Slice | None = None,
        *,
        receiver: Location | None = None,
    ) -> list[tuple[Link, ast.Call]]:
        # Repeated checks frequently reach the same implementation. A focused
        # edge list depends on its assertion slice and must never be shared.
        key = path, fn, owner, prior, receiver
        if focus is None and key in self._edges:
            return self._edges[key]
        scope = Origins(self, path, prior, owner)
        scope.receiver = receiver
        edges = []
        for call in sorted(
            _calls(fn), key=lambda c: (not focus or c not in focus.calls, c.lineno)
        )[:MAX_NODES]:
            link = scope.call(path, fn, call, owner)
            if link:
                edges.append((link, call))
            if (
                dotted(call.func) in {"pytest.raises", "self.assertRaises"}
                and len(call.args) >= 2
            ):
                obj = call.args[1]
                pseudo = ast.copy_location(
                    ast.Call(func=obj, args=call.args[2:], keywords=call.keywords), call
                )
                if cb := scope.call(path, fn, pseudo, owner):
                    edges.append((Link(cb.target, cb.via + ("callback",)), call))
        if focus:
            for arg in (*fn.args.args, *fn.args.kwonlyargs):
                if arg.arg not in focus.sources or arg.arg in {"self", "cls"}:
                    continue
                scope.object(
                    path, fn, ast.copy_location(ast.Name(id=arg.arg, ctx=ast.Load()), fn), owner
                )
                if item := scope.fixture_edges.get(arg.arg):
                    edges.append(item)
            for expr in sorted(focus.observed, key=lambda n: (n.lineno, n.col_offset)):
                if (isinstance(expr, ast.Attribute)) and (
                    base := scope.object(path, fn, expr.value, owner)
                ):
                    prop = scope.member(base, expr.attr)
                    if (
                        prop
                        and (pmod := self.module(prop.target[0], prior))
                        and (fun := pmod.definitions.get(prop.target[1]))
                    ) and any(dotted(d) == "property" for d in fun.decorator_list):
                        getter = ast.copy_location(
                            ast.Call(func=expr, args=[], keywords=[]), expr
                        )
                        focus.observed.add(getter)
                        edges.append((Link(prop.target, prop.via + ("property",)), getter))
                        break
        if focus is None:
            self._edges[key] = edges
        return edges

    def targeted_returns(
        self,
        path: str,
        symbol: str,
        fn: Function,
        signal: Fact,
        sel: str,
        checks: tuple[ast.stmt | None, ast.stmt | None],
        chain: tuple[str, ...],
        via: tuple[str, ...],
        hops: int,
    ) -> None:
        if test_path(path, self.extra) or path not in self.pair.new:
            return
        data = self.pair.new[path]
        for rank, item in enumerate(
            contrasts.faults(fn, path, data, signal, *checks, semantic=self.semantic)
        ):
            if len(self.choices) >= MAX_CHOICES or rank >= 8:
                self.truncated = True
                break
            ident = path, item["site"], item["operator"], item["before"], item["after"]
            i = self.return_ids.setdefault(ident, -1 - len(self.return_ids))
            k = path, i, sel
            if k not in self.choices:
                try:
                    mut = edits.mutation(path, data, item)
                except InputError:
                    continue
                types = [
                    "transitive_call" if hops else "direct_call",
                    "changed_assertion",
                    "semantic_boundary"
                    if item["operator"] in ("extend-length", "reduce-length", "bound-offset")
                    else "integer_contrast"
                    if item["operator"] == "integer-return"
                    else "predicate_contrast",
                    *via,
                ]
                self.choices[k] = Choice(
                    path,
                    i,
                    mut,
                    symbol,
                    hops,
                    242 - rank - hops * 12,
                    list(dict.fromkeys(types)),
                    edit=item,
                    chain=chain,
                )
            self.choices[k].evidence.add(signal["id"])
            self.choices[k].selectors.add(sel)

    def footprint(self, fn: Function) -> slicing.Footprint:
        if not self.use_slice or not self.targeted:
            return slicing.Footprint()
        fields, slots = self.projection
        key = fn, fields, slots
        if key not in self.flows:
            if len(self.flows) >= 256:
                self.truncated = True
                return slicing.Footprint(limited=True)
            self.flows[key] = slicing.trace(fn, fields, slots)
        return self.flows[key]

    def consider(
        self,
        location: Location,
        fn: Function,
        signal: Fact,
        sel: str,
        depth: int,
        values: set[int | float],
        near: bool,
        via: tuple[str, ...],
        chain: tuple[str, ...],
    ) -> None:
        path, symbol = location
        if test_path(path, self.extra) or path not in self.pair.new:
            return
        if path not in self.mutants:
            try:
                data = self.pair.new[path]
                # Reuse the parsed head unless an assertion-library rewrite
                # could have changed the tree. The catalogue must stay byte-exact.
                unit_ = self.units.get((path, False))
                raw = unit_.tree if unit_ and not unit_.rewritten else None
                self.mutants[path] = generate(data, operator=self.operator, _parsed=raw)
            except (InputError, RecursionError, OverflowError, ValueError):
                self.failures.add(path)
                self.mutants[path] = []
            self._lines[path] = [m.line for m in self.mutants[path]]
        ranks: dict[int, tuple[int, str]] = {}
        if self.targeted and self.operator == "default":
            from itertools import islice

            data = self.pair.new[path]
            hint_key = (
                frozenset(self.hints.options),
                frozenset(self.hints.reads),
                self.hints.warns,
                self.hints.rounding,
                self.hints.field_offset,
            )
            site_key = fn, hint_key, near, self.removed
            cached = self._sites.get(site_key)
            if cached is None:
                hints = self.hints
                if hints.field_offset:
                    unit_ = self.module(path)
                    if not unit_ or not unit_.field_builtins_available:
                        hints = replace(hints, field_offset=None)
                cached = (
                    site_faults.relevance(fn, self.hints),
                    list(
                        islice(
                            site_faults.faults(fn, path, data, hints, near, self.removed),
                            13,
                        )
                    ),
                )
                if len(self._sites) < 512:
                    self._sites[site_key] = cached
            ranks, sites = cached
            for rank, (item, score) in enumerate(sites):
                if len(self.choices) >= MAX_CHOICES or rank >= 12:
                    self.truncated = True
                    break
                ident = path, item["site"], item["operator"], item["before"], item["after"]
                edit_idx = self.return_ids.setdefault(ident, -1 - len(self.return_ids))
                edit_key = path, edit_idx, sel
                if edit_key not in self.choices:
                    try:
                        change = edits.mutation(path, data, item)
                    except InputError:
                        continue
                    why = ["transitive_call" if depth else "direct_call", "input_flow", *via]
                    if item["operator"] == "output-field-offset":
                        why.append("semantic_boundary")
                    self.choices[edit_key] = Choice(
                        path,
                        edit_idx,
                        change,
                        symbol,
                        depth,
                        score - 12 * depth,
                        list(dict.fromkeys(why)),
                        edit=item,
                        chain=chain,
                    )
                self.choices[edit_key].selectors.add(sel)
                self.choices[edit_key].evidence.add(signal["id"])
        # Match a literal input only to a comparison on the mutation's line.
        if values and fn not in self._comparisons:
            self._comparisons[fn] = {
                n.lineno: literals(n) for n in ast.walk(fn) if isinstance(n, ast.Compare)
            }
        footprint = self.footprint(fn) if near else slicing.Footprint()
        comparisons = self._comparisons.get(fn, {})
        lines = self._lines[path]
        for i in range(
            bisect_left(lines, fn.lineno), bisect_right(lines, fn.end_lineno or fn.lineno)
        ):
            mut = self.mutants[path][i]
            if len(self.choices) >= MAX_CHOICES:
                self.truncated = True
                break
            reasons = ["direct_call" if depth == 0 else "transitive_call"]
            weight = 80 if signal["severity"] == "high" or signal["direction"] else 44
            if near:
                reasons.append("changed_assertion")
                weight += 28
            reasons.extend(r for r in via if r not in reasons)
            if "slice" in via:
                weight += 23
            if self.targeted and near and "return_flow" in via:
                weight += 18
            if path in self.pair.product_changes:
                reasons.append("changed_module")
                weight += 12
            if mut.operator in {"equality", "boundary"}:
                # Prefer a boundary only when there is a concrete link to
                # this test or this predicate. Fall back to source order
                # within a function instead of rewarding every comparison.
                if self.legacy_weights:
                    weight += 12
                if values & comparisons.get(mut.line, set()):
                    reasons.append("input_at_boundary")
                    weight += 75
            if (
                signal["direction"] in {"offset", "order", "tolerance", "offset_equality"}
                and mut.operator == "boundary"
            ):
                weight += 14
                reasons.append("matching_operator")
            if self.legacy_weights and mut.operator == "condition":
                weight -= 5
            if mut.line in ranks:
                bonus, reason = ranks[mut.line]
                weight += bonus
                reasons.append(reason)
            credit, cause = footprint.score(mut.line, mut.column)
            if credit:
                weight += credit if credit > 90 else credit // 6
                reasons.append(cause)
            weight = max(1, weight - 16 * depth)
            key = path, i, sel
            if key not in self.choices:
                self.choices[key] = Choice(
                    path, i, mut, symbol, depth, weight, reasons, chain=chain
                )
            c = self.choices[key]
            c.evidence.add(signal["id"])
            c.selectors.add(sel)
            if weight > c.score:
                c.score, c.reasons, c.function, c.depth = weight, reasons, symbol, depth
                c.chain = chain

    def route(self, signal: Fact) -> None:
        path = str(signal.get("call_path") or signal["path"])
        test = signal.get("caller", signal["test"])

        def skip(reason: str) -> None:
            self.unresolved.append(
                {
                    "path": path,
                    "test": test,
                    "reason": reason,
                    "rule": signal["rule"],
                    "id": signal["id"],
                }
            )

        if (
            not test
            or not path.endswith(".py")
            or path not in self.pair.old
            or path not in self.pair.new
            or path.startswith(("-", "@"))
        ):
            skip("no_shared_test_file")
            return
        a, b = self.module(path, True), self.module(path)
        if not a or not b:
            skip("unreadable_test")
            return
        both = test in a.tests and test in b.tests
        sel = path + "::" + test if both else path
        relative(path)
        before_count = len(self.choices)
        owner = test.partition("::")[0] if "::" in test else ""
        left_line = signal.get("previous_call_line") or signal.get("old_line")
        right_line = signal.get("call_line") or signal.get("line")
        left = (
            dependencies(a.tests[test], left_line)
            if test in a.tests
            else Slice(set(), set(), set(), None)
        )
        right = (
            dependencies(b.tests[test], right_line)
            if test in b.tests
            else Slice(set(), set(), set(), None)
        )
        if self.targeted and signal["rule"] == "test_removed" and test in a.tests:
            left = removed_checks(a.tests[test])
        if signal["rule"] == "assertion_removed":
            right = Slice(set(), set(), set(), None)
            right_line = None
        self.hints = site_faults.Hints()
        self.removed = signal["rule"] == "test_removed"
        self.projection = (
            slicing.observations(a.tests[test], left_line, self.removed)
            if self.targeted and self.use_slice and test in a.tests
            else (frozenset(), frozenset())
        )
        if self.targeted:
            for unit, focus in ((a, left), (b, right)):
                if test in unit.tests:
                    self.hints.update(
                        unit.tests[test],
                        focus,
                        self.removed,
                        semantic=self.enhanced and bool(self.traces),
                    )
        checks = (left.check, right.check)
        if self.targeted and self.semantic and left.check and right.check:
            field_read = subject(left.check)
            if isinstance(field_read, ast.Attribute):
                template = drift(*checks)
                if template and template[0] == "bound-offset":
                    self.hints.field_offset = (field_read.attr, template[1])
        scored: set[
            tuple[Location, int, frozenset[int | float], bool, bool, tuple[str, ...]]
        ] = set()
        for prior, u, slice_, line in (
            (True, a, left, left_line),
            (False, b, right, right_line),
        ):
            fn = u.tests.get(test)
            if not fn:
                continue
            pending: deque[
                tuple[
                    Location,
                    int,
                    set[int | float],
                    bool,
                    tuple[str, ...],
                    tuple[str, ...],
                    bool,
                    Location | None,
                ]
            ] = deque()
            for link, call in self.edges(path, fn, owner, prior, slice_):
                on_line = bool(line and call.lineno <= line <= (call.end_lineno or call.lineno))
                observed = (
                    call in slice_.observed
                    or "callback" in link.via
                    or isinstance(slice_.check, ast.With)
                    and call in slice_.calls
                )
                via = link.via
                if call in slice_.calls and not on_line:
                    via += ("slice",)
                near = on_line or observed or call in slice_.calls
                pending.append(
                    (
                        link.target,
                        0,
                        literals(call),
                        near,
                        via,
                        (path + "::" + test,),
                        observed,
                        link.receiver,
                    )
                )
            seen: set[tuple[Location, bool, bool, Location | None]] = set()
            visits = 0
            while pending:
                if visits >= MAX_NODES:
                    self.truncated = True
                    break
                visits += 1
                loc, hops, args, near, via, chain, observed, receiver = pending.popleft()
                p, key = loc
                node = self.module(p, prior)
                if not node:
                    continue
                if key not in node.definitions:
                    key += ".__init__"
                candidate = node.definitions.get(key)
                if not candidate:
                    continue
                chain = (*chain, p + "::" + key)
                # Traverse either revision but only emit sites from the
                # implementation used by the paired replay.
                head = self.module(p)
                impl = head.definitions.get(key) if head else None
                # Both traversals rank the same head function and check pair.
                score_key = (p, key), hops, frozenset(args), near, observed, via
                if (
                    score_key not in scored
                    and impl
                    and observed
                    and self.targeted
                    and self.operator == "default"
                    and not signal.get("helper")
                ):
                    self.targeted_returns(p, key, impl, signal, sel, checks, chain, via, hops)
                if impl and score_key not in scored:
                    self.consider((p, key), impl, signal, sel, hops, args, near, via, chain)
                    scored.add(score_key)
                marker = ((p, key), near, observed, receiver)
                if marker in seen or hops >= self.depth:
                    continue
                seen.add(marker)
                if candidate not in self._bindings:
                    if candidate not in self.write_cache:
                        self.write_cache[candidate] = assignments(candidate)
                    bindings = self.write_cache[candidate]
                    self._bindings[candidate] = {
                        upstream(expr, bindings) for expr in result_values(candidate)
                    }
                returns = self._bindings[candidate]
                for child, stmt in self.edges(
                    p, candidate, key.rpartition(".")[0], prior, receiver=receiver
                ):
                    pending.append(
                        (
                            child.target,
                            hops + 1,
                            args | literals(stmt),
                            near,
                            via + child.via + (("return_flow",) if stmt in returns else ()),
                            chain,
                            observed and stmt in returns,
                            child.receiver,
                        )
                    )
        trace_key = sel, signal["id"]
        if self.targeted and trace_key in self.traces:
            for (where, name), hits in sorted(self.traces[trace_key].items()):
                mod = self.module(where)
                if not mod:
                    continue
                target = traced_function(mod, name, hits)
                if not target:
                    continue
                route = self.trace_routes.get((trace_key, (where, name)), ((where, name),))
                path_nodes = (path + "::" + test, *(p + "::" + symbol for p, symbol in route))
                via = ("traced", "nested_call") if len(route) > 1 else ("traced",)
                producer = (trace_key, (where, name)) in self.trace_outputs
                if producer and self.operator == "default" and not signal.get("helper"):
                    self.targeted_returns(
                        where, name, target, signal, sel, checks, path_nodes, ("traced",), 0
                    )
                self.consider(
                    (where, name),
                    target,
                    signal,
                    sel,
                    len(route) - 1,
                    set(),
                    True,
                    via,
                    path_nodes,
                )
                proof = self.deltas.get((trace_key, (where, name)))
                footprint = self.footprint(target)
                branch_lines = (
                    self.jumps.get((trace_key, (where, name)), set())
                    if self.use_behavior
                    else set()
                )
                # Require a real caller site inside a value or control slice.
                bridge = False
                if self.use_slice and len(route) > 1:
                    parent = route[-2]
                    parent_unit = self.module(parent[0])
                    caller_lines = {
                        n
                        for loc2, n in self.call_sites.get((trace_key, (where, name)), ())
                        if loc2 == parent
                    }
                    if parent_unit and caller_lines:
                        parent_fn = traced_function(parent_unit, parent[1], caller_lines)
                        bridge = bool(
                            parent_fn
                            and any(self.footprint(parent_fn).score(n)[0] for n in caller_lines)
                        )
                if proof and self.operator == "default":
                    data = self.pair.new[where]
                    suggestions = sorted(
                        delta.faults(target, where, data, proof, self.hints),
                        key=lambda r: -(r[1] + proof.bonus(r[0]["site"])[0]),
                    )
                    extra_edits: list[tuple[Fact, int]] = []
                    profile = self.contrasts.get((trace_key, (where, name)))
                    if self.enhanced and profile:
                        from .contrastive import faults

                        if not self.semantic:
                            from .directed import legacy

                            profile = legacy(profile)

                        extra_edits = sorted(
                            faults(target, where, data, proof, profile, self.hints),
                            key=lambda x: (-x[1], x[0]["site"]),
                        )[:8]
                    if self.use_behavior and self.enhanced:
                        extra_edits += sorted(
                            differential.faults(
                                target, where, data, proof, branch_lines, footprint, profile
                            ),
                            key=lambda e: (-e[1], e[0]["site"]),
                        )[:6]
                    if self.use_local and self.enhanced:
                        points = self.locals.get((trace_key, (where, name)), [])
                        extra_edits += sorted(
                            portfolio.probes(target, where, data, points, footprint),
                            key=lambda e: (-e[1], e[0]["site"]),
                        )[:6]
                    for pos, (edit, score) in enumerate(suggestions[:12] + extra_edits):
                        paired = pos >= min(len(suggestions), 12)
                        if len(self.choices) >= MAX_CHOICES:
                            self.truncated = True
                            break
                        try:
                            changed = edits.mutation(where, data, edit)
                        except InputError:
                            continue
                        if paired:
                            score = max(400, 535 + score - 11 * (len(route) - 1)) + (
                                30 if proof.anchored else 0
                            )
                        ident = (
                            where,
                            changed.line,
                            changed.operator,
                            edit["before"],
                            edit["after"],
                        )
                        code = self.return_ids.setdefault(ident, -1 - len(self.return_ids))
                        k = (where, code, sel)
                        if k not in self.choices:
                            evidence_kind = (
                                "profile_effect"
                                if changed.operator.startswith(("input-", "output-", "local-"))
                                else "branch_effect"
                                if changed.operator == "pin-branch"
                                else "structural_edit"
                            )
                            self.choices[k] = Choice(
                                where,
                                code,
                                changed,
                                name,
                                len(route) - 1,
                                score,
                                [
                                    *via,
                                    "observed_expression",
                                    *(["contrast_fault", evidence_kind] if paired else []),
                                ],
                                chain=path_nodes,
                                edit=edit,
                            )
                        self.choices[k].selectors.add(sel)
                        self.choices[k].evidence.add(signal["id"])
                literal_lines = (
                    delta.literal_guards(target, self.hints)
                    if proof and proof.one_sided
                    else set()
                )
                for c in self.choices.values():
                    if (
                        (c.target, c.function) != (where, name)
                        or sel not in c.selectors
                        or signal["id"] not in c.evidence
                        or c.mutation.line not in hits
                    ):
                        continue
                    if "traced" not in c.reasons:
                        c.reasons.append("traced")
                    if len(route) > 1 and "nested_call" not in c.reasons:
                        c.reasons.append("nested_call")
                    c.chain = path_nodes
                    if "coverage_ranked" in c.reasons:
                        continue
                    c.reasons.append("coverage_ranked")
                    bonus, reasons = (
                        proof.bonus(c.mutation.line) if proof else (0, ["line_reached"])
                    )
                    c.reasons.extend(reasons)
                    added, origin = footprint.score(c.mutation.line, c.mutation.column)
                    if added and origin not in c.reasons:
                        c.reasons.append(origin)
                        c.score += min(added, 90) if added > 90 else added // 7
                    if added and bridge:
                        c.score += 28 if added > 90 or c.mutation.line in branch_lines else 4
                        c.reasons.append("caller_expression")
                    if self.use_behavior and c.mutation.operator == "pin-branch":
                        # A shown edge difference is stronger evidence than
                        # proximity to a return or an incidental helper call.
                        c.score += 64
                    if c.mutation.line in branch_lines:
                        c.score += (
                            144
                            if c.mutation.operator
                            in {
                                "boundary",
                                "equality",
                                "boolean",
                                "drop-alternative",
                                "truth-instead-of-null",
                            }
                            else 64
                        )
                        c.reasons.append("decision_contrast")
                    if c.mutation.operator == "condition" and c.mutation.line in literal_lines:
                        c.reasons.append("matched_literal")
                        bonus += 116
                    if producer and "line_reached" in reasons:
                        c.reasons.append("observed_output")
                    if "contrast_fault" in c.reasons:
                        c.score += 36 if "observed_output" in c.reasons else 0
                    else:
                        c.score += bonus + (280 if "observed_output" in c.reasons else 70)
        if before_count == len(self.choices) and not any(
            signal["id"] in c.evidence for c in self.choices.values()
        ):
            skip("no_supported_target")

    def _static_preview(self, signals: list[Fact], limit: int) -> list[Choice]:
        """Recreate the actual preview order before adding any dynamic weight."""
        baseline = Planner(self.pair, self.extra, self.operator, self.depth)
        baseline.use_slice = self.use_slice
        baseline.use_behavior = self.use_behavior
        baseline.use_portfolio = self.use_portfolio
        baseline.use_local = self.use_local
        baseline.semantic = self.semantic
        baseline.allocate = self.allocate
        picks = baseline.select(signals, limit)
        # A fresh index preserves the static module budget. Avoid copying
        # choices or mutable trace state back into the dynamic plan.
        return picks

    def select(self, signals: list[Fact], limit: int, order: str = "adaptive") -> list[Choice]:
        self.legacy_weights = order == "ranked"
        self.targeted = order == "adaptive"
        self.return_ids.clear()
        self.choices.clear()
        self.unresolved.clear()
        pending = sorted(
            [s for s in signals if s["severity"] in {"high", "review"}],
            key=lambda x: (not x.get("priority"), x["path"], x["test"], x.get("line") or 0),
        )
        if len(pending) > MAX_SIGNALS:
            self.truncated = True
        for sig in pending[:MAX_SIGNALS]:
            try:
                self.route(sig)
            except (RecursionError, OverflowError, ValueError, InputError):
                self.failures.add(sig["path"])
                self.truncated = True
        covered: set[str] = set()
        frequencies: Counter[tuple[str, str]] = Counter()
        selected: list[Choice] = []
        self.unreached = 0
        self.retention = {}
        queue = []
        for c in self.choices.values():
            if self.traces:
                # Only filter inside a positively identified function. An
                # absent trace is not evidence that a line was unexecuted.
                coverage = [
                    self.traces.get((selector, alert), {}).get((c.target, c.function))
                    for selector in sorted(c.selectors)
                    for alert in sorted(c.evidence)
                ]
                if coverage and all(
                    lines and c.mutation.line not in lines for lines in coverage
                ):
                    self.unreached += 1
                    continue
            queue.append(c)
        quota = (
            self.static_slots
            if self.static_slots is not None
            else (max(1, limit // 4) if limit >= 2 else 0)
        )
        reserve: dict[tuple[str, int, int, bytes, tuple[str, ...]], int] = {}
        if self.traces and self.targeted and quota:
            preview = self._static_preview(signals, limit)
            keys = {c.identity(): i for i, c in enumerate(preview, 1)}
            for c in queue:
                ident = c.identity()
                # An earlier-only line cannot yield a strict paired result.
                # Keep it in the ordinary queue for coverage diagnostics.
                if ident in keys and "lost_line" not in c.reasons:
                    reserve[ident] = keys[ident]
                    c.preview_rank = keys[ident]
            self.retention = {
                "requested": quota,
                "preview": len(keys),
                "eligible": len(reserve),
            }
        covered_ranks: list[int] = []
        rejected_edits = 0
        while queue and len(selected) < limit:

            def priority(c: Choice) -> tuple[float, int, str, int]:
                # Prefer unplanned findings and diverse functions, then
                # amortize clean controls within one target + test pair.
                gain = len(c.evidence - covered)
                value = (c.score + 40 * min(gain, 4)) / (
                    1
                    + 0.28 * frequencies[c.target, c.function]
                    - (
                        0.08
                        if any(
                            x.target == c.target and x.selectors == c.selectors
                            for x in selected
                        )
                        else 0
                    )
                )
                if (
                    order == "adaptive"
                    and not gain
                    and any(
                        (x.target, x.mutation.line, x.selectors)
                        == (c.target, c.mutation.line, c.selectors)
                        for x in selected
                    )
                ):
                    value *= 0.72
                if self.allocate and self.traces and order == "adaptive":
                    # A strict pair requires both suites to exercise the edit.
                    # Avoid variants with identical evidence from one transform.
                    if "lost_line" in c.reasons:
                        value *= 0.22
                    if "semantic_boundary" in c.reasons:
                        value *= 1.25
                    if "contrast_fault" in c.reasons:
                        value *= 1.28
                    if (
                        not gain
                        and "contrast_fault" in c.reasons
                        and any(
                            x.mutation.operator == c.mutation.operator
                            and x.mutation.operator
                            in {
                                "drop-alternative",
                                "unset-observed-field",
                                "truth-instead-of-null",
                            }
                            for x in selected
                        )
                    ):
                        value *= 0.41
                    if not gain and any(
                        x.target == c.target
                        and x.mutation.operator == c.mutation.operator
                        and x.function == c.function
                        for x in selected
                    ):
                        value *= 0.72
                    if self.use_portfolio:
                        value *= portfolio.weight(c, selected, gain)
                depth = c.depth if self.traces and order == "adaptive" else 0
                return (-value if order != "path" else 0.0, depth, c.target, c.index)

            # An earlier-only line can explain a coverage change, yet the
            # strict replay requires both sides to reach the fault. Reserve
            # one slot for a shared alternative in a diverging function.
            best = min(queue, key=priority)
            if (
                len(selected) == limit - 1
                and selected
                and any("lost_line" in c.reasons or "lost_edge" in c.reasons for c in selected)
                and not any("shared_alternative" in c.reasons for c in selected)
            ):
                alternatives = [c for c in queue if "shared_alternative" in c.reasons]
                if alternatives:
                    best = min(alternatives, key=lambda c: (-c.score, priority(c)))
                    if not reserve or len(covered_ranks) >= quota or best.identity() in reserve:
                        best.reasons.append("paired_probe")
            if (
                reserve
                and len(covered_ranks) < quota
                and limit - len(selected) <= quota - len(covered_ranks)
            ):
                options = [c for c in queue if c.identity() in reserve]
                if options:
                    # Prefer a different function in the preview over another
                    # copy of a path that the traced choices already cover.
                    best = min(
                        options,
                        key=lambda c: (
                            not bool(c.evidence - covered),
                            frequencies[c.target, c.function],
                            reserve[c.identity()],
                        ),
                    )
                    best.reasons.append("static_kept")
            if "contrast_fault" in best.reasons:
                from .contrastive import valid

                if not valid(best.mutation.apply(self.pair.new[best.target])):
                    queue.remove(best)
                    rejected_edits += 1
                    if rejected_edits >= 16:
                        self.truncated = True
                        queue = [c for c in queue if "contrast_fault" not in c.reasons]
                    continue
            if reserve and best.identity() in reserve:
                covered_ranks.append(reserve[best.identity()])
            selected.append(best)
            queue.remove(best)
            if self.traces:
                ident = best.identity()
                queue = [c for c in queue if c.identity() != ident]
            covered.update(best.evidence)
            frequencies[best.target, best.function] += 1
        if self.retention:
            self.retention.update(kept_ranks=sorted(covered_ranks), kept=len(covered_ranks))
        return selected
