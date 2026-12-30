"""Local-only storage with complete-write publication and no silent overwrite."""

from __future__ import annotations

import json
import os
import re
import stat
import tempfile
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from .compare import SAVED_STATES
from .identities import LONG_ID_MARKER, fingerprint, requires_alias, safe_id
from .model import SCHEMA, Baseline, Context

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
HOME = ".scopeaudit"


class StoreError(Exception):
    """The code is safe to put in reports; underlying filesystem errors may not be."""


def _reject_link(path: Path) -> None:
    try:
        attrs = path.lstat()
    except FileNotFoundError:
        return
    if (
        stat.S_ISLNK(attrs.st_mode)
        or getattr(attrs, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise StoreError("unsafe_storage")


def _folder(root: Path, kind: str, *, create: bool) -> Path:
    home = root / HOME
    folder = home / kind
    for part in (home, folder):
        _reject_link(part)
        if create:
            try:
                part.mkdir(mode=0o700)
            except FileExistsError:
                if not part.is_dir():
                    raise StoreError("storage_error") from None
            else:
                if part == home:
                    with (home / ".gitignore").open("x", encoding="ascii") as f:
                        f.write("*\n")
    return folder


def _publish(file: Path, content: str) -> None:
    # A competing writer must never win by truncating an existing snapshot.
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=file.parent,
            prefix=".tmp-",
            delete=False,
        ) as stream:
            tmp = Path(stream.name)
            stream.write(content)
        if os.name == "nt":
            os.rename(tmp, file)  # refuses existing destination on Windows
        else:
            os.link(tmp, file)  # no-clobber atomic create on POSIX
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def _baseline_filename(name: str) -> str:
    if NAME.fullmatch(name) is None:
        raise StoreError("invalid_name")
    return f"baseline-{name}.json"


def save(root: Path, baseline: Baseline) -> None:
    filename = _baseline_filename(baseline.name)
    payload = {"schema_version": SCHEMA, **asdict(baseline)}
    if any(LONG_ID_MARKER in name for name in baseline.outcomes):
        payload["structure"] = {**(payload["structure"] or {}), "bounded_ids_v1": True}
    try:
        path = _folder(root, "baselines", create=True) / filename
        _publish(
            path,
            json.dumps({**payload, "checksum": fingerprint(payload)}, ensure_ascii=False)
            + "\n",
        )
    except FileExistsError:
        raise StoreError("baseline_exists") from None
    except (OSError, ValueError) as exc:
        raise StoreError("storage_error") from exc


def _legacy_ids(base: Baseline) -> Baseline:
    """Adapt old long IDs only after verifying the original on-disk checksum."""
    data = base.structure or {}
    if data.get("bounded_ids_v1") is True:
        return base
    names = {name: safe_id(name) for name in base.outcomes if requires_alias(name)}
    if not names:
        return base

    def keys(items: dict[str, Any]) -> dict[str, Any]:
        result = {names.get(k, k): v for k, v in items.items()}
        if len(result) != len(items):
            raise StoreError("baseline_invalid")
        return result

    # Only touch node IDs. Project paths and digests have distinct domains.
    inputs = data.get("inputs")
    if isinstance(inputs, dict) and "cases" in inputs:
        inputs["cases"] = keys(inputs["cases"])
    index = data.get("case_lines_v1")
    if isinstance(index, dict):
        if "cost_ms" in index:
            index["cost_ms"] = keys(index["cost_ms"])
        for field in ("observed", "thread_handoffs"):
            if field in index:
                if not isinstance(index[field], list):
                    raise StoreError("baseline_invalid")
                index[field] = sorted(names.get(k, k) for k in index[field])
        for path, visits in index.get("visits", {}).items():
            index["visits"][path] = keys(visits)
    return replace(base, outcomes=keys(base.outcomes))


def load(root: Path, name: str) -> Baseline:
    try:
        path = _folder(root, "baselines", create=False) / _baseline_filename(name)
        _reject_link(path)
        if not stat.S_ISREG(path.stat().st_mode):
            raise StoreError("unsafe_storage")
        record = json.loads(path.read_text(encoding="utf-8"))
        if (
            record.pop("checksum") != fingerprint(record)
            or record.pop("schema_version") != SCHEMA
        ):
            raise StoreError("baseline_invalid")
        context = record.pop("context")
        for kind in ("targets", "selectors"):
            if not isinstance(context[kind], list) or not all(
                isinstance(x, str) for x in context[kind]
            ):
                raise StoreError("baseline_invalid")
            context[kind] = tuple(context[kind])
        baseline = Baseline(context=Context(**context), **record)
        if (
            baseline.name != name
            or not baseline.context.targets
            or baseline.context.selectors
            or not isinstance(baseline.outcomes, dict)
            or not set(baseline.outcomes.values()) <= SAVED_STATES
            or not baseline.required
        ):
            raise StoreError("baseline_invalid")
        return _legacy_ids(baseline)
    except FileNotFoundError:
        raise StoreError("baseline_missing") from None
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise StoreError("baseline_invalid") from None
    except OSError as exc:
        raise StoreError("storage_error") from exc


def publish_report(
    root: Path, run_id: str, payload: dict[str, Any], *, html: bool = False
) -> str:
    if not re.fullmatch("[a-f0-9]{32}", run_id):
        raise StoreError("invalid_id")
    try:
        path = _folder(root, "reports", create=True) / (run_id + (".html" if html else ".json"))
        if html:
            from .render import make_html

            content = make_html(payload)
        else:
            content = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
        _publish(path, content)
        return path.relative_to(root).as_posix()
    except (OSError, ValueError) as exc:
        raise StoreError("storage_error") from exc
