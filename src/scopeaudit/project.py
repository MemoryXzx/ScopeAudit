"""Static project settings. No hooks, imports, shell commands or dynamic trust switches."""

from __future__ import annotations

import fnmatch
import os
import re
import tempfile
import tomllib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from .catalog import language
from .facts import Fact
from .gitio import InputError, git, read_disk, relative
from .static import RULES

CONFIG = "scopeaudit.toml"
BASELINE = "scopeaudit-baseline.json"
POLICIES = ("never", "directional", "high", "review")
FILES = (CONFIG, "pyproject.toml", BASELINE)
MAX_BYTES = 2 * 1024 * 1024
SAMPLE = """# ScopeAudit static review only. Paths use / and are relative to the Git root.
version = 1
lang = "en"
fail_on = "never"
max_annotations = 10
baseline = "auto"
test_roots = []
exclude = []
ignore = []

# Example for a directory of generated tests
# [per_file_ignores]
# "tests/generated/**" = ["unused_comparison"]
"""


def _match(path: str, pattern: str) -> bool:
    # Glob segments are anchored at the root. ** alone may consume zero segments.
    parts = path.split("/")
    states = {0}
    for pattern_part in pattern.split("/"):
        if not states:
            return False
        if pattern_part == "**":
            states = set(range(min(states), len(parts) + 1))
        else:
            states = {
                n + 1
                for n in states
                if n < len(parts) and fnmatch.fnmatchcase(parts[n], pattern_part)
            }
    return len(parts) in states


def _pattern(value: str) -> str:
    if (
        not value
        or len(value) > 256
        or not value.isprintable()
        or any(c in value for c in ("\\", ":", "[", "]"))
        or len(value.split("/")) > 48
        or any(
            not p or p in {".", "..", ".git"} or "**" in p and p != "**"
            for p in value.split("/")
        )
    ):
        raise InputError("Invalid root-relative pattern. Use /, * and **.")
    return value


def _strings(value: Any, key: str) -> tuple[str, ...]:
    if (
        type(value) is not list
        or len(value) > 128
        or any(type(x) is not str or not x for x in value)
    ):
        raise InputError(f"{key} requires a list of up to 128 nonempty strings")
    return tuple(dict.fromkeys(value))


def _rules(value: Any) -> tuple[str, ...]:
    rules = _strings(value, "ignore")
    for rule in rules:
        if rule != "wider_predicate" and (rule not in RULES or RULES[rule][0] == "unknown"):
            raise InputError("Unknown or non-ignorable rule: " + rule[:60])
    return rules


@dataclass(frozen=True)
class Settings:
    source: str = "defaults"
    revision: str = "WORKTREE"
    test_roots: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    ignore: tuple[str, ...] = ()
    per_file_ignores: dict[str, tuple[str, ...]] = field(default_factory=dict)
    fail_on: str = "never"
    max_annotations: int = 10
    baseline: str = "auto"
    lang: str = "en"
    acceptance: dict[str, dict[str, str]] = field(default_factory=dict)

    def excludes(self, path: str) -> bool:
        return any(_match(path, p) for p in self.exclude)

    def ignores(self, path: str, rule: str) -> bool:
        return rule in self.ignore or any(
            rule in v and _match(path, k) for k, v in self.per_file_ignores.items()
        )

    def detail(self) -> Fact:
        return {
            "source": self.source,
            "revision": self.revision,
            "test_roots": list(self.test_roots),
            "exclude": list(self.exclude),
            "ignore": list(self.ignore),
            "per_file_ignores": {k: list(v) for k, v in self.per_file_ignores.items()},
            "fail_on": self.fail_on,
            "max_annotations": self.max_annotations,
            "baseline": self.baseline,
            "lang": self.lang,
            "acceptance": self.acceptance,
        }


def read_policy(root: Path, revision: str | None = None) -> dict[str, bytes]:
    """A PR reads policy only from the already resolved trusted base."""
    result = {}
    if revision:
        if not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", revision):
            raise InputError("Policy needs a pinned base commit")
        raw = git(root, "ls-tree", "-z", "-l", revision, "--", *FILES)
        for row in raw.split(b"\0"):
            if not row:
                continue
            desc, filename = row.split(b"\t", 1)
            name = filename.decode("ascii")
            mode, kind, oid, size = desc.split()
            if (
                name not in FILES
                or mode not in (b"100644", b"100755")
                or kind != b"blob"
                or int(size) > MAX_BYTES
            ):
                raise InputError("Policy must be an ordinary tracked file of at most 2 MiB")
            result[name] = git(root, "cat-file", "blob", oid.decode("ascii"))
    else:
        for name in FILES:
            if os.path.lexists(root / name):
                raw = read_disk(root, name)
                if len(raw) > MAX_BYTES:
                    raise InputError(name + " exceeds 2 MiB")
                result[name] = raw
    return result


def settings(files: dict[str, bytes], revision: str | None = None) -> Settings:
    source = (
        CONFIG
        if CONFIG in files
        else "pyproject.toml"
        if "pyproject.toml" in files
        else "defaults"
    )
    try:
        obj: Fact = tomllib.loads(files.get(source, b"").decode("utf-8-sig"))
    except (ValueError, RecursionError) as exc:
        raise InputError("Cannot parse " + source + " as UTF-8 TOML") from exc
    if source == "pyproject.toml":
        tools = obj.get("tool", {})
        if not isinstance(tools, dict):
            raise InputError("Expected a [tool] table")
        if "scopeaudit" not in tools:
            source = "defaults"
        obj = tools.get("scopeaudit", {})
    if not isinstance(obj, dict):
        raise InputError("Expected [tool.scopeaudit] settings")
    unexpected = set(obj) - {
        "version",
        "test_roots",
        "exclude",
        "ignore",
        "per_file_ignores",
        "acceptance",
        "fail_on",
        "max_annotations",
        "lang",
        "baseline",
    }
    if unexpected:
        raise InputError("Unknown ScopeAudit setting: " + sorted(unexpected)[0][:80])
    version = obj.get("version", 1)
    if type(version) is not int or version != 1:
        raise InputError("Expected project version = 1")
    policy = obj.get("fail_on", "never")
    if policy not in POLICIES:
        raise InputError("Invalid fail_on setting")
    limit = obj.get("max_annotations", 10)
    if type(limit) is not int or not 0 <= limit <= 100:
        raise InputError("max_annotations must be 0..100")
    baseline = obj.get("baseline", "auto")
    if baseline not in ("auto", "required", "off"):
        raise InputError("baseline must be auto, required or off")
    entries = obj.get("per_file_ignores", {})
    if not isinstance(entries, dict) or len(entries) > 128:
        raise InputError("Expected per_file_ignores table")
    entries_accepted = obj.get("acceptance", [])
    if not isinstance(entries_accepted, list) or len(entries_accepted) > 256:
        raise InputError("Expected up to 256 [[acceptance]] entries")
    approved: dict[str, dict[str, str]] = {}
    for rec in entries_accepted:
        if not isinstance(rec, dict) or set(rec) != {"id", "reason", "expires"}:
            raise InputError("Each acceptance requires id, reason and expires")
        ident, reason, until = rec["id"], rec["reason"], rec["expires"]
        if (
            not isinstance(ident, str)
            or not re.fullmatch(r"[0-9a-f]{64}", ident)
            or ident in approved
        ):
            raise InputError("Invalid or duplicate acceptance fingerprint")
        if (
            not isinstance(reason, str)
            or not reason.strip()
            or not reason.isprintable()
            or len(reason) > 320
        ):
            raise InputError(
                "Enter a nonempty single-line acceptance reason (<=320 characters)"
            )
        if type(until) is date:
            until = until.isoformat()
        if not isinstance(until, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", until):
            raise InputError("Acceptance expiry must be YYYY-MM-DD")
        try:
            date.fromisoformat(until)
        except ValueError as exc:
            raise InputError("Invalid acceptance date") from exc
        approved[ident] = {"reason": reason, "expires": until}
    return Settings(
        source,
        revision or "WORKTREE",
        tuple(
            relative(t.rstrip("/")) for t in _strings(obj.get("test_roots", []), "test_roots")
        ),
        tuple(_pattern(t) for t in _strings(obj.get("exclude", []), "exclude")),
        _rules(obj.get("ignore", [])),
        {_pattern(k): _rules(v) for k, v in entries.items()},
        policy,
        limit,
        baseline,
        language(obj.get("lang", "en")),
        approved,
    )


def write_new(path: Path, data: bytes, replace: bool = False) -> None:
    if len(data) > MAX_BYTES:
        raise InputError("Output exceeds policy size limit")
    if replace:
        if path.is_symlink() or not path.is_file():
            raise InputError("Only existing ordinary files can be replaced")
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".scopeaudit-", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as out:
                out.write(data)
            os.replace(tmp, path)
        finally:
            Path(tmp).unlink(missing_ok=True)
        return
    try:
        with path.open("xb") as f:
            f.write(data)
    except FileExistsError as exc:
        raise InputError(path.name + " already exists. Review it before replacing it.") from exc


def init(root: Path) -> None:
    if settings(read_policy(root)).source != "defaults":
        raise InputError("Project settings already exist")
    write_new(root / CONFIG, SAMPLE.encode())
