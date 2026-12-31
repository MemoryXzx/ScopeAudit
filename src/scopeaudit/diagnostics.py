"""Bounded, read-only preflight for an isolated pytest snapshot. Never import the project."""

from __future__ import annotations

import ast
import configparser
import re
import sys
import sysconfig
import tomllib
import warnings
from collections import defaultdict
from importlib import metadata
from pathlib import Path, PurePosixPath

from . import replay_profile
from .facts import Fact
from .gitio import CONFIGS, InputError, read_tree, test_path, tree

MAX_UNITS = 400
MAX_INPUT = 8 << 20
_LIMIT = 36
_DIST = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]{0,100})(?=\s*(?:$|[<>=!~;(\[]))")
_REQ = re.compile(r"requirements(?:[-_.](?:test|dev|testing|ci))?\.txt\Z", re.I)


def norm(name: str) -> str:
    return re.sub(r"[._-]+", "-", name).lower()


def _valid(name: str) -> bool:
    return len(name) <= 100 and name.isascii() and name.isidentifier()


def _declarations(files: dict[str, bytes]) -> dict[str, list[str]]:
    by_name: dict[str, set[str]] = defaultdict(set)

    def add(group: str, vals: object) -> None:
        if isinstance(vals, list):
            for s in vals[:500]:
                if isinstance(s, str) and (m := _DIST.match(s.strip())):
                    by_name[norm(m[1])].add(group)

    for name, data in files.items():
        if len(data) > 262144:
            continue
        try:
            text = data.decode("utf-8-sig")
            if name == "pyproject.toml":
                project = tomllib.loads(text).get("project", {})
                add("project", project.get("dependencies"))
                for group, vals in project.get("optional-dependencies", {}).items():
                    if norm(group) in ("tests", "test", "dev", "testing", "ci"):
                        add(norm(group), vals)
            elif name == "setup.cfg":
                cfg = configparser.RawConfigParser()
                cfg.read_string(text)
                add("project", cfg.get("options", "install_requires", fallback="").splitlines())
                for group in ("test", "tests", "dev", "ci", "testing"):
                    add(
                        group,
                        cfg.get("options.extras_require", group, fallback="").splitlines(),
                    )
            elif _REQ.fullmatch(name):
                add(name, text.splitlines())
        except (ValueError, TypeError, AttributeError, configparser.Error, RecursionError):
            continue
    return {k: sorted(v) for k, v in by_name.items()}


def installed() -> tuple[set[str], set[str], set[str]]:
    """Inspect metadata from site directories only. Never load entry points."""
    roots = sorted({s for k in ("purelib", "platlib") if (s := sysconfig.get_path(k))})
    packages = set()
    modules = set(sys.stdlib_module_names)
    plugins = set()
    for dist in metadata.distributions(path=roots):
        try:
            name = dist.metadata["Name"]
            if not name:
                continue
            packages.add(norm(name))
            modules.add(norm(name).replace("-", "_"))
            for s in (dist.read_text("top_level.txt") or "").splitlines():
                if _valid(s):
                    modules.add(s)
            for hook in dist.entry_points:
                if hook.group == "pytest11":
                    plugins.add(norm(name))
        except (ValueError, OSError, KeyError, TypeError, AttributeError):
            continue
    for path in roots:
        try:
            for f in Path(path).iterdir():
                mod = f.name.split(".", 1)[0]
                if _valid(mod) and (f.name == mod or f.suffix in (".py", ".pyd", ".so")):
                    modules.add(mod)
        except OSError:
            continue
    return packages, modules, plugins


def _names(raw: bytes) -> set[str]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        unit = ast.parse(raw)
    modules: set[str] = set()
    for stmt in unit.body:
        if isinstance(stmt, ast.Import):
            modules.update(alias.name.partition(".")[0] for alias in stmt.names)
        elif isinstance(stmt, ast.ImportFrom) and stmt.module and not stmt.level:
            modules.add(stmt.module.partition(".")[0])
    return {m for m in modules if _valid(m)}


def scan(
    root: Path,
    head: str | None,
    paths: tuple[str, ...],
    plugins: tuple[str, ...],
    mode: str,
    extra: tuple[str, ...],
) -> Fact:
    replay_profile.validate(mode, paths)
    for plugin in plugins:
        if not all(_valid(s) for s in plugin.split(".")):
            raise InputError("Invalid pytest plugin name")
    view = tree(
        root,
        head,
        include=lambda p: (
            p.endswith(".py") or p.rsplit("/", 1)[-1] in CONFIGS or bool(_REQ.fullmatch(p))
        ),
    )
    roots = tuple(dict.fromkeys((*paths, "src", "")))
    items = sorted(view.entries)
    missing_roots = [x for x in paths if not any(p.startswith(x + "/") for p in items)]
    candidate_paths: dict[str, set[str]] = defaultdict(set)
    found = set()
    units = []
    configs = []
    for path in items:
        p = PurePosixPath(path)
        if p.name in CONFIGS or _REQ.fullmatch(path):
            configs.append(path)
        if not path.endswith(".py"):
            continue
        parts = p.with_suffix("").parts
        if p.name == "conftest.py" or test_path(path, extra):
            units.append(path)
        for base in roots:
            if not base or path.startswith(base + "/"):
                name = parts[len(base.split("/")) if base else 0]
                if _valid(name):
                    found.add(name)
        for i, name in enumerate(parts):
            if i and _valid(name) and parts[i - 1] == "src":
                candidate_paths[name].add("/".join(parts[:i]))
    units.sort(key=lambda p: (not p.endswith("conftest.py"), p))
    used = 0
    sampled = 0
    problems = []
    imports: dict[str, list[str]] = defaultdict(list)
    settings: dict[str, bytes] = {}
    limited = len(units) > MAX_UNITS or len(configs) > 64
    selected = configs[:64] + units[:MAX_UNITS]
    for start in range(0, len(selected), 16):
        batch = selected[start : start + 16]
        try:
            data = read_tree(root, view, batch)
        except (OSError, InputError):
            limited = True
            problems.extend(batch)
            continue
        for filename, raw in data.items():
            used += len(raw)
            if used > MAX_INPUT or len(raw) > 1 << 20:
                limited = True
                problems.append(filename)
                continue
            if not filename.endswith(".py"):
                settings[filename] = raw
                continue
            try:
                for token in _names(raw):
                    imports[token].append(filename)
                sampled += 1
            except (SyntaxError, ValueError, OverflowError, RecursionError, LookupError):
                problems.append(filename)
        if used > MAX_INPUT:
            break
    profile = replay_profile.public(replay_profile.resolve(settings, mode, plugins))
    if len(configs) > 64 or any(c not in settings for c in configs):
        profile = {
            "effective": "unknown",
            "requested": mode,
            "reason": "incomplete_config",
            "removed": [],
        }
    packages, modules, plugin_distributions = installed()
    requirements = _declarations(settings)
    unresolved = []
    for name in sorted(imports.keys() - found):
        hints = sorted(candidate_paths.get(name, set()) - set(roots))
        if name in modules and not hints:
            continue
        unresolved.append(
            {
                "module": name,
                "first_use": min(imports[name]),
                "files": len(imports[name]),
                "roots": hints[:4],
                "also_installed": name in modules,
            }
        )
    missing = sorted(requirements.keys() - packages)
    plugin_missing = sorted(p for p in plugins if p.split(".")[0] not in (found | modules))
    disabled = sorted(plugin_distributions.intersection(requirements))
    config_state = profile["reason"] in {
        "unsupported_option",
        "unreadable_config",
        "incomplete_config",
        "ambiguous_config",
        "missing_operand",
    }
    return {
        "snapshot": view.name,
        "executed": False,
        "profile": profile,
        "configs": configs[:64],
        "scan": {
            "sampled": sampled,
            "available": len(units),
            "limited": limited,
            "unreadable": sorted(problems)[:12],
            "special_paths": len(view.special),
        },
        "import_roots": list(paths),
        "missing_roots": missing_roots,
        "unresolved": unresolved[:_LIMIT],
        "unresolved_count": len(unresolved),
        "declared_unavailable": [
            {"distribution": name, "groups": requirements[name]} for name in missing[:_LIMIT]
        ],
        "unavailable_count": len(missing),
        "plugin_autoload": False,
        "plugin_distributions": disabled[:_LIMIT],
        "unresolved_plugins": plugin_missing,
        "state": "REVIEW"
        if (
            unresolved
            or missing
            or missing_roots
            or plugin_missing
            or config_state
            or limited
            or problems
            or view.special
            or disabled
            or profile["removed"]
        )
        else "NO_STATIC_BLOCKER",
    }


def lines(info: Fact, zh: bool) -> list[str]:
    def t(en: str, cn: str) -> str:
        return cn if zh else en

    profile = info["profile"]
    scan_ = info["scan"]
    result = [
        t("Read-only replay preflight", "只读复验诊断")
        + " · "
        + info["state"]
        + f" · {scan_['sampled']}/{scan_['available']}",
        t("Pytest profile", "pytest 配置")
        + " · "
        + profile["effective"]
        + " · "
        + profile["reason"],
    ]
    for title, values in [
        (t("Configuration files", "配置文件"), info["configs"]),
        (t("Missing import roots", "找不到导入目录"), info["missing_roots"]),
        (t("Unavailable plugin modules", "找不到插件模块"), info["unresolved_plugins"]),
        (
            t("Declared packages not seen", "环境中未发现的声明包"),
            [x["distribution"] for x in info["declared_unavailable"]],
        ),
        (
            t("Declared plugins, autoload off", "已声明的插件，自动加载已关闭"),
            info["plugin_distributions"],
        ),
        (
            t(
                "Replay omits these options. Compare --replay-profile native",
                "回放会省略这些选项，可用 --replay-profile native 对照",
            ),
            profile["removed"],
        ),
    ]:
        if values:
            result.append(title + " · " + ", ".join(values))
    for x in info["unresolved"]:
        hint = " · " + " ".join("--import-root " + p for p in x["roots"]) if x["roots"] else ""
        result.append(x["module"] + " · " + x["first_use"] + hint)
    if scan_["limited"] or scan_["unreadable"] or scan_["special_paths"]:
        result.append(
            t("Incomplete file inventory. See --json.", "文件检查不完整，详情见 --json。")
        )
    result.append(
        t(
            "Static hints only. Optional dependencies and version constraints need review. No tests executed.",
            "这是静态线索，需核对可选依赖和版本要求。未运行任何测试。",
        )
    )
    return result
