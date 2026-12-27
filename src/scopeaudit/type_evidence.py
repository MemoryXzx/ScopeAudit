"""Small, import-aware type facts. Never load a project or a stub file."""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

from .links import imports, qualify
from .localinfo import bindings_in

if TYPE_CHECKING:
    from .localinfo import Environment

TYPES = {
    "pathlib.Path",
    "pathlib.PosixPath",
    "pathlib.WindowsPath",
    "configparser.ConfigParser",
    "configparser.RawConfigParser",
    "re.Pattern",
    "ssl.SSLContext",
    "pexpect.spawn",
    "pexpect.pty_spawn.spawn",
    "ptyprocess.PtyProcess",
}
PATH = {"pathlib.Path", "pathlib.PosixPath", "pathlib.WindowsPath"}


def name(n: ast.expr) -> str:
    if isinstance(n, ast.Name):
        return n.id
    if isinstance(n, ast.Attribute):
        base = name(n.value)
        if base:
            return base + "." + n.attr
    return ""


class Hints:
    def __init__(self, tree: ast.Module):
        self.names = imports(tree, "test.py")
        self.returns = {}
        self.classes = set()
        counts = bindings_in(tree)
        if counts["*"]:
            return
        for item in tree.body:
            if isinstance(item, ast.ClassDef) and counts[item.name] == 1:
                self.classes.add(item.name)
        for item in tree.body:
            if (
                isinstance(item, ast.FunctionDef)
                and counts[item.name] == 1
                and not item.decorator_list
            ):
                self.returns[item.name] = self.annotation(item.returns)
            if isinstance(item, ast.ClassDef) and item.name in self.classes:
                for fn in item.body:
                    if (
                        isinstance(fn, ast.FunctionDef)
                        and not fn.decorator_list
                        and counts[fn.name] == 1
                    ):
                        self.returns[item.name + "." + fn.name] = self.annotation(fn.returns)

    def annotation(self, ann: ast.expr | None) -> str:
        if (
            isinstance(ann, ast.Constant)
            and isinstance(ann.value, str)
            and ann.value.isidentifier()
        ):
            ann = ast.Name(id=ann.value, ctx=ast.Load())
        if not ann:
            return ""
        ident = name(ann)
        if ident == "bool" or ident in self.classes:
            return ident
        return qualify(ident, self.names) or ""

    def kind(self, expr: ast.expr, line: int, env: Environment) -> str:
        if (
            isinstance(expr, ast.BinOp)
            and isinstance(expr.op, ast.Div)
            and env.kind(expr.left, line) in PATH
        ):
            return "pathlib.Path"
        if (
            isinstance(expr, ast.Attribute)
            and expr.attr == "check_hostname"
            and env.kind(expr.value, line) == "ssl.SSLContext"
        ):
            return "bool"
        if not isinstance(expr, ast.Call):
            return ""
        func = name(expr.func)
        if not func and not isinstance(expr.func, ast.Attribute):
            return ""
        value = qualify(func, self.names) or ""
        if value in TYPES:
            return value
        if value in {
            "os.path.exists",
            "os.path.isdir",
            "os.path.isfile",
            "os.path.islink",
            "os.path.isabs",
            "os.path.lexists",
            "os.path.ismount",
            "os.path.samefile",
        }:
            return "bool"
        if value in {"re.compile"}:
            return "re.Pattern"
        if value in {"re.match", "re.fullmatch", "re.search"}:
            return "match_or_none"
        if func in self.classes and func not in env.shadowed:
            return func
        if func in self.returns and func.split(".")[0] not in env.shadowed:
            return self.returns[func]
        if isinstance(expr.func, ast.Attribute):
            kind = env.kind(expr.func.value, line)
            method = expr.func.attr
            if kind in PATH and method in {
                "exists",
                "is_file",
                "is_dir",
                "is_symlink",
                "is_mount",
                "is_socket",
                "is_fifo",
                "is_block_device",
                "is_char_device",
            }:
                return "bool"
            if kind in {
                "configparser.ConfigParser",
                "configparser.RawConfigParser",
            } and method in {"has_option", "has_section"}:
                return "bool"
            if (
                kind in {"pexpect.spawn", "pexpect.pty_spawn.spawn", "ptyprocess.PtyProcess"}
                and method == "isalive"
            ):
                return "bool"
            if kind == "re.Pattern" and method in {"search", "match", "fullmatch"}:
                return "match_or_none"
            if kind in self.classes:
                return self.returns.get(kind + "." + method, "")
        return ""


def mapping(a: ast.stmt, b: ast.stmt) -> dict[str, str] | None:
    """Equality with a literal dict implies a matching single-key lookup."""
    if not isinstance(a, ast.Assert) or not isinstance(b, ast.Assert):
        return None
    x, y = a.test, b.test
    if not (
        isinstance(x, ast.Compare)
        and isinstance(y, ast.Compare)
        and len(x.ops) == len(y.ops) == 1
        and isinstance(x.ops[0], ast.Eq)
    ):
        return None
    ref = x.left
    expected = x.comparators[0]
    if not isinstance(expected, ast.Dict) or not expected.keys or len(expected.keys) > 64:
        return None
    if not all(isinstance(k, ast.Constant) and isinstance(k.value, str) for k in expected.keys):
        return None
    pairs = {
        ast.dump(k): ast.dump(v)
        for k, v in zip(expected.keys, expected.values, strict=True)
        if k
    }
    if len(pairs) != len(expected.keys):
        return None
    if (
        isinstance(y.ops[0], ast.Eq)
        and isinstance(y.left, ast.Subscript)
        and (ast.dump(y.left.value) == ast.dump(ref))
    ) and (pairs.get(ast.dump(y.left.slice)) == ast.dump(y.comparators[0])):
        return {
            "relation": "wider",
            "family": "mapping_subset",
            "assumption": "builtin_dict_extra_keys",
        }
    if (
        isinstance(y.ops[0], ast.In)
        and ast.dump(y.comparators[0]) == ast.dump(ref)
        and ast.dump(y.left) in pairs
    ):
        return {
            "relation": "wider",
            "family": "mapping_subset",
            "assumption": "builtin_dict_key_only",
        }
    return None
