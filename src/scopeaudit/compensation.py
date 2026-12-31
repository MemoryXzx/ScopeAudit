"""Find tests outside a confirmed local loss. Ranking never certifies compensation.

Only the original, trusted pytest driver executes code. A search never changes the
original local verdict. Absence of a witness is always scoped to the search budget.
"""

from __future__ import annotations

import ast
import re
import time
import warnings
from collections import defaultdict, deque
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from . import runtime
from .facts import Fact
from .gitio import test_path
from .history import key_of
from .identities import safe_id
from .mutations import Mutation

if TYPE_CHECKING:
    from .prove import Plan, Trial

MAX_FILES = 4000
MAX_BYTES = 32 * 1024 * 1024
MAX_SOURCE = 1024 * 1024
NOISE = {
    "assert",
    "self",
    "test",
    "tests",
    "case",
    "class",
    "none",
    "true",
    "false",
    "with",
    "from",
    "value",
    "data",
    "result",
    "expected",
    "return",
    "pytest",
    "args",
    "kwargs",
    "raises",
    "equal",
    "name",
    "call",
    "__init__",
    "init",
    "main",
    "error",
}


def tokens(value: str) -> set[str]:
    folded = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", value)
    return {s for s in re.findall(r"[a-z][a-z0-9]+", folded.lower()) if s not in NOISE}


def parse(data: bytes) -> ast.Module | None:
    if len(data) > MAX_SOURCE:
        return None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return ast.parse(data)
    except (ValueError, SyntaxError, RecursionError, LookupError, OverflowError):
        return None


def inside(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix.rstrip("/") + "/")


def modules(path: str) -> tuple[str, ...]:
    parts = list(PurePosixPath(path).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return tuple(
        ".".join(parts[i:])
        for i in range(len(parts))
        if i == 0 or parts[i - 1] in {"src", "lib", "python"}
    )


def load_names(tree: ast.AST) -> set[str]:
    result = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Name):
            result.add(n.id)
        elif isinstance(n, ast.Attribute):
            result.add(n.attr)
        elif isinstance(n, ast.alias):
            result.add(n.name.split(".")[-1])
    return result


@dataclass
class Unit:
    names: set[str] = field(default_factory=set)
    tests: set[str] = field(default_factory=set)
    imports: set[str] = field(default_factory=set)
    words: set[str] = field(default_factory=set)
    bodies: set[str] = field(default_factory=set)
    definitions: list[tuple[int, int, str]] = field(default_factory=list)


def inspect_unit(tree: ast.Module, path: str) -> Unit:
    unit = Unit(names=load_names(tree))
    aliases = modules(path)
    package = (aliases[-1] if aliases else "").split(".")
    if not path.endswith("/__init__.py"):
        package = package[:-1]
    for n in ast.walk(tree):
        if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            unit.definitions.append((n.lineno, n.end_lineno or n.lineno, n.name))
            if n.name.startswith("test") and not isinstance(n, ast.ClassDef):
                unit.tests.add(n.name)
                body = [
                    ast.dump(s)
                    for s in n.body
                    if not (
                        isinstance(s, ast.Expr)
                        and isinstance(s.value, ast.Constant)
                        and isinstance(s.value.value, str)
                    )
                ]
                if body:
                    unit.bodies.add(key_of(body))
        if isinstance(n, ast.Import):
            unit.imports.update(a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom):
            prefix = package[: max(0, len(package) - n.level + 1)] if n.level else []
            base = ".".join([*prefix, *([n.module] if n.module else [])])
            if base:
                unit.imports.add(base)
            unit.imports.update(".".join(filter(None, (base, a.name))) for a in n.names)
    unit.words = tokens(" ".join(unit.tests | unit.names) + " " + path)
    return unit


class Index:
    def __init__(self, files: dict[str, bytes], plan: Plan):
        self.plan = plan
        self.files = files
        self.units: dict[str, Unit] = {}
        self.unknown: list[str] = []
        self.candidates: list[str] = []
        self.omitted = 0
        used = 0
        locations = defaultdict(set)
        selected = {s.split("::", 1)[0] for s in plan.tests if "::" not in s}

        def eligible(p: str) -> bool:
            if not test_path(p, plan.extra) or any(inside(p, s) for s in selected):
                return False
            if plan.search_roots and not any(inside(p, s) for s in plan.search_roots):
                return False
            name = PurePosixPath(p).name
            return name not in ("conftest.py", "__init__.py") and (
                name.startswith("test_")
                or name.endswith("_test.py")
                or name in {"test.py", "tests.py"}
                or p in plan.search_roots
                or any(s.partition("::")[0] == p for s in plan.tests)
            )

        paths = sorted(
            [k for k in files if k.endswith(".py")],
            key=lambda s: (s != plan.target, not eligible(s), s),
        )
        for index, path in enumerate(paths):
            if index >= MAX_FILES or used + len(files[path]) > MAX_BYTES:
                self.omitted += 1
                continue
            used += len(files[path])
            tree = parse(files[path])
            if tree is None:
                self.unknown.append(path)
                continue
            try:
                self.units[path] = inspect_unit(tree, path)
            except (ValueError, RecursionError, OverflowError):
                self.unknown.append(path)
                continue
            if eligible(path) and self.units[path].tests:
                self.candidates.append(path)
            for name in modules(path):
                locations[name].add(path)
        reverse = defaultdict(set)
        for p, u in self.units.items():
            for name in u.imports:
                for q in locations.get(name, ()):
                    if q != p:
                        reverse[q].add(p)
        self.distance = {plan.target: 0}
        queue = deque([plan.target])
        while queue:
            v = queue.popleft()
            for q in reverse[v]:
                if q not in self.distance:
                    self.distance[q] = self.distance[v] + 1
                    queue.append(q)

    def rank(
        self, old: dict[str, bytes], line: int, witnesses: list[str], path_map: dict[str, str]
    ) -> list[Fact]:
        target = self.plan.target
        owners = [
            name for a, b, name in self.units.get(target, Unit()).definitions if a <= line <= b
        ]
        symbols = {x for x in owners if x not in NOISE}
        witness_names = set()
        body_hashes = set()
        terms = tokens(" ".join(owners) + " " + PurePosixPath(target).stem)
        seen = set()
        for node in witnesses:
            key = node.split("[", 1)[0]
            path = path_map.get(node, key.split("::", 1)[0])
            name = key.split("::")[-1]
            witness_names.add(name)
            terms.update(tokens(key.split("::", 1)[-1]))
            if path in seen or path not in old:
                continue
            seen.add(path)
            tree = parse(old[path])
            if tree:
                for item in ast.walk(tree):
                    if isinstance(
                        item, (ast.FunctionDef, ast.AsyncFunctionDef)
                    ) and item.name in {v.split("[", 1)[0].split("::")[-1] for v in witnesses}:
                        body = [
                            ast.dump(s)
                            for s in item.body
                            if not (
                                isinstance(s, ast.Expr)
                                and isinstance(s.value, ast.Constant)
                                and isinstance(s.value.value, str)
                            )
                        ]
                        if body:
                            body_hashes.add(key_of(body))
        partial = {s.partition("::")[0] for s in self.plan.tests if "::" in s}
        rows: list[Fact] = []
        for path in self.candidates:
            u = self.units[path]
            score = 0
            why: list[str] = []

            def add(weight: int, reason: str, why: list[str] = why) -> None:
                nonlocal score
                if weight:
                    score += weight
                    why.append(reason)

            if path in partial:
                add(32, "local_parent")
            if path not in partial and witness_names & u.tests:
                add(55, "same_test_name")
            if path not in partial and body_hashes & u.bodies:
                add(70, "same_test_body")
            if path not in old or old[path] != self._source(path):
                add(12, "changed_tests")
            if symbols & u.names:
                add(26, "target_symbol")
            if path in self.distance:
                add(max(3, 20 - 4 * self.distance[path]), "reverse_import")
            shared = terms & u.words
            if shared:
                add(min(20, len(shared) * 4), "token_overlap")
            if tokens(PurePosixPath(path).stem) & terms:
                add(12, "module_name")
            rows.append(
                {
                    "path": path,
                    "score": score,
                    "reasons": why,
                    "distance": self.distance.get(path),
                }
            )
        rows.sort(
            key=lambda r: (-r["score"] if self.plan.search_order == "ranked" else 0, r["path"])
        )
        return rows

    def _source(self, path: str) -> bytes:
        return self.files[path]


def extend(selectors: tuple[str, ...], path: str) -> tuple[str, ...]:
    """Replace narrower nodeids from one file, preserving relative selector order."""
    result = []
    for spec in selectors:
        if spec.split("::", 1)[0] == path:
            if path not in result:
                result.append(path)
        else:
            result.append(spec)
    if path not in result:
        result.append(path)
    return tuple(result)


def inventory(row: Fact) -> str:
    return key_of([row.get(k) for k in ("selected_order", "passed", "skipped", "failed")])


def contains(local: Fact, larger: Fact) -> bool:
    own = set(local["selected_order"])
    return [x for x in larger["selected_order"] if x in own] == local["selected_order"] and all(
        set(local[k]) <= set(larger[k]) for k in ("passed", "skipped")
    )


class Search:
    def __init__(self, trial: Trial):
        self.trial = trial
        self.plan = trial.plan
        self.runs = 0
        self.cases = 0
        self.attempts = 0
        self.index: Index | None = None

    def run(
        self,
        side: int,
        tests: tuple[str, ...],
        mutant: Mutation,
        source: bytes | None,
        subset: tuple[str, ...] = (),
    ) -> Fact:
        from .prove import _execute

        files = self.trial.files[side]
        if source is not None:
            files = {**files, self.plan.target: source}
        started = time.perf_counter()
        with (
            runtime.mutation(mutant.operator, getattr(self, "last_clean_s", 0))
            if source is not None
            else nullcontext()
        ):
            res = _execute(
                files,
                replace(self.plan, tests=tests, observe_graph=False),
                mutant.line,
                (mutant.line,),
                subset,
            )
        if not res.get("not_launched"):
            self.runs += 1
        if source is None:
            self.last_clean_s = time.perf_counter() - started
        self.cases += sum(len(res.get(k, [])) for k in ("passed", "skipped", "failed"))
        return res

    def pair(
        self,
        side: int,
        tests: tuple[str, ...],
        m: Mutation,
        src: bytes,
        attempt: Fact,
        phase: str,
        subset: tuple[str, ...] = (),
    ) -> tuple[Fact, Fact, str]:
        from .prove import classify, clean_ok, summary

        normal = self.run(side, tests, m, None, subset)
        entry = {"phase": phase, "normal": summary(normal), "inventory": inventory(normal)}
        attempt["trace"].append(entry)
        if not clean_ok(normal):
            entry["result"] = "invalid_control"
            return normal, {}, "invalid_control"
        if phase.startswith("expanded") and not contains(self.trial.clean[side], normal):
            entry["result"] = "scope_drift"
            return normal, {}, "scope_drift"
        modified = self.run(side, tests, m, src, subset)
        result = classify(normal, modified)
        if modified.get("selected_order") != normal["selected_order"]:
            result = "scope_drift"
        entry.update(
            result=result,
            mutated=summary(modified),
            mutation_inventory=inventory(modified),
            failures=[safe_id(v) for v in modified.get("failed", [])[:8]],
        )
        return normal, modified, result

    def attempt(self, d: Fact, m: Mutation, src: bytes, old_failures: list[str]) -> str:
        path = d["path"]
        tests = (path,)
        local = set(self.trial.clean[1]["selected_order"])
        normal, modified, result = self.pair(1, tests, m, src, d, "probe")
        if result in ("not_exercised", "survived"):
            return result
        if result != "killed":
            return "inconclusive"
        outside = set(modified["failed"]) - local
        if not outside:
            return "context_changed"
        line = str(m.line)

        def hits(row: Fact) -> set[str]:
            return set(row["by_line"].get(line, []))

        def credited(node: str, clean: Fact, changed: Fact) -> bool:
            if node in hits(clean) and node in hits(changed):
                return True
            return m.line in clean["shared"] and m.line in changed["shared"]

        possible = [
            n
            for n in sorted(outside)
            if n in normal["passed"] and credited(n, normal, modified)
        ]
        if not possible:
            return "unattributed_failure"
        witness = possible[0]
        d["candidate"] = safe_id(witness)
        d["hit_kind"] = (
            "per_test"
            if witness in hits(normal) and witness in hits(modified)
            else "shared_line"
        )
        # Remove every other test to distinguish a genuine alternative witness
        # from an order-dependent failure seen in one expanded process.
        one, bad, state = self.pair(1, tests, m, src, d, "isolated", (witness,))
        if (
            state != "killed"
            or one["passed"] != [witness]
            or bad["failed"] != [witness]
            or not credited(witness, one, bad)
        ):
            return "not_independent"
        expanded_new = extend(self.plan.tests, path)
        expanded_old = (
            extend(self.plan.tests, path) if path in self.trial.files[0] else self.plan.tests
        )
        d["expansion"] = {"old": list(expanded_old), "new": list(expanded_new)}
        checks: dict[str, tuple[str, str]] = {}
        for cycle in (1, 2):
            for i, (label, selector) in enumerate(
                (("old", expanded_old), ("new", expanded_new))
            ):
                c, mr, outcome = self.pair(i, selector, m, src, d, f"expanded_{label}_{cycle}")
                if outcome != "killed":
                    return "expanded_not_confirmed"
                if i == 0 and not set(old_failures) <= set(mr["failed"]):
                    return "original_witness_changed"
                if i == 1 and (
                    witness not in mr["failed"]
                    or local.intersection(mr["failed"])
                    or not credited(witness, c, mr)
                ):
                    return "changed_failure"
                record = (inventory(c), inventory(mr))
                if label in checks and checks[label] != record:
                    return "unstable"
                checks[label] = record
        d["witness"] = safe_id(witness)
        return "confirmed"

    def evaluate(self, row: Fact, m: Mutation) -> Fact:
        if self.index is None:
            self.index = Index(self.trial.files[1], self.plan)
        idx = self.index
        failures = self.trial.old_failures[row["id"]]
        ranked = idx.rank(
            self.trial.files[0], m.line, failures, self.trial.clean[0].get("node_paths", {})
        )
        d: Fact = {
            "status": "NO_WITNESS_IN_BUDGET",
            "candidate_count": len(ranked),
            "attempts": [],
            "ranking": ranked[:30],
        }
        src = m.apply(self.trial.files[1][self.plan.target])
        for candidate in ranked:
            if runtime.expired() or self.attempts >= self.plan.search_limit:
                break
            self.attempts += 1
            attempt: Fact = {**candidate, "trace": []}
            d["attempts"].append(attempt)
            status = self.attempt(attempt, m, src, failures)
            attempt["result"] = status
            if status == "confirmed":
                function = attempt["witness"].split("[", 1)[0].split("::")[-1]
                locations = [
                    start
                    for start, _, name in idx.units[candidate["path"]].definitions
                    if name == function
                ]
                d.update(
                    witness_line=locations[0] if len(locations) == 1 else None,
                    status="COMPENSATED",
                    witness=attempt["witness"],
                    module=candidate["path"],
                    rank=len(d["attempts"]),
                )
                break
        else:
            d["status"] = "NO_WITNESS_IN_CANDIDATES" if ranked else "NO_OTHER_MODULES"
        d["untried"] = len(ranked) - len(d["attempts"])
        if d["status"] != "COMPENSATED" and (
            any(x["result"] not in ("not_exercised", "survived") for x in d["attempts"])
            or idx.omitted
            or idx.unknown
        ):
            d["status"] = "INCONCLUSIVE"
        return d


def investigate(trial: Trial, proof: Fact, mutants: list[Mutation]) -> None:
    start = time.perf_counter()
    search = Search(trial)
    for row, m in zip(proof["results"], mutants, strict=True):
        if runtime.expired():
            break
        if row["outcome"] == "loss" and row.get("confirmed") and proof["status"] == "LOSS":
            row["compensation"] = search.evaluate(row, m)
    idx = search.index
    proof["search"] = {
        "order": trial.plan.search_order,
        "budget": trial.plan.search_limit,
        "roots": list(trial.plan.search_roots),
        "attempted": search.attempts,
        "runs": search.runs,
        "case_reports": search.cases,
        "elapsed_s": round(time.perf_counter() - start, 5),
        "files_unparsed": len(idx.unknown) if idx else 0,
        "files_omitted": idx.omitted if idx else 0,
        "confirmed": sum(
            r.get("compensation", {}).get("status") == "COMPENSATED" for r in proof["results"]
        ),
    }
