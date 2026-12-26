"""Content-addressed *single-suite* observations, never a cached pair verdict.

Rows contain indices into the freshly observed passing inventory, not raw node IDs.
One side can match across A->B and B->C. Clean controls are never reusable.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import platform
import stat
import sys
import tempfile
import time
from importlib import metadata
from pathlib import Path
from typing import Any

from . import __version__
from .facts import Fact
from .gitio import InputError
from .store import StoreError, _reject_link

FORMAT = 1
TTL_SECONDS = 24 * 60 * 60
MAX_ROW = 1024 * 1024
ENV_KEYS = (
    "PATH",
    "SYSTEMROOT",
    "WINDIR",
    "SYSTEMDRIVE",
    "COMSPEC",
    "PATHEXT",
    "LANG",
    "LC_ALL",
    "TZ",
)


def key_of(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def tree_signature(files: dict[str, bytes]) -> str:
    return key_of({path: hashlib.sha256(data).hexdigest() for path, data in files.items()})


def environment(tag: str) -> str:
    packages = sorted((d.name or "", d.version or "") for d in metadata.distributions())
    implementation = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in Path(__file__).parent.glob("*.py")
        if p.name
        in (
            "_probe.py",
            "_graph_probe.py",
            "adaptive.py",
            "edits.py",
            "ambient.py",
            "dependency.py",
            "history.py",
            "prove.py",
            "mutations.py",
        )
    }
    return key_of(
        [
            FORMAT,
            __version__,
            implementation,
            sys.executable,
            sys.version,
            sys.platform,
            platform.machine(),
            packages,
            {k: os.environ.get(k) for k in ENV_KEYS},
            tag,
        ]
    )


class History:
    def __init__(self, folder: Path, tag: str):
        self.folder = folder.absolute()
        try:
            _reject_link(self.folder.parent)
            _reject_link(self.folder)
            self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            _reject_link(self.folder)
        except (OSError, StoreError) as exc:
            raise InputError("Cache directory must be a writable ordinary directory") from exc
        self.env = environment(tag)
        self.stats: dict[str, int] = {
            "hits": 0,
            "misses": 0,
            "invalid": 0,
            "expired": 0,
            "writes": 0,
            "write_errors": 0,
            "invalidated": 0,
        }

    def side(self, files: dict[str, bytes], clean: Fact, settings: Any) -> str:
        return key_of(
            [
                tree_signature(files),
                self.env,
                settings,
                clean["passed"],
                clean["skipped"],
                clean.get("selected_order", []),
            ]
        )

    def get(self, key: str, control: Fact) -> Fact | None:
        if len(key) != 64 or set(key) - set("0123456789abcdef"):
            raise InputError("Invalid history key")
        file = self.folder / (key + ".json")
        try:
            _reject_link(file)
            attr = file.stat()
            if not stat.S_ISREG(attr.st_mode) or attr.st_size > MAX_ROW:
                raise ValueError("invalid cache file")
            data = json.loads(file.read_bytes())
            digest = data.pop("checksum")
            if digest != key_of(data) or data["key"] != key or data["format"] != FORMAT:
                raise ValueError("corrupt row")
            created = data["created"]
            if not 0 <= time.time() - created < TTL_SECONDS:
                self.stats["expired"] += 1
                return None
            ids = data["failure_indices"]
            passed = control["passed"]
            if (
                not isinstance(ids, list)
                or any(type(i) is not int or i < 0 or i >= len(passed) for i in ids)
                or ids != sorted(set(ids))
            ):
                raise ValueError("bad witness indices")
            idx = set(ids)
            record = {
                "rc": int(bool(ids)),
                "valid": True,
                "loaded": True,
                "hit": True,
                "failed": [passed[i] for i in ids],
                "passed": [k for i, k in enumerate(passed) if i not in idx],
                "skipped": control["skipped"],
            }
        except FileNotFoundError:
            self.stats["misses"] += 1
            return None
        except (
            StoreError,
            OSError,
            KeyError,
            ValueError,
            TypeError,
            AttributeError,
            RecursionError,
            OverflowError,
        ):
            self.stats["invalid"] += 1
            return None
        self.stats["hits"] += 1
        return record

    def write(self, key: str, control: Fact, row: Fact | None) -> None:
        """Replace only one complete result atomically. A tombstone disables stale evidence."""
        if len(key) != 64 or set(key) - set("0123456789abcdef"):
            raise InputError("Invalid history key")
        file = self.folder / (key + ".json")
        temp = None
        try:
            _reject_link(self.folder)
            _reject_link(file)
            indices = {k: i for i, k in enumerate(control["passed"])} if row else {}
            data = {
                "format": FORMAT,
                "key": key,
                "created": time.time(),
                "failure_indices": sorted(indices[k] for k in row["failed"]) if row else None,
            }
            raw = json.dumps({**data, "checksum": key_of(data)}, separators=(",", ":"))
            if len(raw) > MAX_ROW:
                raise ValueError("entry too large")
            with tempfile.NamedTemporaryFile(
                mode="w", dir=self.folder, encoding="utf-8", delete=False
            ) as f:
                temp = Path(f.name)
                f.write(raw)
            os.replace(temp, file)
            self.stats["writes" if row else "invalidated"] += 1
        except (StoreError, OSError, KeyError, ValueError):
            self.stats["write_errors"] += 1
        finally:
            if temp:
                with contextlib.suppress(OSError):
                    temp.unlink(missing_ok=True)
