"""Compare actual saved files across an editing session. Never run project code."""

from __future__ import annotations

import ast
import base64
import hashlib
import json
import os
import stat
import warnings
from pathlib import Path
from uuid import uuid4

from . import __version__, crossfile, integrity, issues
from .catalog import language
from .facts import Fact
from .gitdiff import compare_contents
from .gitio import (
    CONFIGS,
    MAX_BLOB,
    MAX_BYTES,
    MAX_FILES,
    InputError,
    git,
    read_disk,
    read_tree,
    relative,
    root_path,
    tree,
)
from .gitio import test_path as is_test
from .model import timestamp
from .project import CONFIG, FILES, Settings, read_policy, settings
from .source_index import fixture_file, fixture_roots
from .store import NAME, StoreError, _publish, _reject_link

SCHEMA = "scopeaudit.guard/1"
# Save tests, configuration and explicit fixture data. Product bodies stay on disk.
MAX_SAVED = 48 * 1024 * 1024
MAX_RECORD = 80 * 1024 * 1024
POLICY_FILES = {*FILES, ".gitignore"}


def _hex(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def _location(root: Path, name: str, create: bool) -> Path:
    if not NAME.fullmatch(name):
        raise InputError(
            "Use a guard name of 1..64 letters, digits, _ or -, starting with a letter or digit"
        )
    folder = (
        Path(git(root, "rev-parse", "--absolute-git-dir").decode("utf8").rstrip("\r\n"))
        / "scopeaudit-guard"
    )
    try:
        _reject_link(folder)
        if create:
            folder.mkdir(mode=0o700, exist_ok=True)
        p = folder / ("session-" + name + ".json")
        _reject_link(p)
    except StoreError as exc:
        raise InputError("Refusing a linked guard path") from exc
    return p


def _capture(
    root: Path,
    cfg: Settings,
    *,
    source: dict[str, bytes] | None = None,
    fixtures: tuple[str, ...] = (),
    index: dict[str, list[Fact]] | None = None,
    prior: dict[str, str] | None = None,
) -> tuple[dict[str, bytes], dict[str, str], dict[str, str]]:
    def include(path: str) -> bool:
        return path in POLICY_FILES or (
            not cfg.excludes(path)
            and (integrity.relevant(path) or path in CONFIGS or fixture_file(path, fixtures))
        )

    state = tree(root, include=include)
    if state.special:
        raise InputError(
            "Guard needs ordinary files for its scope. Check symlinks and submodules."
        )
    files: dict[str, bytes] = {}
    products = {}
    policy = {}
    total = saved = 0
    for path in sorted(state.entries.keys() | POLICY_FILES):
        if path not in state.entries and not os.path.lexists(root / path):
            continue
        data = read_disk(root, path)
        total += len(data)
        if total > MAX_BYTES:
            raise InputError(
                "Guard scope exceeds 128 MiB. Exclude unrelated directories before starting."
            )
        if path in POLICY_FILES:
            policy[path] = _hex(data)
        if (
            index is not None
            and integrity.relevant(path)
            and (not prior or prior.get(path) != _hex(data))
        ):
            markers = integrity.facts(path, data, testing=is_test(path, cfg.test_roots))
            index[path] = markers if prior is not None else integrity.compact(markers)
        if (
            path in CONFIGS
            or path == CONFIG
            or fixture_file(path, fixtures)
            or (path.endswith(".py") and is_test(path, cfg.test_roots))
        ):
            saved += len(data)
            if saved > MAX_SAVED:
                raise InputError("Guard test and configuration snapshot exceeds 48 MiB")
            files[path] = data
        elif path.endswith(".py"):
            products[path] = _hex(data)
            if source is not None:
                source[path] = data
    return files, products, policy


def _ref(root: Path) -> str:
    # A new repository with staged or untracked files can still be protected.
    try:
        return git(root, "rev-parse", "--verify", "HEAD").decode().strip()
    except InputError:
        return "UNBORN"


def _load(file: Path, root: Path, name: str) -> tuple[Fact, dict[str, bytes]]:
    if not file.exists():
        raise InputError(
            "Guard session not found. Start it before editing with scopeaudit guard start."
        )
    attrs = file.lstat()
    if not stat.S_ISREG(attrs.st_mode) or attrs.st_size > MAX_RECORD:
        raise InputError("Invalid guard record")
    try:
        record = json.loads(file.read_bytes())
        if (
            not isinstance(record, dict)
            or record["schema"] != SCHEMA
            or record["name"] != name
            or record["root"] != _hex(os.fsencode(root))
            or not isinstance(record["created_at"], str)
            or not isinstance(record["head"], str)
            or not isinstance(record["extra"], list)
            or not isinstance(record.get("fixtures", []), list)
            or not all(isinstance(x, str) for x in record.get("fixtures", []))
            or len(record["extra"]) > 128
            or not all(isinstance(p, str) and relative(p) for p in record["extra"])
            or record.get("checksum")
            != issues.digest({k: v for k, v in record.items() if k != "checksum"})
        ):
            raise ValueError
        integrity.validate_saved(record.get("integrity", {}))
        for key in ("files", "products", "policy"):
            items = record[key]
            if (
                not isinstance(items, dict)
                or len(items) > MAX_FILES + len(POLICY_FILES)
                or not all(relative(k) and isinstance(v, str) for k, v in items.items())
            ):
                raise ValueError
        files = {k: base64.b64decode(v, validate=True) for k, v in record["files"].items()}
        if (
            any(len(v) > MAX_BLOB for v in files.values())
            or sum(map(len, files.values())) > MAX_SAVED
        ):
            raise ValueError
        return record, files
    except (KeyError, TypeError, ValueError, RecursionError, OverflowError) as exc:
        raise InputError("Invalid or damaged guard session. No comparison was made.") from exc


def _options(files: dict[str, bytes], extra: tuple[str, ...], name: str) -> Settings:
    from dataclasses import replace

    cfg = settings({k: files[k] for k in FILES if k in files}, "GUARD/" + name)
    return replace(cfg, test_roots=tuple(dict.fromkeys((*cfg.test_roots, *extra))))


def _info(record: Fact) -> Fact:
    return {
        "name": record["name"],
        "fixture_roots": record.get("fixtures", []),
        "snapshot_id": record["checksum"],
        "started": record["created_at"],
        "head": record["head"],
        "protected_files": len(record["files"]),
        "product_files": len(record["products"]),
    }


def _delta(old: dict[str, str], new: dict[str, str]) -> list[str]:
    return sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k))


def session(
    repo: Path,
    action: str,
    *,
    name: str = "default",
    extras: tuple[str, ...] = (),
    fixtures: tuple[str, ...] = (),
    lang: str | None = None,
    fail_on: str = "review",
) -> tuple[Fact, int]:
    """A checksum detects accidental damage, not tampering by an actor with filesystem access."""
    root = root_path(repo)
    file = _location(root, name, action == "start")
    if (extras or fixtures) and action != "start":
        raise InputError("Set extra test roots at guard start")
    if action == "start":
        if file.exists():
            raise InputError(
                "Guard already exists. Choose another --name or explicitly clear this session."
            )
        if len(extras) > 128:
            raise InputError("Too many guard test roots")
        for path in extras:
            relative(path)
        policy = read_policy(root)
        cfg = _options(policy, extras, name)
        roots = fixture_roots(fixtures, cfg.test_roots)
        markers: dict[str, list[Fact]] = {}
        files, products, hashes = _capture(root, cfg, fixtures=roots, index=markers)
        if sum(map(len, markers.values())) > integrity.MAX_MARKS:
            raise InputError("Too many guard integrity markers")
        for folder in roots:
            if not any(fixture_file(p, (folder,)) for p in files):
                raise InputError("No supported fixture files under " + folder)
        if any(hashes.get(p) != (_hex(policy[p]) if p in policy else None) for p in FILES):
            raise InputError("Policy changed while capturing the workspace. Retry guard start.")
        if not any(p.endswith(".py") for p in files):
            raise InputError(
                "No test files in the saved workspace. Try guard start --test-root PATH."
            )
        for path, data in files.items():
            if path.endswith(".py"):
                try:
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore")
                        ast.parse(data, filename=path)
                except (
                    SyntaxError,
                    ValueError,
                    LookupError,
                    RecursionError,
                    OverflowError,
                ) as exc:
                    raise InputError(
                        f"Cannot protect an unparseable starting test: {path}"
                    ) from exc
        record: Fact = {
            "schema": SCHEMA,
            "name": name,
            "created_at": timestamp(),
            "head": _ref(root),
            "root": _hex(os.fsencode(root)),
            "extra": list(extras),
            "fixtures": list(roots),
            "products": products,
            "integrity": markers,
            "policy": hashes,
            "files": {p: base64.b64encode(data).decode("ascii") for p, data in files.items()},
        }
        record["checksum"] = issues.digest(record)
        raw = json.dumps(record, ensure_ascii=True, separators=(",", ":"))
        if len(raw) > MAX_RECORD:
            raise InputError("Guard record exceeds size limit")
        try:
            _publish(file, raw)
        except (StoreError, FileExistsError) as exc:
            raise InputError(
                "Guard was not saved. Another session or a storage error prevented creation."
            ) from exc
        return {"status": "STARTED", **_info(record), "lang": lang or cfg.lang}, 0
    record, before = _load(file, root, name)
    if action == "clear":
        file.unlink()
        if name.startswith("agent-"):
            file.with_suffix(".notice").unlink(missing_ok=True)
        return {"status": "CLEARED", **_info(record), "lang": lang or "en"}, 0
    if action == "status":
        return {"status": "ACTIVE", **_info(record), "lang": lang or "en"}, 0
    if action != "check":
        raise InputError("Unknown guard action")
    return review_session(root, record, before, lang, fail_on)


def review_session(
    root: Path,
    record: Fact,
    before: dict[str, bytes],
    lang: str | None,
    fail_on: str,
    *,
    source: dict[str, bytes] | None = None,
    after_view: dict[str, bytes] | None = None,
) -> tuple[Fact, int]:
    """Read one consistent set of bytes for both review and optional local replay."""
    from .ci import gate
    from .triage import guide

    name = record["name"]
    cfg = _options(before, tuple(record["extra"]), name)
    roots = fixture_roots(record.get("fixtures", []), cfg.test_roots)
    index: dict[str, list[Fact]] = {}
    after, products, hashes = _capture(
        root, cfg, source=source, fixtures=roots, index=index, prior=record["products"]
    )
    if after_view is not None:
        after_view.update(after)
    data_delta = [
        p
        for p in sorted(before.keys() | after.keys())
        if fixture_file(p, roots) and before.get(p) != after.get(p)
    ]
    before = before.copy()
    for view in (before, after):
        view.pop(CONFIG, None)
        for data_path in [p for p in view if fixture_file(p, roots)]:
            view.pop(data_path)
    delta = _delta(record["products"], products)

    def product() -> crossfile.Product | None:
        # Guard keeps hashes only. Don't infer a deletion from a dirty initial file.
        if len(delta) != 1 or delta[0] not in record["products"]:
            return None
        path = delta[0]
        start = tree(root, record["head"], pinned=True, include=lambda key: key == path)
        old = read_tree(root, start, start.entries).get(path)
        if old is None or _hex(old) != record["products"][path]:
            return None
        new = read_disk(root, path) if path in products else b""
        if path in products and _hex(new) != products[path]:
            return None
        return record["products"].keys() | products.keys(), path, old, new

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        d = compare_contents(
            before,
            after,
            "GUARD/" + name,
            "WORKTREE",
            witness=True,
            product=product,
            lang=language(lang or cfg.lang),
        )
    if "integrity" in record:
        additional = []
        for path in sorted(record["integrity"].keys() | index.keys()):
            if path not in index and path in products:
                continue
            change = (
                "added"
                if path not in record["integrity"]
                else "deleted"
                if path not in index
                else "modified"
            )
            additional.extend(
                integrity.delta(
                    path, record["integrity"].get(path, []), index.get(path, []), change
                )
            )
        integrity.link_inputs(additional, after, set(products), cfg.test_roots)
        integrity.attach(d, additional)
    # A guard never accepts a new finding based on a post-edit baseline.
    issues.apply(d, cfg, None, True)
    changed = _delta(record["policy"], hashes)
    d["policy_files_changed"] = changed
    d["guard"] = {
        **_info(record),
        "current_head": _ref(root),
        "changed_products": delta,
        "changed_fixtures": data_delta,
        "policy_changed": changed,
        "start_policy": cfg.source,
    }
    if (changed or data_delta) and d["status"] in ("NO_SIGNAL", "NO_CHANGES"):
        d["status"] = "REVIEW"
    d.update(
        command="diff",
        created_at=timestamp(),
        run_id=uuid4().hex,
        schema_version=1,
        plugin_version=__version__,
    )
    rc = gate(d, fail_on)
    d["gate"] = {"policy": fail_on, "code": rc}
    d["triage"] = guide(d, fail_on)
    return d, rc
