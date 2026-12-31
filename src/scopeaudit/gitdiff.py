"""Before/after snapshots for a read-only Git review."""

from __future__ import annotations

import configparser
import tomllib
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path, PurePosixPath

from . import crossfile, integrity, issues, oracle
from .catalog import language
from .facts import Fact
from .file_review import FileCache, analyze_file
from .gitio import (
    CONFIGS,
    InputError,
    Tree,
    git,
    read_pair,
    read_tree,
    relative,
    resolve,
    root_path,
    test_path,
    tree,
)
from .notices import clean, signals
from .project import BASELINE, read_policy, settings
from .static import compare_sources, rule_text
from .witness import priority


def _test_config(path: str, content: bytes | None) -> object:
    if not content:
        return {}
    try:
        text = content.decode("utf-8-sig")
        if path.endswith(".toml"):
            data = tomllib.loads(text)
            return data.get("tool", {}).get("pytest", {}) if path == "pyproject.toml" else data
        cfg = configparser.RawConfigParser()
        cfg.read_string(text)
        return {key: dict(cfg[key]) for key in ("pytest", "tool:pytest") if key in cfg}
    except (ValueError, UnicodeError, configparser.Error, AttributeError, RecursionError):
        return content


def review(
    root: Path,
    base: str,
    head: str | None,
    *,
    staged: bool = False,
    witness: bool = False,
    snapshot: bool = False,
    extra: tuple[str, ...] = (),
    merge_base: bool = False,
    focus: str | None = None,
    cache: FileCache | None = None,
    policy_revision: str | None = None,
    planning: bool = False,
    no_config: bool = False,
    no_baseline: bool = False,
    lang: str | None = None,
) -> Fact:
    root = root_path(root)
    if policy_revision is not None and no_config:
        raise InputError("Cannot bypass trusted PR policy")
    policy_files = {} if no_config else read_policy(root, policy_revision)
    cfg = settings(policy_files, policy_revision)
    extra = tuple(dict.fromkeys((*cfg.test_roots, *extra)))
    if focus and cfg.excludes(focus):
        raise InputError("Focused file excluded by project settings")
    if staged and head:
        raise InputError("Use either the index or a commit")
    if focus is not None:
        relative(focus)
        if not focus.endswith(".py") or not test_path(focus, extra):
            raise InputError(
                "Expected a repository-relative Python test file. Supply --test-root for custom directories."
            )

    def include(p: str) -> bool:
        if focus:
            return p == focus
        return (
            p in CONFIGS
            or (p.endswith(".py") and test_path(p, extra))
            or (not snapshot and not planning and integrity.relevant(p))
        ) and not cfg.excludes(p)

    if snapshot:
        if staged or base != "HEAD" or witness or merge_base:
            raise InputError("Snapshot scans a commit. Use --head only.")
        right = tree(root, head or "HEAD", include=include)
        left = Tree("SNAPSHOT", {}, [])
    elif merge_base:
        if not head:
            raise InputError("A head revision is required for merge base")
        pinned = resolve(root, head)
        base_id = resolve(root, base)
        ancestor = git(root, "merge-base", base_id, pinned).decode("ascii").strip()
        left = tree(root, ancestor, pinned=True, include=include)
        right = tree(root, pinned, pinned=True, include=include)
    elif cache is not None and head is None:
        # Only the editor uses the persistent cache. Pin the commit before
        # reading the index. Independent read-only Git processes can overlap.
        from concurrent.futures import ThreadPoolExecutor

        pinned = resolve(root, base)
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="scopeaudit-tree") as pool:
            prior = pool.submit(tree, root, pinned, pinned=True, include=include)
            right = tree(root, head, staged=staged, include=include)
            left = prior.result()
    else:
        left = tree(root, base, include=include)
        right = tree(root, head, staged=staged, include=include)
    if focus and not (left.entries or right.entries or left.special or right.special):
        raise InputError("File not found in either selected revision")
    result = diff_trees(
        root,
        left,
        right,
        extra=extra,
        witness=witness,
        cache=cache,
        lang=language(cfg.lang if lang is None else lang),
    )
    if snapshot:
        result["snapshot"] = True
    if focus:
        result["focus"] = focus
    issues.apply(result, cfg, policy_files.get(BASELINE), no_baseline or no_config)
    return result


def diff_trees(
    root: Path,
    left: Tree,
    right: Tree,
    *,
    witness: bool = False,
    extra: tuple[str, ...] = (),
    cache: FileCache | None = None,
    lang: str = "en",
) -> Fact:
    def relevant(p: str) -> bool:
        return p in CONFIGS or (test_path(p, extra) and p.endswith(".py"))

    special = {f for f in left.special + right.special if relevant(f)}
    paths = {
        p
        for p in left.entries.keys() | right.entries.keys()
        if relevant(p) and left.entries.get(p) != right.entries.get(p)
    }
    before, after = read_pair(root, left, right, paths)

    def peers() -> dict[str, bytes]:
        common = left.entries.keys() & right.entries.keys() - paths
        return read_tree(root, right, (p for p in common if p.endswith(".py") and relevant(p)))

    products: dict[str, tuple[bytes, bytes]] = {}
    extra_rows = integrity.review(root, left, right, before, after, extra, products)

    def product() -> crossfile.Product | None:
        if len(products) != 1 or left.special or right.special:
            return None
        path, (old, new) = next(iter(products.items()))
        return left.entries.keys() | right.entries.keys(), path, old, new

    report = compare_contents(
        before,
        after,
        left.name,
        right.name,
        special=special,
        peers=peers,
        product=product,
        witness=witness,
        cache=cache,
        lang=lang,
    )

    integrity.attach(report, extra_rows)
    return report


def compare_contents(
    before: dict[str, bytes],
    after: dict[str, bytes],
    left_name: str,
    right_name: str,
    *,
    special: set[str] | None = None,
    peers: crossfile.Peers | None = None,
    product: Callable[[], crossfile.Product | None] | None = None,
    witness: bool = False,
    cache: FileCache | None = None,
    lang: str = "en",
) -> Fact:
    """Common evidence pipeline for Git trees and saved pre-edit workspaces."""
    special = special or set()
    paths = before.keys() | after.keys()
    checks: dict[str, list[Fact]] = {
        key: [] for key in ("local_checks", "witnesses", "predicate_changes")
    }
    initial_hits = cache.hits if cache else 0
    initial_misses = cache.misses if cache else 0
    files = []
    updated = set()
    support = []
    old: dict[str, Fact] = {}
    new: dict[str, Fact] = {}
    for p in sorted(paths | special):
        a, b = before.get(p), after.get(p)
        if p in special:
            new[p] = {"error": "file_unavailable"}
            files.append({"path": p, "change": "unsupported"})
            continue
        if (
            a is not None
            and b is not None
            and (a is b or a.replace(b"\r\n", b"\n") == b.replace(b"\r\n", b"\n"))
        ):
            continue
        files.append(
            {
                "path": p,
                "change": "added" if a is None else "deleted" if b is None else "modified",
            }
        )
        if p in CONFIGS:
            if left_name != "SNAPSHOT" and _test_config(p, a) != _test_config(p, b):
                support.append(p)
            continue
        if left_name != "SNAPSHOT" and PurePosixPath(p).name == "conftest.py":
            support.append(p)
        evidence = cache.review(p, a, b, witness) if cache else analyze_file(p, a, b, witness)
        if evidence.get("updated_helpers"):
            updated.add(p)
        if a is not None:
            old[p] = evidence["old"]
        if b is not None:
            new[p] = evidence["new"]
        for key, records in checks.items():
            records.extend({"path": p, **r} for r in evidence[key])
    if left_name == "SNAPSHOT":
        for file in new.values():
            for summary in file.get("tests", {}).values():
                summary["marks"] = {}
    if updated:
        checks["predicate_changes"].extend(crossfile.compare(before, after, updated, peers))
    result = compare_sources(old, new, support=tuple(support))
    removed = [f for f in result["findings"] if f["rule"] == "test_removed"]
    if product and len(removed) == 1 and result["status"] == "REVIEW":
        item = removed[0]
        path = item["path"]
        with suppress(InputError, OSError, ValueError, RecursionError, OverflowError):
            context = product()
            pair = before[path], after.get(path, b"")
            if context and (target := crossfile.retired(path, item["test"], *pair, context)):
                item.update(severity="review", co_deleted=target)
                result["counts"]["high"] -= 1
                result["counts"]["review"] += 1
    if cache:
        result["cache"] = {
            "hits": cache.hits - initial_hits,
            "misses": cache.misses - initial_misses,
        }
    if left_name != "SNAPSHOT":
        result["predicate_changes"] = checks["predicate_changes"]
        result["directional_priority"] = oracle.priority(result, result["predicate_changes"])
        if result["status"] == "NO_SIGNAL" and result["directional_priority"]:
            result["status"] = "REVIEW"
    if witness:
        result.update(checks)
        result["bounded_priority"] = priority(result, result["witnesses"])
        if result["status"] == "NO_SIGNAL" and any(w["lost"] for w in result["witnesses"]):
            result["status"] = "REVIEW"
    result.update(base=left_name, head=right_name, files=files)
    if not files:
        result["status"] = "NO_CHANGES"
    result["lang"] = lang
    if lang == "zh":
        for entry in result["findings"]:
            _, entry["title"], entry["advice"] = rule_text(entry["rule"], lang)
    for item in removed:
        if "co_deleted" in item:
            subject = clean(item["co_deleted"], 160)
            item["advice"] = (
                f"同步删除了 {subject}。请确认对应行为确已移除。"
                if lang == "zh"
                else f"Also removed {subject}. Verify the behavior was retired."
            )
    result["signals"] = signals(result)
    issues.identify(result, old, new)
    if left_name != "SNAPSHOT":
        from .repair import advice

        advice(result["signals"], before, after, lang)
    return result
