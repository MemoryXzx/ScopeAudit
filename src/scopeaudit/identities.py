"""Stable persisted test identifiers shared by static and pytest entry points."""

from __future__ import annotations

import hashlib
import json
import re

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_ABS_ID = re.compile(r"(?:^|[\[\s(='\"-])(?:[A-Za-z]:[\\/]|/|\\\\|\.\.[\\/])")


def fingerprint(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=True).encode()
    ).hexdigest()


def safe_id(value: str) -> str:
    """Do not persist absolute paths, including common path-valued parameters."""
    if _ABS_ID.search(value) or _CONTROL.search(value):
        prefix = value.partition("[")[0]
        if _ABS_ID.search(prefix) or not prefix.isprintable():
            prefix = "case"
        return f"{prefix}[redacted-{fingerprint(value)[:20]}]"
    return value
