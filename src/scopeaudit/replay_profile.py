"""Resolve optional reporting switches for isolated pytest replay.

Keep file contents, selectors, strictness and project hooks intact. Avoid
guessing precedence when overlapping or nested configurations are present.
"""

from __future__ import annotations

import configparser
import shlex
import tomllib
from pathlib import PurePosixPath
from typing import Any

from .facts import Fact
from .gitio import CONFIGS, InputError, relative

_NO_VALUE = frozenset(
    {
        "--no-cov-on-fail",
        "--cov-branch",
        "--cov-append",
        "--cov-reset",
        "--no-cov",
        "--flake8",
        "--mypy",
        "--black",
        "--isort",
        "--pylint",
    }
)
_NEEDS_VALUE = frozenset(
    {
        "--junitxml",
        "--junit-xml",
        "--cov-report",
        "--cov-fail-under",
        "--cov-config",
        "--cov-context",
    }
)
_KEEP = frozenset(
    {
        "--strict-markers",
        "--strict-config",
        "--strict",
        "--disable-warnings",
        "--verbose",
        "--quiet",
        "--showlocals",
        "--doctest-modules",
        "--show-capture=no",
        "--failed-first",
        "--cache-clear",
        "--no-header",
        "--no-summary",
        "--strict-xfail",
        "-q",
        "-qq",
        "-v",
        "-vv",
        "-vvv",
        "-x",
        "-s",
        "-ra",
        "-rx",
        "-rA",
        "-rf",
        "-rfE",
    }
)
MODES = ("auto", "native")


def validate(mode: str, roots: tuple[str, ...]) -> None:
    if mode not in MODES:
        raise InputError("Unknown replay profile")
    if len(roots) > 8:
        raise InputError("Use at most eight import roots")
    for root in roots:
        if relative(root).startswith(("-", "@")):
            raise InputError("Import roots must be relative project directories")


def _options(name: str, data: bytes) -> list[str] | None:
    if len(data) > 256 * 1024:
        raise ValueError("large configuration")
    value: Any
    text = data.decode("utf-8-sig")
    if name.endswith(".toml"):
        doc = tomllib.loads(text)
        group = (
            doc.get("tool", {}).get("pytest", {})
            if name == "pyproject.toml"
            else doc.get("pytest", {})
        )
        if not group and name == "pyproject.toml":
            return None
        if "ini_options" in group and "addopts" in group:
            raise ValueError("multiple configurations")
        value = group.get("ini_options", group).get("addopts", "")
    else:
        config = configparser.RawConfigParser()
        config.read_string(text)
        section = "tool:pytest" if name == "setup.cfg" else "pytest"
        if not config.has_section(section) and name not in {"pytest.ini", ".pytest.ini"}:
            return None
        value = config.get(section, "addopts", fallback="")
    if isinstance(value, str):
        return shlex.split(value)
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return list(value)
    raise ValueError("unsupported options")


def resolve(files: dict[str, bytes], mode: str, plugins: tuple[str, ...] = ()) -> Fact:
    """Only adapt a single unambiguous config with a closed option vocabulary."""
    validate(mode, ())

    def native(reason: str) -> Fact:
        return {"requested": mode, "effective": "native", "reason": reason, "removed": []}

    if mode == "native" or plugins:
        return native("explicit_native" if mode == "native" else "explicit_plugins")
    candidates = []
    try:
        for path in files:
            if path.rsplit("/", 1)[-1] not in CONFIGS:
                continue
            args = _options(PurePosixPath(path).name, files[path])
            if args is not None:
                candidates.append((path, args))
    except (ValueError, AttributeError, configparser.Error, RecursionError, TypeError):
        return native("unreadable_config")
    if not candidates:
        return native("no_config")
    if len(candidates) != 1 or "/" in candidates[0][0]:
        return native("ambiguous_config")
    path, tokens = candidates[0]
    kept: list[str] = []
    stripped: set[str] = set()
    idx = 0
    while idx < len(tokens):
        token = tokens[idx]
        idx += 1
        key, sep, _ = token.partition("=")
        if token in _KEEP:
            kept.append(token)
            continue
        if token in _NO_VALUE:
            stripped.add(token)
            continue
        if key == "--cov" or key in _NEEDS_VALUE:
            if not sep:
                if idx < len(tokens) and tokens[idx] and not tokens[idx].startswith(("-", "@")):
                    idx += 1
                elif key != "--cov":
                    return native("missing_operand")
            stripped.add(key)
            continue
        # Unknown options may own the next token, alter discovery, select
        # tests, enforce strictness or enable another plugin. Keep all of them.
        return native("unsupported_option")
    if not stripped:
        return native("no_adjustment")
    return {
        "requested": mode,
        "effective": "isolated",
        "reason": "optional_reporters",
        "config": path,
        "removed": sorted(stripped),
        "addopts": " ".join(kept),
    }


def public(profile: Fact) -> Fact:
    return {k: v for k, v in profile.items() if k != "addopts"}


def pair(
    left: dict[str, bytes], right: dict[str, bytes], mode: str, plugins: tuple[str, ...]
) -> Fact:
    if mode == "native":
        return resolve(left, mode, plugins)
    if any(
        left.get(k) != right.get(k)
        for k in left.keys() | right.keys()
        if k.rsplit("/", 1)[-1] in CONFIGS
    ):
        return {
            "requested": mode,
            "effective": "native",
            "reason": "different_config",
            "removed": [],
        }
    return resolve(left, mode, plugins)
