"""Small value objects. A node ID identifies a case, not its semantics."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

SCHEMA = 1
BASE_FORMAT = 1


def timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


@dataclass(frozen=True)
class Context:
    project: str
    platform: str
    python: str
    pytest: str
    collection: str
    targets: tuple[str, ...]
    selectors: tuple[str, ...] = ()


@dataclass(frozen=True)
class Baseline:
    name: str
    run_id: str
    created_at: str
    context: Context
    outcomes: dict[str, str]
    structure: dict[str, Any] | None = None

    @property
    def required(self) -> set[str]:
        return {name for name, outcome in self.outcomes.items() if outcome == "passed"}


@dataclass(frozen=True)
class Phase:
    when: str
    outcome: str
    expected: str = ""  # xfail, xpass or strict_xpass


@dataclass
class Run:
    """Only observed facts. No source text, raw argv, stdout or exception strings."""

    context: Context
    selected: list[str] = field(default_factory=list)
    deselected: list[str] = field(default_factory=list)
    phases: dict[str, list[Phase]] = field(default_factory=dict)
    subtests: dict[str, dict[str, int]] = field(default_factory=dict)
    collection_errors: list[str] = field(default_factory=list)
    collection_skips: list[str] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)
    collection_finished: bool = False
    collect_only: bool = False
    interrupted: bool = False
    early_stop: bool = False
    exit_code: int = 0


@dataclass(frozen=True)
class Finding:
    category: str
    nodeid: str
    evidence: list[str]
    next_action: str
    uncertainty: str = ""


@dataclass
class Assessment:
    verdict: str
    reason: str
    counts: dict[str, int] = field(default_factory=dict)
    new: list[str] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    differences: list[str] = field(default_factory=list)
    rerun: str | None = None
    required_total: int | None = None
