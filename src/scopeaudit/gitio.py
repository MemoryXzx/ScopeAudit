"""Read Git objects directly, without touching the index, checkout or hooks."""

from __future__ import annotations

import hashlib
import io
import os
import re
import stat
import subprocess
from collections.abc import Callable, Iterable
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache, wraps
from pathlib import Path, PurePosixPath
from typing import ParamSpec, TypeVar

MAX_FILES = 20000
MAX_BLOB = 12 * 1024 * 1024
MAX_BYTES = 128 * 1024 * 1024


class InputError(Exception):
    """Controlled CLI error; never convert it to a successful scan."""


@lru_cache(maxsize=4096)
def relative(value: str) -> str:
    """Reject ambiguous paths before copying any content to a scratch tree."""
    path = PurePosixPath(value)
    if (
        not value
        or not value.isprintable()
        or "\\" in value
        or ":" in value
        or path.is_absolute()
        or path.as_posix() != value
        or value == "."
        or any(p == ".." or p.lower() == ".git" for p in path.parts)
    ):
        raise InputError("Unsafe or ambiguous repository path")
    if os.name == "nt" and any(
        re.fullmatch(r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?", p, re.I)
        or p.endswith((" ", "."))
        or any(ch in p for ch in '*?"<>|')
        for p in path.parts
    ):
        raise InputError("Unsupported Windows path in Git tree")
    return value


def decode_path(value: bytes) -> str:
    try:
        return relative(value.decode("utf-8"))
    except UnicodeDecodeError as e:
        raise InputError("Git filenames must be valid UTF-8") from e


Args = ParamSpec("Args")
Result = TypeVar("Result")
ReadKey = tuple[Path, tuple[str, ...]]
_PINNED: ContextVar[dict[ReadKey, bytes] | None] = ContextVar(
    "scopeaudit_pinned_reads", default=None
)
_OBJECT = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")


def pinned_reads(fn: Callable[Args, Result]) -> Callable[Args, Result]:
    """Reuse verified Git objects only within a single review, including nested adapters."""

    @wraps(fn)
    def run(*args: Args.args, **kwargs: Args.kwargs) -> Result:
        if _PINNED.get() is not None:
            return fn(*args, **kwargs)
        token = _PINNED.set({})
        try:
            return fn(*args, **kwargs)
        finally:
            _PINNED.reset(token)

    return run


def _can_reuse(args: tuple[str, ...]) -> bool:
    if args == ("rev-parse", "--show-toplevel"):
        return True
    if args[:3] == ("rev-parse", "--verify", "--end-of-options") and len(args) == 4:
        return _OBJECT.fullmatch(args[-1].removesuffix("^{commit}")) is not None
    if args[:2] == ("cat-file", "blob") and len(args) == 3:
        return _OBJECT.fullmatch(args[-1]) is not None
    if (
        args[:3] in (("ls-tree", "-rz", "--full-tree"), ("ls-tree", "-z", "-l"))
        and len(args) >= 4
    ):
        return _OBJECT.fullmatch(args[3]) is not None
    return False


def git(root: Path, *args: str, request: bytes = b"") -> bytes:
    memo = _PINNED.get()
    if memo is None or request or not _can_reuse(args):
        return _read(root, *args, request=request)
    key = (root, args)
    if key in memo:
        return memo[key]
    result = _read(root, *args)
    if len(memo) < 32 and sum(map(len, memo.values())) + len(result) <= 16 * 1024 * 1024:
        memo[key] = result
    return result


def _read(root: Path, *args: str, request: bytes = b"", index: Path | None = None) -> bytes:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    if index is not None:
        env["GIT_INDEX_FILE"] = os.fspath(index)
    env.update(
        GIT_OPTIONAL_LOCKS="0",
        GIT_TERMINAL_PROMPT="0",
        GIT_NO_LAZY_FETCH="1",
        GIT_NO_REPLACE_OBJECTS="1",
    )
    try:
        p = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "--no-pager", *args],
            cwd=root,
            env=env,
            input=request,
            capture_output=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InputError("Unable to run Git. Check the repository, PATH and timeout.") from exc
    if p.returncode:
        raise InputError(
            f"git {args[0]} failed. Check repository access, revision and local objects."
        )
    return p.stdout


def root_path(directory: Path) -> Path:
    return Path(
        git(directory, "rev-parse", "--show-toplevel").decode("utf-8").rstrip("\r\n")
    ).resolve()


def resolve(root: Path, ref: str) -> str:
    if not ref or ref.startswith("-") or not ref.isprintable() or ":" in ref:
        raise InputError("Invalid Git revision")
    oid = git(root, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip()
    if not re.fullmatch(rb"[0-9a-f]{40,64}", oid):
        raise InputError("Expected a Git commit")
    key = oid.decode("ascii")
    if (memo := _PINNED.get()) is not None and len(memo) < 32:
        memo[root, ("rev-parse", "--verify", "--end-of-options", key + "^{commit}")] = (
            oid + b"\n"
        )
    return key


@dataclass
class Tree:
    name: str
    entries: dict[str, str]  # name -> Git object id or WORKTREE
    special: list[str]


def tree(
    root: Path,
    revision: str | None = None,
    *,
    staged: bool = False,
    pinned: bool = False,
    include: Callable[[str], bool] | None = None,
) -> Tree:
    """Tracked snapshots. Only 'diff' allows the on-disk and index views."""
    entries: dict[str, str] = {}
    special: list[str] = []
    if revision is not None:
        if pinned and not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", revision):
            raise InputError("Expected a pinned Git commit")
        name = revision if pinned else resolve(root, revision)
        rows = git(root, "ls-tree", "-rz", "--full-tree", name)
    else:
        name = "INDEX" if staged else "WORKTREE"
        args = ("ls-files", "--cached", "--stage", "-z")
        if staged and (override := os.getenv("GIT_INDEX_FILE")):
            # git commit --only and partial commits may use a temporary
            # index. Do not silently scan the wrong set of changes.
            folder = Path(
                git(root, "rev-parse", "--absolute-git-dir").decode("utf8").rstrip("\r\n")
            )
            index = root / override
            if (
                not index.is_file()
                or index.is_symlink()
                or index.resolve().parent != folder.resolve()
            ):
                raise InputError(
                    "Expected an ordinary commit index in this worktree's Git directory"
                )
            rows = _read(root, *args, index=index.resolve())
        else:
            rows = git(root, *args)
        if not staged:
            untracked = git(root, "ls-files", "--others", "--exclude-standard", "-z")
            rows += b"".join(b"100644 - 0\t" + p + b"\0" for p in untracked.split(b"\0") if p)
    for row in rows.split(b"\0"):
        if not row:
            continue
        metadata, raw = row.split(b"\t", 1)
        path = decode_path(raw)
        if path.split("/")[0] in (".scopeaudit", ".pytest_cache", ".venv", ".tox", ".nox"):
            continue
        mode, second, third = metadata.decode().split()
        if revision is None and third != "0":
            raise InputError("Unmerged paths. Resolve the Git conflict before comparing.")
        if include is not None and not include(path):
            continue
        if mode not in ("100644", "100755"):
            special.append(path)
            continue
        if name == "WORKTREE":
            disk = root / path
            if not disk.exists():
                continue
            entries[path] = "WORKTREE"
        else:
            entries[path] = third if revision else second
        if len(entries) > MAX_FILES:
            raise InputError("Repository exceeds the 20,000 file limit")
    return Tree(name, entries, special)


def blobs(
    root: Path, ids: Iterable[str], *, groups: tuple[tuple[str, ...], ...] = ()
) -> dict[str, bytes]:
    unique = sorted(set(ids))
    if not unique:
        return {}
    request = "".join(i + "\n" for i in unique).encode("ascii")
    sizes = git(root, "cat-file", "--batch-check", request=request).splitlines()
    if len(sizes) != len(unique):
        raise InputError("Incomplete Git object inventory")
    lengths = {}
    total = 0
    for key, row in zip(unique, sizes, strict=True):
        parts = row.split()
        if len(parts) != 3 or parts[0].decode() != key or parts[1] != b"blob":
            raise InputError("A required Git blob is not available")
        size = int(parts[2])
        total += size
        lengths[key] = size
        if size > MAX_BLOB or (not groups and total > MAX_BYTES):
            raise InputError("Snapshot exceeds the size limit (12 MiB per file, 128 MiB total)")
    if groups and (
        set(unique) != {k for group in groups for k in group}
        or len(groups) > 2
        or any(sum(lengths[k] for k in group) > MAX_BYTES for group in groups)
    ):
        raise InputError("Expanded snapshot exceeds 128 MiB")
    reader = io.BytesIO(git(root, "cat-file", "--batch", request=request))
    data = {}
    for key in unique:
        oid, kind, length = reader.readline().split()
        body = reader.read(int(length))
        if (
            oid.decode() != key
            or kind != b"blob"
            or len(body) != int(length)
            or reader.read(1) != b"\n"
        ):
            raise InputError("Invalid Git batch response")
        data[key] = body
    return data


def read_disk(root: Path, path: str) -> bytes:
    current = root
    for part in PurePosixPath(relative(path)).parts:
        current = current / part
        attrs = current.lstat()
        if (
            stat.S_ISLNK(attrs.st_mode)
            or getattr(attrs, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise InputError("Linked working tree paths cannot be scanned safely")
    if not stat.S_ISREG(attrs.st_mode) or attrs.st_size > MAX_BLOB:
        raise InputError("Expected a regular test file of at most 12 MiB")
    return current.read_bytes()


def read_tree(root: Path, view: Tree, names: Iterable[str]) -> dict[str, bytes]:
    paths = sorted(set(names))
    if view.name == "WORKTREE":
        data = {}
        total = 0
        for p in paths:
            data[p] = read_disk(root, p)
            total += len(data[p])
            if total > MAX_BYTES:
                raise InputError("Working tree selection exceeds 128 MiB")
        return data
    content = blobs(root, (view.entries[p] for p in paths))
    total = sum(len(content[view.entries[p]]) for p in paths)
    if total > MAX_BYTES:
        raise InputError("Expanded snapshot exceeds 128 MiB")
    return {p: content[view.entries[p]] for p in paths}


def test_path(name: str, extra: tuple[str, ...] = ()) -> bool:
    """Treat test support/data as part of tests when overlaying two revisions."""
    p = PurePosixPath(name)
    return (
        bool(set(p.parts[:-1]) & {"test", "tests", "testing"})
        or p.name == "conftest.py"
        or (
            p.suffix == ".py"
            and (
                p.name.startswith("test_")
                or p.name.endswith("_test.py")
                or p.name in {"test.py", "tests.py"}
            )
        )
        or any(name == prefix or name.startswith(prefix + "/") for prefix in extra)
    )


CONFIGS = {
    "pytest.ini",
    ".pytest.ini",
    "pytest.toml",
    ".pytest.toml",
    "pyproject.toml",
    "tox.ini",
    "setup.cfg",
}


def matches_blob(data: bytes, oid: str) -> bool:
    """Compare raw file bytes against the Git blob ID without running clean filters."""
    if len(oid) not in (40, 64):
        return False
    fingerprint = hashlib.new("sha1" if len(oid) == 40 else "sha256", usedforsecurity=False)
    fingerprint.update(f"blob {len(data)}\0".encode("ascii"))
    fingerprint.update(data)
    return fingerprint.hexdigest() == oid


def read_pair(
    root: Path, left: Tree, right: Tree, paths: set[str]
) -> tuple[dict[str, bytes], dict[str, bytes]]:
    """Read each unique blob once, preserving per-side expansion limits."""
    a, b = paths & left.entries.keys(), paths & right.entries.keys()
    if right.name == "WORKTREE":
        # Never infer unmodified content from timestamps, the index or git status.
        disk = read_tree(root, right, b)
        clean = {p for p in a & b if matches_blob(disk[p], left.entries[p])}
        before = read_tree(root, left, a - clean)
        before.update({p: disk[p] for p in clean})
        if sum(map(len, before.values())) > MAX_BYTES:
            raise InputError("Expanded snapshot exceeds 128 MiB")
        return before, disk
    if left.name == "WORKTREE":
        return read_tree(root, left, a), read_tree(root, right, b)
    ids = tuple(left.entries[p] for p in a), tuple(right.entries[p] for p in b)
    content = blobs(root, (*ids[0], *ids[1]), groups=ids)
    return ({p: content[left.entries[p]] for p in a}, {p: content[right.entries[p]] for p in b})
