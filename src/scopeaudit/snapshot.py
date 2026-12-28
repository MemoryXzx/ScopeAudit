"""AST fingerprints for non-Git projects. Old 0.1 baselines remain readable."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from .gitio import InputError, read_disk, relative
from .model import BASE_FORMAT, Assessment, Baseline

Fact = dict[str, Any]


def capture(
    root: Path,
    paths: set[Path],
    baseline: Baseline | None = None,
    frozen: dict[str, bytes] | None = None,
) -> Fact:
    sources: dict[str, Fact] = {}
    ignored = 0
    prior = baseline.structure if baseline else None
    cache = (
        prior.get("files", {})
        if isinstance(prior, dict) and prior.get("format") == BASE_FORMAT
        else {}
    )
    if not isinstance(cache, dict):
        cache = {}
    reused = 0
    for path in sorted(paths):
        try:
            key = relative(path.relative_to(root).as_posix())
        except (ValueError, InputError):
            ignored += 1
            continue
        try:
            data = frozen[key] if frozen is not None and key in frozen else read_disk(root, key)
            digest = hashlib.sha256(data).hexdigest()
            saved = cache.get(key)
            if (
                isinstance(saved, dict)
                and "error" not in saved
                and saved.get("source_hash") == digest
            ):
                sources[key] = saved
                reused += 1
            else:
                from .facts import parse

                sources[key] = parse(key, data)
                sources[key]["source_hash"] = digest
        except (InputError, OSError, ValueError, RecursionError):
            sources[key] = {"error": "file_unavailable"}
    return {"format": BASE_FORMAT, "files": sources, "ignored": ignored, "reused": reused}


def review_snapshot(base: Baseline | None, sources: Fact, intent: str, a: Assessment) -> Fact:
    if not base or a.required_total is None:
        return {"status": "NOT_COMPARED", "findings": []}
    if not base.structure or base.structure.get("format") != BASE_FORMAT:
        return {"status": "LEGACY", "findings": []}
    old = base.structure["files"]
    current = sources.get("files", {})
    matched = current.keys() & old.keys()
    if intent == "save":
        return {
            "status": "REFERENCE",
            "findings": [],
            "scanned_files": len(current),
            "unavailable": sum("error" in data for data in current.values())
            + sources.get("ignored", 0),
        }
    # A path outside the current collection isn't proof of a deleted test.
    # Reuse only digest-matched, readable structures. A worker may have
    # serialized the structures, so object identity is not sufficient.
    if len(matched) == len(current) == sources.get("reused") and all(
        "error" not in f and old[k] == f for k, f in current.items()
    ):
        count = sum(len(f.get("tests", {})) for f in current.values())
        result: Fact = {
            "status": "NO_SIGNAL",
            "findings": [],
            "counts": dict.fromkeys(("high", "review", "unknown", "info"), 0),
            "old_tests": count,
            "new_tests": count,
            "matched_moves": 0,
            "scanned_files": len(current),
        }
    else:
        from .static import compare_sources

        result = compare_sources({k: old[k] for k in matched}, current)
    result.update(
        unseen_files=len(old) - len(matched),
        common_files=len(matched),
        ignored=sources.get("ignored", 0),
        reused_files=sources.get("reused", 0),
    )
    if (
        len(matched) != len(old)
        or sources.get("ignored")
        or base.structure.get("ignored")
        or not matched
    ) and result["status"] == "NO_SIGNAL":
        result["status"] = "PARTIAL"
    return result
