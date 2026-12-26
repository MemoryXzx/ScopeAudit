"""Plan batches from clean execution costs only. No outcomes or reference labels."""

from __future__ import annotations

from collections import Counter
from functools import cache
from math import isfinite

from .facts import Fact

WINDOW = 8
USE_BUDGET = True
# Reserve for inconclusive subsets. This is a fixed margin, not a fitted probability.
RESERVE = 0.10


def decompose(clean: Fact) -> tuple[float, float, str]:
    """Factor startup and the scalable protocol gap without an extra calibration run.

    pytest report durations omit dispatch, per-item instrumentation and reporting.
    Attribute the in-loop residual to selected count, not to each process launch.
    Use v0.5's upper bound if timing samples are incomplete or clocks disagree.
    """
    wall = max(0.0, clean["wall_s"])
    ids = clean["selected_order"]
    times = clean.get("durations", {})
    phases = sum(times.values())
    loop = clean.get("loop_s")
    if (
        ids
        and set(ids) == set(times)
        and isinstance(loop, (float, int))
        and all(isfinite(v) and v >= 0 for v in times.values())
        and isfinite(loop)
        and phases <= loop <= wall
    ):
        return wall - loop, (loop - phases) / len(ids), "measured_loop"
    return max(0.0, wall - phases), 0.0, "legacy_bound"


def schedule(
    clean: Fact, report: Fact, occurrences: Counter[int]
) -> dict[int, tuple[str, ...]]:
    """Solve a bounded set partition. Every union of downward-closed sets stays closed.

    Cost of one batch = one shared clean control plus one replay per mutant,
    with a margin for full fallbacks. Each full run has its own isolated process.
    """
    plans = report["plans"]
    order = clean["selected_order"]
    times = clean.get("durations", {})
    total = max(0.0, clean["wall_s"])
    startup, dispatch, model = decompose(clean)
    assigned: dict[int, tuple[str, ...]] = dict.fromkeys(occurrences, ())
    eligible = [line for line in sorted(occurrences) if plans[str(line)]["reason"] == "closure"]
    spec: Fact = {
        "startup_s": round(startup, 6),
        "model": model,
        "dispatch_per_test_s": round(dispatch, 10),
        "phase_s": round(sum(times.values()), 6),
        "scalable_gap_s": round(dispatch * len(order), 6),
        "full_s": round(total, 6),
        "reserve": RESERVE,
        "window": WINDOW,
        "groups": [],
    }
    report["scheduler"] = spec
    for offset in range(0, len(eligible), WINDOW):
        lines = eligible[offset : offset + WINDOW]
        closures = [frozenset(plans[str(line)]["closure"]) for line in lines]

        # The zero mask is the empty batch. Reuse union costs across partitions.
        @cache
        def batch(
            mask: int,
            lines: tuple[int, ...] = tuple(lines),
            closed: tuple[frozenset[int], ...] = tuple(closures),
        ) -> tuple[float, int, tuple[int, ...]]:
            which = [i for i in range(len(lines)) if mask & (1 << i)]
            count = sum(occurrences[lines[i]] for i in which)
            union = tuple(sorted(set().union(*(closed[i] for i in which))))
            if len(union) * 2 >= len(order):
                return float("inf"), count, union
            execution = (
                startup + dispatch * len(union) + sum(times.get(order[k], 0.0) for k in union)
            )
            return execution * (count + 1) + RESERVE * count * total, count, union

        @cache
        def solve(
            mask: int, items: tuple[int, ...] = tuple(lines)
        ) -> tuple[float, tuple[int, ...]]:
            if not mask:
                return 0.0, ()
            bit = mask & -mask
            i = bit.bit_length() - 1
            cost, parts = solve(mask ^ bit)
            best = (
                cost + occurrences[items[i]] * total if USE_BUDGET else float("inf"),
                (-bit, *parts),
            )
            sub = mask
            while sub:
                if sub & bit:
                    estimate = batch(sub)[0]
                    if estimate < best[0]:
                        rest, other = solve(mask ^ sub)
                        if estimate + rest < best[0]:
                            best = estimate + rest, (sub, *other)
                sub = (sub - 1) & mask
            return best

        _, groups = solve((1 << len(lines)) - 1)
        for m in groups:
            group = [line for i, line in enumerate(lines) if abs(m) & (1 << i)]
            estimate, count, indices = batch(abs(m))
            cost = total * count
            gid = len(spec["groups"]) + 1
            spec["groups"].append(
                {
                    "id": gid,
                    "lines": group,
                    "mutants": count,
                    "members": list(indices) if m > 0 else [],
                    "strategy": "pooled" if len(group) > 1 else "graph" if m > 0 else "full",
                    "full_s": round(cost, 6),
                    "estimate_s": round(estimate, 6),
                }
            )
            for line in group:
                plan = plans[str(line)]
                plan.update(
                    group=gid,
                    batch_lines=group,
                    full_s=round(cost, 6),
                    estimate_s=round(estimate, 6),
                )
                if m < 0:
                    plan.update(reason="cost_guard", scheduled=len(order))
                else:
                    assigned[line] = tuple(sorted(order[j] for j in indices))
                    plan.update(
                        scheduled=len(indices),
                        batch_added=sorted(set(indices) - set(plan["closure"])),
                    )
        solve.cache_clear()
        batch.cache_clear()
    return assigned
