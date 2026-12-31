"""Global budget for wider evidence. Decisions never change local loss verdicts."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from time import perf_counter
from typing import TYPE_CHECKING

from . import runtime
from .facts import Fact
from .history import key_of
from .mutations import Mutation

if TYPE_CHECKING:
    from .prove import Trial


@dataclass(frozen=True)
class Offer:
    key: str
    scope: str
    operator: str
    line: int
    rank: int
    assertions: bool


def choose(offers: list[Offer], seen: dict[str, str], order: str) -> Offer | None:
    """Prefer fresh test scopes, then try an independent failure mechanism.

    Only a repeated loss under default discovery can close the same question.
    A caught fault, failed control or related-subset loss leaves it open.
    """
    available = [x for x in offers if x.key not in seen]
    if not available:
        return None
    if order == "ranked":
        return min(available, key=lambda x: x.rank)
    done = [x for x in offers if x.key in seen]
    closed = {x.scope for x in done if seen[x.key] == "PROJECT_LOSS"}
    opened = [x for x in available if x.scope not in closed]
    used = Counter(x.scope for x in done)
    blocked = {
        (x.scope, x.operator)
        for x in done
        if seen[x.key] in {"OTHER_TEST_CAUGHT", "INCONCLUSIVE", "PARTIAL_LOSS"}
    }
    lines = {(x.scope, x.line) for x in done}
    return min(
        opened,
        key=lambda x: (
            not x.assertions,
            used[x.scope],
            (x.scope, x.operator) in blocked,
            (x.scope, x.line) in lines,
            x.rank,
        ),
        default=None,
    )


@dataclass
class Pending:
    offer: Offer
    trial: Trial
    mutation: Mutation
    entry: Fact
    result: Fact


class Agenda:
    """Hold only local proof references until all groups share one candidate budget."""

    def __init__(self, limit: int, order: str):
        self.limit = limit
        self.order = order
        self.items: list[Pending] = []

    def add(self, trial: Trial, result: Fact, mutants: list[Mutation]) -> None:
        if result["status"] != "LOSS":
            return
        for row, change in zip(result["results"], mutants, strict=True):
            if row["outcome"] != "loss" or not row.get("confirmed"):
                continue
            failed = trial.old_failures[row["id"]]
            ordinal = len(self.items) + 1
            scope = key_of([trial.plan.target, trial.plan.tests, sorted(failed)])
            offer = Offer(
                str(ordinal),
                scope,
                change.operator,
                change.line,
                ordinal,
                bool(row.get("assertion_only")),
            )
            self.items.append(Pending(offer, trial, change, row, result))

    def run(self) -> Fact:
        from .project_check import expand

        states: dict[str, str] = {}
        offers = [x.offer for x in self.items]
        records: list[Fact] = []
        launches = cases = 0
        by_group: dict[int, Counter[str]] = {}
        for _ in range(self.limit):
            if runtime.expired():
                break
            choice = choose(offers, states, self.order)
            if choice is None:
                break
            item = self.items[choice.rank - 1]
            start = perf_counter()
            with runtime.phase("project"):
                proof = expand(
                    item.trial, item.mutation, item.trial.old_failures[item.entry["id"]]
                )
            item.entry["project"] = proof
            states[choice.key] = proof["status"]
            records.append(
                {
                    "rank": choice.rank,
                    "operator": choice.operator,
                    "line": choice.line,
                    "target": item.trial.plan.target,
                    "status": proof["status"],
                    "runs": proof["runs"],
                    "assertion_only": choice.assertions,
                }
            )
            launches += proof["runs"]
            cases += proof["case_reports"]
            for name in ("runs", "case_reports"):
                item.result[name] += proof[name]
            item.result["elapsed_s"] = round(
                item.result.get("elapsed_s", 0) + perf_counter() - start, 4
            )
            if audit := item.result.get("audit"):
                audit["combined_runs"] = item.result["runs"] + audit["full_runs"]
        counts: Counter[str] = Counter()
        closed = {x.scope for x in offers if states.get(x.key) == "PROJECT_LOSS"}
        for item in self.items:
            status = states.get(item.offer.key, "NOT_RUN")
            if status == "NOT_RUN":
                item.entry["project_skipped"] = (
                    "total_timeout"
                    if runtime.expired()
                    else "scope_confirmed"
                    if self.order == "adaptive" and item.offer.scope in closed
                    else "budget_exhausted"
                )
            counts[status] += 1
            by_group.setdefault(id(item.result), Counter())[status] += 1
        for item in self.items:
            group = by_group[id(item.result)]
            item.result["project"] = {
                "attempted": sum(group.values()) - group["NOT_RUN"],
                "limit": self.limit,
                "counts": dict(group),
                "order": self.order,
            }
        return {
            "order": self.order,
            "limit": self.limit,
            "eligible": len(offers),
            "attempted": len(states),
            "runs": launches,
            "case_reports": cases,
            "counts": dict(counts),
            "steps": records,
            "unused": self.limit - len(states),
        }
