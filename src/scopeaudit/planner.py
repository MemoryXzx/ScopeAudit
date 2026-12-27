"""A bounded static call graph and deterministic mutation budget allocation.

Planning never imports the reviewed code. An edge is a hypothesis about the
test target, not execution evidence. Replay still requires clean controls.
"""

from __future__ import annotations

import ast
from collections import Counter, deque
from dataclasses import dataclass, field

from . import edits, targeted
from .alignment import subject
from .facts import Fact, dotted, number
from .gitio import InputError, relative, test_path
from .links import Modules, imports, parse, qualify
from .mutations import Mutation, generate
from .prove import ReplayPair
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


def unit(content: bytes, path: str) -> Unit | None:
    tree = parse(content)
    if not tree:
        return None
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
    return Unit(tree, imports(tree, path, strict=False), defs, functions(tree))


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

    def summary(self) -> Fact:
        return {
            "target": self.target,
            "function": self.function,
            "depth": self.depth,
            "index": self.index if self.edit is None else None,
            **(
                {"return_values": [self.edit["input"], self.edit["output"]]}
                if self.edit
                else {}
            ),
            "score": self.score,
            "reasons": self.reasons,
            "selectors": sorted(self.selectors),
            "evidence": sorted(self.evidence),
            **self.mutation.summary(),
        }


class Planner:
    def __init__(
        self, pair: ReplayPair, extra: tuple[str, ...], operator: str, depth: int = MAX_DEPTH
    ) -> None:
        self.pair = pair
        self.operator = operator
        self.extra = extra
        self.depth = depth
        self.legacy_weights = False
        self.targeted = False
        self.return_ids: dict[tuple[str, int, int, int], int] = {}
        self.modules = Modules(pair.new.keys() | pair.old.keys())
        self.units: dict[tuple[str, bool], Unit | None] = {}
        self.mutants: dict[str, list[Mutation]] = {}
        self.choices: dict[tuple[str, int, str], Choice] = {}
        self.truncated = False
        self.unresolved: list[Fact] = []
        self.failures: set[str] = set()

    def module(self, path: str, prior: bool = False) -> Unit | None:
        if path not in (self.pair.old if prior else self.pair.new):
            return None
        if self.pair.new.get(path) == self.pair.old.get(path):
            prior = False
        key = path, prior
        if key not in self.units:
            if len(self.units) >= MAX_FILES:
                self.truncated = True
                return None
            u = unit((self.pair.old if prior else self.pair.new)[path], path)
            if not u:
                self.failures.add(path)
            self.units[key] = u
        return self.units[key]

    def resolve(
        self, path: str, u: Unit, name: str, aliases: dict[str, str], prior: bool
    ) -> Location | None:
        if name in u.definitions or name + ".__init__" in u.definitions:
            return path, name
        qualified = qualify(name, aliases)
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
            if symbol in mod.definitions or symbol + ".__init__" in mod.definitions:
                return hit
            nxt = qualify(symbol, mod.names)
            if not nxt:
                return hit
            qualified = nxt
        return None

    def edges(
        self, path: str, fn: Function, u: Unit, owner: str, prior: bool
    ) -> list[tuple[Location, ast.Call]]:
        aliases = {
            **u.names,
            **imports(ast.Module(body=fn.body, type_ignores=[]), path, strict=False),
        }
        objects: dict[str, Location] = {}
        for stmt in fn.body:
            if (
                isinstance(stmt, ast.Assign)
                and len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)
                and isinstance(stmt.value, ast.Call)
            ):
                key = stmt.targets[0].id
                ref = self.resolve(path, u, dotted(stmt.value.func), aliases, prior)
                if ref:
                    module, symbol = ref
                    unit = self.module(module, prior)
                    if (
                        unit
                        and "." in symbol
                        and (factory_fn := unit.definitions.get(symbol))
                        and targeted.class_factory(factory_fn)
                    ):
                        ref = (module, symbol.rpartition(".")[0])
                    objects[key] = ref
        refs = []
        for call in _calls(fn):
            name = dotted(call.func)
            first, _, method = name.partition(".")
            link = None
            if first in {"self", "cls"} and owner and method:
                link = (path, owner + "." + method)
            elif first in objects and method:
                p, cls = objects[first]
                link = (p, cls + "." + method)
            elif isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Call):
                factory = self.resolve(path, u, dotted(call.func.value.func), aliases, prior)
                if factory:
                    link = (factory[0], factory[1] + "." + call.func.attr)
            elif name:
                link = self.resolve(path, u, name, aliases, prior)
            if link:
                refs.append((link, call))
        return refs

    def targeted_returns(
        self, path: str, symbol: str, fn: Function, signal: Fact, sel: str
    ) -> None:
        if test_path(path, self.extra) or path not in self.pair.new:
            return
        data = self.pair.new[path]
        for rank, item in enumerate(targeted.return_sites(fn, path, data, signal["bounds"])):
            if len(self.choices) >= MAX_CHOICES:
                self.truncated = True
                break
            ident = path, item["site"], item["input"], item["output"]
            i = self.return_ids.setdefault(ident, -1 - len(self.return_ids))
            k = path, i, sel
            if k not in self.choices:
                try:
                    mut = edits.mutation(path, data, item)
                except InputError:
                    continue
                self.choices[k] = Choice(
                    path,
                    i,
                    mut,
                    symbol,
                    0,
                    242 - rank,
                    ["direct_call", "changed_assertion", "integer_contrast"],
                    edit=item,
                )
            self.choices[k].evidence.add(signal["id"])
            self.choices[k].selectors.add(sel)

    def consider(
        self,
        location: Location,
        fn: Function,
        signal: Fact,
        sel: str,
        depth: int,
        values: set[int | float],
        near: bool,
    ) -> None:
        path, symbol = location
        if test_path(path, self.extra) or path not in self.pair.new:
            return
        if path not in self.mutants:
            try:
                self.mutants[path] = generate(self.pair.new[path], operator=self.operator)
            except (InputError, RecursionError, OverflowError, ValueError):
                self.failures.add(path)
                self.mutants[path] = []
        # Match a literal input only to a comparison on the mutation's line.
        comparisons = {
            n.lineno: literals(n) for n in ast.walk(fn) if isinstance(n, ast.Compare)
        }
        for i, mut in enumerate(self.mutants[path]):
            if not fn.lineno <= mut.line <= (fn.end_lineno or fn.lineno):
                continue
            if len(self.choices) >= MAX_CHOICES:
                self.truncated = True
                break
            reasons = ["direct_call" if depth == 0 else "transitive_call"]
            weight = 80 if signal["severity"] == "high" or signal["direction"] else 44
            if near:
                reasons.append("changed_assertion")
                weight += 28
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
            weight = max(1, weight - 16 * depth)
            key = path, i, sel
            if key not in self.choices:
                self.choices[key] = Choice(path, i, mut, symbol, depth, weight, reasons)
            c = self.choices[key]
            c.evidence.add(signal["id"])
            c.selectors.add(sel)
            if weight > c.score:
                c.score, c.reasons, c.function, c.depth = weight, reasons, symbol, depth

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
        for prior, u in ((True, a), (False, b)):
            fn = u.tests.get(test)
            if not fn:
                continue
            line = signal.get("previous_call_line" if prior else "call_line") or signal.get(
                "old_line" if prior else "line"
            )
            owner = test.partition("::")[0] if "::" in test else ""
            pending: deque[tuple[Location, int, set[int | float], bool]] = deque()
            observed = set()
            if (
                self.targeted
                and self.operator == "default"
                and signal.get("bounds")
                and not signal.get("helper")
            ):
                observed = {
                    subject(n)
                    for n in targeted.body_nodes(fn)
                    if isinstance(n, (ast.Assert, ast.Expr)) and n.lineno == line
                }
            for loc, call in self.edges(path, fn, u, owner, prior):
                near = bool(line and call.lineno <= line <= (call.end_lineno or call.lineno))
                if call in observed:
                    parent = self.module(loc[0], prior)
                    if parent and (function := parent.definitions.get(loc[1])):
                        self.targeted_returns(*loc, function, signal, sel)
                pending.append((loc, 0, literals(call), near))
            seen: set[tuple[Location, bool]] = set()
            visits = 0
            while pending:
                if visits >= MAX_NODES:
                    self.truncated = True
                    break
                visits += 1
                loc, hops, args, near = pending.popleft()
                p, key = loc
                node = self.module(p, prior)
                if not node:
                    continue
                if key not in node.definitions:
                    key += ".__init__"
                candidate = node.definitions.get(key)
                if not candidate:
                    continue
                self.consider((p, key), candidate, signal, sel, hops, args, near)
                if ((p, key), near) in seen or hops >= self.depth:
                    continue
                seen.add(((p, key), near))
                for child, stmt in self.edges(
                    p, candidate, node, key.rpartition(".")[0], prior
                ):
                    pending.append((child, hops + 1, args | literals(stmt), near))
        if before_count == len(self.choices) and not any(
            signal["id"] in c.evidence for c in self.choices.values()
        ):
            skip("no_supported_target")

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
            self.route(sig)
        covered: set[str] = set()
        frequencies: Counter[tuple[str, str]] = Counter()
        selected: list[Choice] = []
        queue = list(self.choices.values())
        while queue and len(selected) < limit:

            def priority(c: Choice) -> tuple[float, str, int]:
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
                return (-value if order != "path" else 0.0, c.target, c.index)

            best = min(queue, key=priority)
            selected.append(best)
            queue.remove(best)
            covered.update(best.evidence)
            frequencies[best.target, best.function] += 1
        return selected
