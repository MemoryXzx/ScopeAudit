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


MAX_NODE_ID = 1024
LONG_ID_MARKER = "[redacted-long-v1-"


def requires_alias(value: str) -> bool:
    return len(value) > MAX_NODE_ID or LONG_ID_MARKER in value


def safe_id(value: str) -> str:
    """Do not persist absolute paths, including common path-valued parameters."""
    # Keep every bit of the full ID in the digest input. These IDs already
    # require manual replay. Reserve the spelling so a short literal ID
    # cannot masquerade as the compact name of a different test.
    if requires_alias(value):
        path, sep, _ = value[:258].partition("::")
        prefix = "case"
        if (
            sep
            and path.endswith(".py")
            and path.isprintable()
            and "[" not in path
            and not _ABS_ID.search(path)
        ):
            prefix = f"{path}::case"
        token = hashlib.sha256(value.encode("utf-8", "surrogatepass")).hexdigest()
        return f"{prefix}{LONG_ID_MARKER}{token}]"
    if _ABS_ID.search(value) or _CONTROL.search(value):
        prefix = value.partition("[")[0]
        if _ABS_ID.search(prefix) or not prefix.isprintable():
            prefix = "case"
        suffix = f"[redacted-{fingerprint(value)[:20]}]"
        return ("case" if len(prefix) + len(suffix) > MAX_NODE_ID else prefix) + suffix
    return value
