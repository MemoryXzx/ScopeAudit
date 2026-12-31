"""Advisory omission ranking. Never prune a test based on its cost or a name match."""

from __future__ import annotations

import ast
import math
import re
import warnings
from collections import Counter
from pathlib import Path

from .evidence import digest, valid
from .facts import Fact
from .gitio import InputError, read_disk

MAX_CASES = 4096
LIMIT = 100
STRATEGIES = ("adaptive", "legacy", "no-cost", "no-context", "no-diversity", "no-family", "rc1")
_NOISE = frozenset(
    [
        "for",
        "and",
        "the",
        "with",
        "from",
        "import",
        "test",
        "assert",
        "none",
        "true",
        "false",
        "class",
        "self",
        "else",
        "try",
        "return",
        "not",
        "def",
        "elif",
        "str",
        "len",
        "int",
        "this",
        "that",
        "new",
        "get",
        "set",
        "dict",
        "list",
        "result",
        "value",
    ]
)
_WORD = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|[0-9]+|[^\W\d_]+", re.UNICODE)


def _words(text: str) -> set[str]:
    return {
        s.lower() for s in _WORD.findall(text[:8192]) if len(s) >= 3 and s.lower() not in _NOISE
    }


def _contexts(
    root: Path, watched: Fact, details: Fact, changes: dict[str, set[int]]
) -> dict[str, int]:
    """Bounded lexical overlap between changed expressions and the checks that observe them.

    Only read paths pinned by this run. No source, test parameters or tokens leave this step.
    """
    budget = 4 << 20

    def source(path: str) -> str:
        nonlocal budget
        if not valid(path) or not path.endswith(".py") or not watched.get(path) or budget <= 0:
            return ""
        try:
            data = read_disk(root, path)
            budget -= len(data)
            if len(data) > 1 << 20 or budget < 0 or digest(data) != watched[path]:
                return ""
            return data.decode("utf-8-sig")
        except (OSError, InputError, UnicodeError):
            return ""

    if len(details) < 2 or len(details) > MAX_CASES or len(changes) > 32:
        return {}
    focus = {}
    for path, nums in sorted(changes.items()):
        if not nums or len(nums) > 96:
            continue
        lines = source(path).split("\n")
        focus[path] = _words(
            " ".join(
                lines[i - 1].split("#", 1)[0][:360] for i in sorted(nums) if 0 < i <= len(lines)
            )
        )
    if not any(focus.values()):
        return {}
    byfile: dict[str, dict[int, str]] = {}
    for case in details:
        file = case.partition("::")[0]
        byfile.setdefault(file, {})
    if len(byfile) > 48:
        return {}
    result = {}
    for file in sorted(byfile):
        text = source(file)
        if not text:
            continue
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                unit = ast.parse(text)
        except (SyntaxError, ValueError, RecursionError, OverflowError):
            continue
        # Ambiguous duplicate function names have no lexical tie breaker.
        tests: dict[str, ast.FunctionDef | ast.AsyncFunctionDef | None] = {}
        for node in ast.walk(unit):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                tests[node.name] = node if node.name not in tests else None
        rows = text.split("\n")
        tokens: dict[str, set[str]] = {}
        for case, paths in details.items():
            if case.partition("::")[0] != file:
                continue
            name = case.partition("[")[0].rsplit("::", 1)[-1]
            fn = tests.get(name)
            if not fn:
                continue
            if name not in tokens:
                block = rows[fn.lineno - 1 : min(fn.end_lineno or fn.lineno, fn.lineno + 128)]
                tokens[name] = _words(" ".join(x.split("#", 1)[0][:256] for x in block))
            words = set().union(*(focus.get(p, set()) for p in paths))
            matches = len(words & tokens[name]) + 2 * len(words & _words(name))
            if matches:
                result[case] = min(matches, 12)
    return result


def signals(
    root: Path, watched: Fact, order: Fact, index: Fact, changes: dict[str, set[int]]
) -> Fact:
    """Build compact scheduling evidence. Old, missing and damaged timing rows are neutral."""
    cases = order["candidates"]
    times = index.get("cost_ms", {})
    if len(cases) > MAX_CASES or not isinstance(times, dict):
        return {}
    costs = {
        c: times[c]
        for c in order["file_candidates"]
        if type(times.get(c)) is int and 0 < times[c] <= 3600000
    }
    if not costs or not any(k in costs for k in cases) or len(costs) > MAX_CASES:
        return {}
    hits = order.get("hit_lines", {})
    relevance = _contexts(root, watched, hits, changes)
    # Nearby branch footprints can distinguish tests tied on a single common line.
    context: dict[str, list[int]] = {}
    volume: Counter[str] = Counter()
    for file_no, (f, nums) in enumerate(sorted(changes.items())):
        if not nums or len(nums) > 96:
            continue
        for case, visited in index.get("visits", {}).get(f, {}).items():
            if case not in hits or f not in hits[case]:
                continue
            neighbours = sorted({i for n in hits[case][f] for i in range(max(1, n - 4), n + 5)})
            index_set = set(visited)
            volume[case] += len(index_set)
            context.setdefault(case, []).extend((file_no, min(8, len(visited).bit_length())))
            context.setdefault(case, []).append(
                sum(1 << i for i, n in enumerate(neighbours) if n in index_set)
            )
    # Dense identifiers are local to a report. Never store source or parameter values.
    signatures: dict[tuple[int, ...], int] = {}
    groups = {
        k: signatures.setdefault(tuple(v), len(signatures) + 1) for k, v in context.items()
    }
    return {"cost_ms": costs, "semantic": relevance, "group": groups, "volume": dict(volume)}


def rank(
    legacy: list[str],
    hits: Fact,
    affinity: Fact,
    features: Fact,
    workers: list[str],
    strategy: str = "adaptive",
) -> list[str]:
    """Greedy residual coverage with diminishing credit for repeated paths and families."""
    if strategy not in STRATEGIES:
        raise InputError("Unknown priority strategy")
    if strategy == "legacy" or not features or len(legacy) < 2:
        return list(legacy)
    costs = features["cost_ms"]
    durations = sorted(costs.values())
    typical = max(1, durations[len(durations) // 2]) if durations else 1
    group = features["group"]
    semantic = features["semantic"]
    indirect = set(workers)
    families = {c: c.partition("[")[0] for c in legacy}
    positions = {
        c: tuple((f, n) for f, ls in hits.get(c, {}).items() for n in ls)[:48] for c in legacy
    }
    counts = Counter(v for values in positions.values() for v in values)
    rarity = {v: 1 / math.sqrt(c) for v, c in counts.items()}
    groups = Counter(group.values())
    # A family with a common impacted path and heterogeneous deeper calls
    # should not be penalized twice for sharing a name and its setup.
    members = Counter(families[c] for c in legacy if "[" in c and positions[c])
    volume = features.get("volume", {})
    breadth: dict[str, tuple[int, int]] = {}
    for c in legacy:
        family = families[c]
        n = volume.get(c, 0)
        lo, hi = breadth.get(family, (n, n))
        breadth[family] = (min(lo, n), max(hi, n))
    cluster: dict[str, float] = {}
    repeats: Counter[tuple[str, int]] = Counter()
    used: Counter[int] = Counter()
    tried: Counter[str] = Counter()
    base: dict[str, float] = {}
    for case in legacy:
        tokens = min(6, affinity.get(case, 0))
        context = 0 if strategy == "no-context" else semantic.get(case, 0)
        factor = 1.0
        if strategy != "no-cost":
            # A soft prior with a floor: a slow test can still have unique evidence.
            # Avoid turning a one-millisecond rounding or startup difference
            # into a twofold penalty. This floor affects priority, not accounting.
            scale = typical if strategy == "rc1" else max(5, typical)
            factor = min(1.75, 1 + 0.19 * math.log2(max(1, costs.get(case, typical) / scale)))
        g = group.get(case, 0)
        variety = 0.0 if not g or strategy == "no-diversity" else 1.4 / math.sqrt(groups[g])
        family = families[case]
        amount = members[family]
        weight = 0.0
        boost = 0.0
        if (
            amount >= 3
            and amount * 4 >= len(legacy)
            and strategy not in ("no-family", "no-diversity", "rc1")
        ):
            lo, hi = breadth[family]
            share = amount / len(legacy)
            # Estimate how much of the affected region is explored beyond
            # shared setup. Ignore trivial differences in the observed size.
            depth = 0.0
            if hi - lo >= max(3, hi // 8) and lo > 0:
                depth = (volume.get(case, lo) - lo) / (hi - lo)
            weight = min(0.92, share + (0.3 if tokens or context else 0.0))
            boost = weight * (0.65 + depth * 1.6)
            variety *= 1 - 0.75 * weight
        cluster[case] = weight
        base[case] = (
            1 + 0.55 * tokens + 0.8 * math.log2(1 + context) + variety + boost
        ) / factor
    pool = [c for c in legacy if c not in indirect and positions[c]]
    chosen: list[str] = []
    residuals: dict[tuple[tuple[str, int], ...], float] = {}
    for _ in range(min(len(pool), LIMIT)):
        residuals.clear()

        def score(c: str) -> float:
            if strategy == "no-diversity":
                return base[c] * len(positions[c])
            ls = positions[c]
            if ls not in residuals:
                residuals[ls] = sum((0.3 + rarity[pos]) / (1 + repeats[pos]) for pos in ls)
            residual = residuals[ls]
            return (
                base[c]
                * (1 + residual)
                / (
                    1
                    + (1 - cluster[c])
                    * (0.32 * tried[families[c]] + 0.16 * used[group.get(c, 0)])
                )
            )

        pick = max(pool, key=score)
        pool.remove(pick)
        chosen.append(pick)
        repeats.update(positions[pick])
        tried[families[pick]] += 1
        used[group.get(pick, 0)] += 1
    chosen_set = set(chosen)
    sequence = iter(
        chosen
        + [c for c in legacy if positions[c] and c not in chosen_set and c not in indirect]
    )
    # Preserve legacy slots for file fallbacks and worker handoffs.
    return [next(sequence) if positions[c] and c not in indirect else c for c in legacy]


def plan(
    report: Fact, strategy: str, limit: int, budget: int | None, include_deferred: bool = False
) -> Fact:
    """Estimate two passes of test time. No hard deadline or claim about unobserved fixtures."""
    if strategy not in STRATEGIES or not 1 <= limit <= LIMIT:
        raise InputError("Invalid strategy or test budget")
    legacy: list[str] = (
        report["legacy_order"] if "legacy_order" in report else report["candidates"]
    )
    features = report.get("schedule", {})
    queue = rank(
        legacy,
        report.get("hit_lines", {}),
        report.get("name_matches", {}),
        features,
        report.get("untraced_workers", []),
        strategy,
    )
    if include_deferred:
        queue.extend(report.get("deferred", []))
    costs = features.get("cost_ms", {})
    if budget is not None and (budget <= 0 or not costs):
        raise InputError("A positive time budget needs a fresh timed baseline")
    chosen: list[str] = []
    spend = 0
    unknown = 0
    for case in queue:
        if len(chosen) >= limit:
            break
        if case not in costs:
            unknown += 1
            if budget is not None:
                continue
        cost = 2 * costs.get(case, 0)
        if budget is not None and cost + spend > budget:
            continue
        spend += cost
        chosen.append(case)
    return {
        "strategy": strategy if features else "legacy",
        "budget_ms": budget,
        "estimated_case_ms": spend if not unknown else None,
        "estimated_known_ms": spend,
        "unknown_costs": unknown,
        "planned": chosen,
        "families": [
            {"members": k, "chosen": selected, "partial": spread}
            for k, selected, spread in breakdown(queue, chosen)
        ],
    }


def breakdown(queue: list[str], chosen: list[str]) -> list[tuple[int, int, bool]]:
    counts = Counter(c.partition("[")[0] for c in queue if "[" in c)
    selected = Counter(c.partition("[")[0] for c in chosen if "[" in c)
    return [(counts[f], n, n < counts[f]) for f, n in selected.items() if counts[f] >= 3]
