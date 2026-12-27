"""Static import resolution shared by helper review and mutation planning.

Only explicit, unambiguous local files qualify. Never consult sys.path, import
a repository, follow dynamic dispatch, or execute expressions.
"""

from __future__ import annotations

import ast
from collections import defaultdict
from collections.abc import Iterable
from pathlib import PurePosixPath

from .facts import dotted
from .localinfo import bindings_in


def module_names(path: str) -> tuple[str, ...]:
    parts = PurePosixPath(path).with_suffix("").parts
    if parts[-1] == "__init__":
        parts = parts[:-1]
    if not parts or not all(s.isidentifier() for s in parts):
        return ()
    paths = [".".join(parts)]
    if len(parts) > 1 and parts[0] == "src":
        paths.append(".".join(parts[1:]))
    return tuple(paths)


class Modules:
    def __init__(self, paths: Iterable[str]) -> None:
        many: dict[str, set[str]] = defaultdict(set)
        for path in paths:
            if path.endswith(".py"):
                for key in module_names(path):
                    many[key].add(path)
        self.names = {k: next(iter(v)) for k, v in many.items() if len(v) == 1}

    def resolve(self, name: str) -> tuple[str, str] | None:
        end = name
        while "." in end:
            end = end.rpartition(".")[0]
            if end in self.names:
                return self.names[end], name[len(end) + 1 :]
        return None


def imports(tree: ast.Module, path: str, *, strict: bool = True) -> dict[str, str]:
    base = list(PurePosixPath(path).parent.parts)
    result = {}
    for stmt in tree.body:
        if isinstance(stmt, ast.Import):
            for item in stmt.names:
                root = item.name.split(".")[0]
                result[item.asname or root] = item.name if item.asname else root
        if isinstance(stmt, ast.ImportFrom):
            prefix = []
            if stmt.level:
                if len(base) < stmt.level:
                    continue
                prefix = base[: len(base) + 1 - stmt.level]
            if stmt.module:
                prefix.append(stmt.module)
            for item in stmt.names:
                if item.name == "*":
                    if strict:
                        return {}
                    continue
                result[item.asname or item.name] = ".".join([*prefix, item.name])
    if strict and result:
        writes = bindings_in(tree)
        if writes["*"]:
            return {}
        invalid = {
            dotted(n)
            for n in ast.walk(tree)
            if isinstance(n, ast.Attribute) and not isinstance(n.ctx, ast.Load)
        }
        return {
            k: v
            for k, v in result.items()
            if writes[k] == 1 and not any(n.startswith(k + ".") for n in invalid)
        }
    return result


def qualify(name: str, bindings: dict[str, str]) -> str | None:
    key, dot, suffix = name.partition(".")
    return bindings[key] + dot + suffix if key in bindings else None


def parse(content: bytes) -> ast.Module | None:
    try:
        return ast.parse(content)
    except (SyntaxError, ValueError, LookupError, RecursionError, OverflowError):
        return None
