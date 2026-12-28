"""Bounded, project-local test inputs. No module imports and no source in reports."""

from __future__ import annotations

import ast
import hashlib
import sys
import warnings
from collections import deque
from pathlib import Path, PurePosixPath
from types import FrameType
from typing import Any

from .gitio import InputError, read_disk, relative
from .identities import safe_id

Fact = dict[str, Any]
MAX_FILES = 4096
MAX_BYTES = 64 << 20
MAX_EDGES = 40000
CONFIG = ("pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini", "pytest.toml", ".pytest.ini")
DATA = {
    ".csv",
    ".json",
    ".txt",
    ".yaml",
    ".yml",
    ".toml",
    ".xml",
    ".tsv",
    ".jsonl",
    ".ini",
    ".rst",
    ".md",
    ".snap",
}
EXCLUDE = {".scopeaudit", ".git", ".tox", ".venv", "venv", "site-packages", "__pycache__"}


def valid(path: str) -> bool:
    try:
        return bool(relative(path)) and not EXCLUDE.intersection(PurePosixPath(path).parts)
    except (InputError, ValueError, TypeError):
        return False


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def current(root: Path, path: str) -> str | None:
    """Never dereference a saved link or an outside-project path."""
    if valid(path):
        try:
            return digest(read_disk(root, path))
        except (InputError, OSError):
            pass
    return None


def closure(graph: Fact, case: str) -> set[str]:
    pending = list(graph.get("cases", {}).get(case, []))
    seen: set[str] = set()
    while pending:
        path = pending.pop()
        if path not in seen:
            seen.add(path)
            pending.extend(graph["imports"].get(path, []))
    return seen


def impact(graph: Fact, paths: set[str]) -> dict[str, list[str]]:
    """Reverse reachability from modified inputs, retaining one shortest explanation."""
    reverse: dict[str, list[str]] = {}
    for parent, children in graph["imports"].items():
        for dep in children:
            reverse.setdefault(dep, []).append(parent)
    queue = deque(sorted(paths))
    chains = {path: [path] for path in queue}
    while queue:
        child = queue.popleft()
        for parent in reverse.get(child, []):
            if parent not in chains:
                chains[parent] = [parent, *chains[child]]
                queue.append(parent)
    result = {}
    for case, seeds in graph["cases"].items():
        choices = [chains[s] for s in seeds if s in chains]
        if choices:
            result[case] = min(choices, key=lambda c: (len(c), c))
    return result


class Inputs:
    """Freeze candidate bytes before collection. Compare against disk once at finish."""

    def __init__(self, root: Path, extra: list[str], trace: bool) -> None:
        self.root = root
        self.trace = trace
        self.declared = sorted(set(extra))
        self.scanned_tests: set[str] = set()
        self.captured: dict[str, bytes] = {}
        self.folders: dict[str, set[str]] = {}
        self.errors: set[str] = set()
        self.start: dict[str, str | None] = {}
        self.edges: dict[str, set[str]] = {}
        self.cases: dict[str, set[str]] = {}
        self.defaults: set[str] = set()
        self.total = self.count = 0
        self.known: dict[str, str | None] = {}
        self.lookups: dict[tuple[str, str], set[str]] = {}
        self.running = ""
        self.roots = {""}
        if (root / "src").is_dir():
            self.roots.add("src")
        for p in sys.path:
            if isinstance(p, str):
                try:
                    sub = Path(p).absolute().relative_to(root).as_posix()
                    if valid(sub):
                        self.roots.add(sub)
                except (ValueError, OSError):
                    continue
        for name in (*CONFIG, "conftest.py", *extra):
            if name in extra or (root / name).is_file():
                self.defaults.add(name)
                self.scan(name)

    def local(self, filename: str) -> str | None:
        if filename not in self.known:
            try:
                path = Path(filename).relative_to(self.root).as_posix()
            except ValueError:
                path = ""
            if len(self.known) < 32768:
                self.known[filename] = path if path and valid(path) else None
            else:
                self.errors.add("trace_limit")
        return self.known.get(filename)

    def imports(self, path: str, node: ast.Import | ast.ImportFrom) -> set[str]:
        parent = PurePosixPath(path).parent
        roots = {parent.as_posix() if parent.parts else "", *self.roots}
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        else:
            if node.level:
                for _ in range(node.level - 1):
                    parent = parent.parent
                roots = {parent.as_posix() if parent.parts else ""}
            prefix = node.module or ""
            names = [
                prefix,
                *[f"{prefix}.{a.name}".strip(".") for a in node.names if a.name != "*"],
            ]
        found: set[str] = set()
        for name in names:
            if not name:
                continue
            for folder in roots:
                if isinstance(node, ast.ImportFrom) and node.module and name != node.module:
                    module_path = (folder + "/" if folder else "") + node.module.replace(
                        ".", "/"
                    )
                    if (
                        module_path + ".py" in found
                        and module_path + "/__init__.py" not in found
                    ):
                        continue
                key = (folder, name)
                if key not in self.lookups:
                    if len(self.lookups) >= MAX_EDGES:
                        self.errors.add("import_limit")
                        return found
                    # Paths come from Python identifiers and validated local
                    # roots. Probe each package once, including namespace packages.
                    found_paths = set()
                    prefix_path = folder + "/" if folder else ""
                    parts = name.split(".")
                    for i, part in enumerate(parts):
                        dotted_path = prefix_path + part
                        if i + 1 == len(parts):
                            file = dotted_path + ".py"
                            if (self.root / file).is_file() and valid(file):
                                found_paths.add(file)
                        package = dotted_path + "/__init__.py"
                        if not (self.root / dotted_path).is_dir():
                            break
                        if (self.root / package).is_file() and valid(package):
                            found_paths.add(package)
                        prefix_path = dotted_path + "/"
                    self.lookups[key] = found_paths
                found.update(self.lookups[key])
        return found

    def references(self, name: str, data: bytes) -> set[str]:
        # A file with no candidate imports or file reads needs no extra parse.
        if not any(word in data for word in (b"import", b"Path", b"open", b"with_name")):
            return set()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(data, filename=name)
        found: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                found.update(self.imports(name, node))
            if not isinstance(node, ast.Call) or not node.args:
                continue
            call = node.func
            symbol = call.id if isinstance(call, ast.Name) else getattr(call, "attr", "")
            arg = node.args[0]
            if (
                symbol in {"import_module", "__import__"}
                and isinstance(arg, ast.Constant)
                and isinstance(arg.value, str)
                and all(s.isidentifier() for s in arg.value.split("."))
            ):
                found.update(self.imports(name, ast.Import(names=[ast.alias(name=arg.value)])))
            if (
                symbol in {"Path", "open", "with_name"}
                and isinstance(arg, ast.Constant)
                and isinstance(arg.value, str)
            ):
                key = arg.value
                if symbol == "with_name":
                    key = (PurePosixPath(name).parent / key).as_posix()
                if (
                    valid(key)
                    and PurePosixPath(key).suffix.lower() in DATA
                    and (self.root / key).is_file()
                ):
                    found.add(key)
        if b"__file__" not in data:
            return found - {name}
        for node in ast.walk(tree):
            if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.Div):
                continue
            tail = []
            base: ast.expr = node
            while (
                isinstance(base, ast.BinOp)
                and isinstance(base.op, ast.Div)
                and isinstance(base.right, ast.Constant)
                and isinstance(base.right.value, str)
            ):
                tail.append(base.right.value)
                base = base.left
            if not tail or not isinstance(base, ast.Attribute) or base.attr != "parent":
                continue
            origin = base.value
            if (
                isinstance(origin, ast.Call)
                and isinstance(origin.func, ast.Name)
                and origin.func.id == "Path"
                and origin.args
                and isinstance(origin.args[0], ast.Name)
                and origin.args[0].id == "__file__"
            ):
                q = PurePosixPath(name).parent.joinpath(*reversed(tail))
                if (
                    valid(q.as_posix())
                    and q.suffix.lower() in DATA
                    and (self.root / q).is_file()
                ):
                    found.add(q.as_posix())
        return found - {name}

    def scan(self, name: str) -> None:
        queue = [name]
        while queue:
            path = queue.pop()
            if path in self.start:
                continue
            if (
                not valid(path)
                or len(self.start) >= MAX_FILES
                or self.total >= MAX_BYTES
                or self.count >= MAX_EDGES
            ):
                self.errors.add("input_limit")
                continue
            self.start[path] = None
            try:
                data = read_disk(self.root, path)
                self.total += len(data)
                if self.total > MAX_BYTES:
                    self.errors.add("input_limit")
                    continue
                self.start[path] = digest(data)
                if path in self.scanned_tests:
                    self.captured[path] = data
                if path.endswith(".py"):
                    linked = self.references(path, data)
                    self.count += len(linked)
                    self.edges[path] = linked
                    queue.extend(linked)
            except (
                ValueError,
                InputError,
                OSError,
                SyntaxError,
                LookupError,
                OverflowError,
                RecursionError,
            ):
                self.errors.add("unavailable_input")

    def collect(self, file: Path) -> None:
        key = self.local(str(file))
        if key is None:
            self.errors.add("outside_project")
            return
        if key in self.scanned_tests:
            return
        self.scanned_tests.add(key)
        self.scan(key)
        deps = self.edges.setdefault(key, set())
        deps.update(self.defaults - {key})
        parent = PurePosixPath(key).parent.as_posix()
        if parent not in self.folders:
            helpers = set()
            for folder in PurePosixPath(key).parents:
                for other in ("conftest.py", "__init__.py"):
                    p = (folder / other).as_posix()
                    if (self.root / p).is_file():
                        helpers.add(p)
                        self.scan(p)
            self.folders[parent] = helpers
        deps.update(self.folders[parent] - {key})

    def case(self, nodeid: str, path: Path) -> None:
        key = self.local(str(path))
        if key is None:
            self.errors.add("outside_project")
            return
        if key not in self.scanned_tests:
            self.collect(path)
        self.cases.setdefault(safe_id(nodeid), set()).add(key)

    def observe(self, frame: FrameType, event: str, arg: Any) -> None:
        if event != "call":
            return
        file = frame.f_code.co_filename
        if not file.endswith(".py"):
            return
        key = self.local(file)
        if key is not None and self.running in self.cases:
            if key not in self.start:
                self.errors.add("first_seen_at_execution")
                self.scan(key)
            self.cases[self.running].add(key)

    def finish(self) -> Fact:
        return {
            "files": self.start,
            "imports": {k: sorted(v) for k, v in self.edges.items() if v},
            "cases": {k: sorted(v) for k, v in self.cases.items()},
            "changed": sorted(
                p for p, old in self.start.items() if current(self.root, p) != old
            ),
            "issues": sorted(self.errors),
            "trace": self.trace,
            "declared": self.declared,
        }


def summarize(graph: Fact, states: dict[str, str]) -> Fact:
    affected = impact(graph, set(graph["changed"]))
    missing = sorted(set(states) - graph["cases"].keys())
    if missing:
        graph["issues"] = sorted(set(graph["issues"]) | {"missing_case_inputs"})
    graph["status"] = (
        "DRIFT"
        if graph["changed"]
        else "INCOMPLETE"
        if graph["issues"]
        else "CURRENT"
        if graph["cases"]
        else "UNKNOWN"
    )
    graph["affected"] = affected
    return graph
