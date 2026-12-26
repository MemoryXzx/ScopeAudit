"""One explicit, content-pinned fault for a trusted replay."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from .facts import Fact
from .gitio import InputError
from .mutations import Mutation


def read_edit(path: Path) -> Fact:
    if path.stat().st_size > 131072:
        raise InputError("Edit specification too large")
    obj = json.loads(path.read_bytes())
    if not isinstance(obj, dict):
        raise InputError("Expected one JSON edit object")
    return obj


def mutation(target: str, content: bytes, edit: Fact) -> Mutation:
    if (
        not isinstance(edit, dict)
        or edit.get("target") != target
        or hashlib.sha256(content).hexdigest() != edit.get("source_sha256")
    ):
        raise InputError("Edit target or HEAD source digest differs")
    site = edit.get("site")
    before, after = edit.get("before"), edit.get("after")
    label = edit.get("operator", "custom")
    if not isinstance(label, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", label):
        raise InputError("Invalid edit operator")
    if (
        type(site) is not int
        or site < 1
        or not isinstance(before, str)
        or not isinstance(after, str)
        or not before
        or before == after
        or max(len(before), len(after)) > 16384
    ):
        raise InputError("Invalid site or replacement")
    lines = content.split(b"\n")
    if site > len(lines):
        raise InputError("Edit site outside file")
    start = sum(len(row) + 1 for row in lines[: site - 1])
    stop = start + len(lines[site - 1])
    needle = before.encode("utf8")
    position = content.find(needle, start)
    other = content.find(needle, position + 1)
    if position < start or position >= stop or (other != -1 and other < stop):
        raise InputError("Missing or ambiguous edit at this line")
    return Mutation(
        label,
        site,
        position - start + 1,
        label,
        position,
        position + len(needle),
        after.encode("utf8"),
    )
