"""Read Git object names and sizes before loading any planning source.

This view deliberately cannot be passed to the execution engine. A full
snapshot has stricter requirements than a static proposal.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from .facts import Fact
from .gitio import (
    CONFIGS,
    MAX_BLOB,
    MAX_BYTES,
    MAX_FILES,
    InputError,
    decode_path,
    git,
    relative,
    test_path,
)

MAX_ENTRIES = 250000
MAX_MODULES = 50000
MAX_READ = 128
DATA_SUFFIXES = frozenset(
    [
        ".json",
        ".jsonl",
        ".csv",
        ".tsv",
        ".txt",
        ".xml",
        ".yaml",
        ".yml",
        ".toml",
        ".ini",
        ".rst",
        ".md",
        ".snap",
        ".snapshot",
        ".ambr",
        ".golden",
        ".html",
        ".dat",
        ".bin",
        ".png",
        ".jpg",
        ".jpeg",
        ".svg",
        ".parquet",
        ".npy",
        ".npz",
        ".arrow",
        ".gz",
        ".zip",
        ".sqlite",
        ".db",
        ".data",
        ".out",
        ".expected",
    ]
)


def fixture_roots(values: Iterable[str], extra: tuple[str, ...]) -> tuple[str, ...]:
    unique = tuple(dict.fromkeys(relative(p.rstrip("/")) for p in values))
    if len(unique) > 32 or any(
        not test_path(p + "/sample.data", extra)
        or any(name.startswith(".") for name in PurePosixPath(p).parts)
        for p in unique
    ):
        raise InputError(
            "Specify at most 32 non-hidden fixture paths within recognized test roots"
        )
    return unique


def fixture_file(path: str, roots: tuple[str, ...]) -> bool:
    if not roots or not any(path == r or path.startswith(r + "/") for r in roots):
        return False
    p = PurePosixPath(path)
    return p.suffix.lower() in DATA_SUFFIXES and not any(
        part.startswith(".") for part in p.parts
    )


@dataclass
class Inventory:
    sources: dict[str, str] = field(default_factory=dict)
    configs: dict[str, str] = field(default_factory=dict)
    lengths: dict[str, int] = field(default_factory=dict)
    data: dict[str, str] = field(default_factory=dict)
    special: int = 0
    count: int = 0
    data_bytes: int = 0
    max_size: int = 0
    old_tests_size: int = 0
    test_max: int = 0


def inventory(
    root: Path,
    rev: str,
    extra: tuple[str, ...],
    *,
    python_only: bool = False,
    fixtures: tuple[str, ...] = (),
) -> Inventory:
    import re

    if not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", rev):
        raise InputError("Use a pinned revision for source indexing")
    out = Inventory()
    raw = git(root, "ls-tree", "-rlz", "--full-tree", rev)
    for pos, row in enumerate(raw.split(b"\0"), 1):
        if not row:
            continue
        meta, filename = row.split(b"\t", 1)
        if filename.split(b"/", 1)[0] in {
            b".pytest_cache",
            b".scopeaudit",
            b".tox",
            b".nox",
            b".venv",
        }:
            continue
        if pos > MAX_ENTRIES:
            raise InputError("Git preview index exceeds 250,000 paths")
        try:
            path = decode_path(filename)
        except InputError:
            out.special += 1
            continue
        if python_only and not (
            path.endswith(".py") or path in CONFIGS or fixture_file(path, fixtures)
        ):
            continue
        out.count += 1
        mode, kind, oid, n = meta.split()
        if mode not in (b"100644", b"100755") or kind != b"blob" or n == b"-":
            out.special += 1
            continue
        length = int(n)
        out.data_bytes += length
        out.max_size = max(length, out.max_size)
        if test_path(path, extra):
            if not path.endswith(".py") and path not in CONFIGS:
                out.data[path] = oid.decode("ascii")
            out.old_tests_size += length
            out.test_max = max(out.test_max, length)
        if path in CONFIGS:
            out.configs[path] = oid.decode("ascii")
        if not path.endswith(".py"):
            continue
        out.sources[path] = oid.decode("ascii")
        out.lengths[out.sources[path]] = length
        if len(out.sources) > MAX_MODULES:
            raise InputError("Git preview exceeds 50,000 Python modules")
    return out


@dataclass
class Pool:
    root: Path
    sizes: dict[str, int]
    cached: dict[str, bytes] = field(default_factory=dict)
    total: int = 0

    def get(self, oid: str) -> bytes:
        if oid not in self.cached:
            size = self.sizes[oid]
            if (
                size > MAX_BLOB
                or self.total + size > MAX_BYTES
                or len(self.cached) >= 2 * MAX_READ
            ):
                raise InputError("Planning source budget exceeded")
            # The immutable ls-tree inventory already supplied the type and size.
            # Avoid a second Git batch-check for each single demanded module.
            body = git(self.root, "cat-file", "blob", oid)
            if len(body) != size:
                raise InputError("Git blob size changed")
            self.cached[oid] = body
            self.total += size
        return self.cached[oid]


class Sources(Mapping[str, bytes]):
    def __init__(self, paths: dict[str, str], pool: Pool):
        self.paths = paths
        self.pool = pool

    def __iter__(self) -> Iterator[str]:
        return iter(self.paths)

    def __len__(self) -> int:
        return len(self.paths)

    def __contains__(self, key: object) -> bool:
        return key in self.paths

    def __getitem__(self, key: str) -> bytes:
        return self.pool.get(self.paths[key])


@dataclass
class Preview:
    base: str
    head: str
    old: Sources
    new: Sources
    product_changes: set[str]
    blockers: list[str]
    data_changes: int = 0

    def details(self) -> Fact:
        return {
            "scope": "static_index",
            "test_data_changes": self.data_changes,
            "replay_blockers": self.blockers,
            "indexed_python_files": len(self.new.keys() | self.old.keys()),
            "planner_blobs_read": len(self.new.pool.cached),
            "planner_bytes_read": self.new.pool.total,
        }


def preview(
    root: Path,
    base: str,
    head: str,
    extra: tuple[str, ...],
    *,
    python_only: bool = False,
    fixtures: tuple[str, ...] = (),
) -> Preview:
    a, b = (
        inventory(root, rev, extra, python_only=python_only, fixtures=fixtures)
        for rev in (base, head)
    )
    for folder in fixtures:
        if not any(fixture_file(p, (folder,)) for p in a.data.keys() | b.data.keys()):
            raise InputError("No supported fixture data under " + folder)
    pool = Pool(root, {**a.lengths, **b.lengths})
    test_old = {p: v for p, v in a.sources.items() if test_path(p, extra)}
    products = {p: v for p, v in b.sources.items() if not test_path(p, extra)}
    blockers = []
    if not test_old or not b.sources.keys() - products.keys():
        blockers.append("missing_tests")
    if a.special or b.special:
        blockers.append("special_entries")
    if a.configs != b.configs:
        blockers.append("configuration_changed")
    if max(a.count, b.count) > MAX_FILES:
        blockers.append("file_count")
    if (
        max(a.test_max, b.max_size) > MAX_BLOB
        or max(
            b.data_bytes, b.data_bytes - b.old_tests_size + a.old_tests_size, a.old_tests_size
        )
        > MAX_BYTES
    ):
        blockers.append("size_limit")
    return Preview(
        base,
        head,
        Sources({**products, **test_old}, pool),
        Sources(b.sources, pool),
        {p for p, v in products.items() if a.sources.get(p) != v},
        blockers,
        sum(a.data.get(p) != b.data.get(p) for p in a.data.keys() | b.data.keys()),
    )
