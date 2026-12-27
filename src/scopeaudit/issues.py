"""Review identities and known-issue accounting for the static pipeline."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from . import oracle
from .facts import Fact
from .gitio import InputError
from .model import timestamp
from .project import BASELINE, Settings, write_new
from .static import ORDER

SCHEMA = "scopeaudit.static/1"
MODES = ("snapshot", "diff")


def digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode(
            "ascii"
        )
    ).hexdigest()


def anchor(side: Fact | None, test: str, line: int | None) -> object:
    if not side:
        return None
    row = side.get("tests", {}).get(test)
    if not row:
        return None
    checks = [
        {k: v for k, v in z.items() if k != "line"}
        for z in [*row["checks"], *row.get("unused", []), *row.get("hazards", [])]
        if z["line"] == line
    ]
    return [row["signature"], row["decorators"], checks or row["body"]]


def identify(d: Fact, before: dict[str, Fact], after: dict[str, Fact]) -> None:
    """Include both sides in a diff. Keep line numbers and source text out of the ID."""
    for f in d["signals"]:
        p, t = f["path"], f["test"]
        x = anchor(before.get(p), t, f["old_line"])
        y = anchor(after.get(p), t, f["line"])
        f["id"] = digest(
            [
                SCHEMA,
                p,
                t,
                f["rule"],
                f.get("direction"),
                x,
                y,
                f.get("evidence"),
                f.get("helper"),
            ]
        )


def decode(raw: bytes) -> Fact:
    def pairs(items: list[tuple[str, object]]) -> Fact:
        obj: Fact = {}
        for k, v in items:
            if k in obj:
                raise InputError("Duplicate baseline field")
            obj[k] = v
        return obj

    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=pairs)
    except (ValueError, RecursionError) as exc:
        raise InputError("Invalid baseline JSON") from exc
    if (
        not isinstance(data, dict)
        or data.get("schema") != SCHEMA
        or data.get("mode") not in MODES
    ):
        raise InputError("Expected a ScopeAudit static baseline v1")
    counts = data.get("counts")
    if (
        not isinstance(counts, dict)
        or any(
            not re.fullmatch("[0-9a-f]{64}", k) or type(n) is not int or n < 1
            for k, n in counts.items()
        )
        or sum(counts.values()) > 100000
    ):
        raise InputError("Invalid baseline fingerprint counts")
    return data


def mode(d: Fact) -> str:
    return "snapshot" if d.get("snapshot") else "diff"


def eligible(row: Fact) -> bool:
    return (
        bool(row["test"])
        and row["severity"] in {"high", "review"}
        and row["rule"] != "duplicate_definition"
    )


def save(root: Path, d: Fact, force: bool) -> Fact:
    if d["status"] == "PARTIAL" or d.get("focus") or not d["files"]:
        raise InputError("Refusing to save an incomplete, focused or empty scan")
    counts = Counter(x["id"] for x in d["signals"] if eligible(x))
    record = {
        "schema": SCHEMA,
        "mode": mode(d),
        "created_at": timestamp(),
        "base": d["base"],
        "head": d["head"],
        "counts": dict(sorted(counts.items())),
    }
    path = root / BASELINE
    if force and path.exists():
        from .gitio import read_disk

        decode(read_disk(root, BASELINE))
    payload = (json.dumps(record, indent=2, ensure_ascii=True) + "\n").encode()
    decode(payload)
    write_new(path, payload, force and path.exists())
    return {
        "status": "SAVED",
        "mode": record["mode"],
        "path": BASELINE,
        "issues": sum(counts.values()),
    }


def apply(d: Fact, cfg: Settings, raw: bytes | None, disabled: bool = False) -> None:
    if disabled or cfg.baseline == "off":
        state = "disabled"
        base = None
    elif raw is None:
        if cfg.baseline == "required":
            raise InputError("Required scopeaudit-baseline.json is missing")
        state = "absent"
        base = None
    else:
        base = decode(raw)
        state = "active" if base["mode"] == mode(d) else "different_mode"
    if state == "different_mode" and cfg.baseline == "required":
        raise InputError("Baseline mode does not match this scan")
    counts: Counter[str] = Counter(base["counts"]) if base and state == "active" else Counter()
    active = []
    approved = cfg.acceptance.copy() if not d.get("snapshot") else {}
    today = datetime.now(UTC).date().isoformat()
    expired = []
    known: list[Fact] = []
    ignored: list[Fact] = []
    masked = set()
    hidden = set()
    for s in d["signals"]:
        p, t, k = s["path"], s["test"], s["rule"]
        suppressed = None
        if (
            s["id"] in approved
            and s["severity"] in {"high", "review"}
            and k != "duplicate_definition"
        ):
            entry = approved.pop(s["id"])
            if entry["expires"] >= today:
                suppressed = known
                s = {**s, "acceptance": entry}
            else:
                expired.append(s["id"])
                s = {**s, "expired_acceptance": entry}
        if suppressed is None and "expired_acceptance" not in s:
            if s["severity"] != "unknown" and cfg.ignores(p, k):
                suppressed = ignored
            elif eligible(s) and counts[s["id"]] > 0:
                suppressed = known
                counts[s["id"]] -= 1
        if suppressed is not None:
            suppressed.append(s)
            if s.get("direction"):
                hidden.add((p, t, s["line"]))
            masked.add((p, t, s["line"], s["old_line"], k))
            continue
        active.append(s)
    # The same finding may be emitted multiple times on the same line.
    # Retain as many raw occurrences as are present in the active queue.
    visible = Counter(
        (s["path"], s["test"], s["line"], s["old_line"], s["rule"]) for s in active
    )
    hidden -= {(s["path"], s["test"], s["line"]) for s in active if s.get("direction")}
    filtered = []
    for f in d["findings"]:
        key = f["path"], f["test"], f["line"], f["previous_line"], f["rule"]
        if key in masked and not visible[key]:
            continue
        visible[key] -= 1
        filtered.append(f)
    d["findings"] = filtered
    d["signals"] = active
    if "predicate_changes" in d:
        d["predicate_changes"] = [
            r
            for r in d["predicate_changes"]
            if r["relation"] != "wider" or (r["path"], r["test"], r["line"]) not in hidden
        ]
        d["directional_priority"] = oracle.priority(d, d["predicate_changes"])
    d["counts"] = {level: sum(f["severity"] == level for f in filtered) for level in ORDER}
    if d["status"] not in {"PARTIAL", "NO_CHANGES"}:
        d["status"] = (
            "REVIEW"
            if any(s["severity"] in {"review", "high"} for s in active)
            or d.get("directional_priority")
            else "NO_SIGNAL"
        )
    if known or ignored:
        suppressed_tests = {(s["path"], s["test"]) for s in known + ignored} - {
            (s["path"], s["test"]) for s in active
        }
        if "witnesses" in d:
            from .witness import priority as bounded

            for field in ("local_checks", "witnesses"):
                d[field] = [
                    w for w in d[field] if (w["path"], w["test"]) not in suppressed_tests
                ]
            d["bounded_priority"] = bounded(d, d["witnesses"])
    if any(w["lost"] for w in d.get("witnesses", [])) and d["status"] == "NO_SIGNAL":
        d["status"] = "REVIEW"
    d["policy"] = cfg.detail()
    d["baseline"] = {
        "state": state,
        "scope": mode(d),
        "known": len(known),
        "new": sum(s["severity"] in {"high", "review"} for s in active),
        "ignored": len(ignored),
        "unmatched": sum(counts.values())
        if state == "active" and not d.get("focus") and d["status"] != "PARTIAL"
        else None,
    }
    d["acceptances"] = {
        "applied": sum("acceptance" in s for s in known),
        "expired": expired,
        "unmatched": sorted(approved),
    }
    d["known"] = known
    d["ignored"] = ignored
