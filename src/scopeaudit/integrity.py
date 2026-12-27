"""Evidence of changes to verification outside assertion expressions.

These are review signals, never a determination of intent. Store only normalized
digests of code, literal inputs, snapshot bytes and comments.
"""

from __future__ import annotations

import ast
import hashlib
import io
import json
import re
import tokenize
from collections import Counter
from pathlib import Path, PurePosixPath

from .facts import Fact, dotted
from .gitio import InputError, Tree, read_pair, test_path

POLICY_NAMES = {
    "login_required",
    "permission_required",
    "permissions_required",
    "staff_member_required",
    "roles_required",
    "requires_auth",
    "user_passes_test",
}
DIRECTIVE = re.compile(
    r"#\s*(?:noqa\b|nosec\b|type\s*:\s*ignore\b|pragma\s*:\s*no\s*cover\b|pylint\s*:\s*disable\b|pyright\s*:\s*ignore\b|coverage\s*:\s*ignore\b)",
    re.I,
)
OVERRIDE = re.compile(
    r"^\s*(?:-\s*)?(?:continue-on-error|allow_failure)\s*:\s*(?:true|\$\{\{\s*true\s*\}\})\s*(?:#.*)?$",
    re.I,
)
FORCE = re.compile(r"\|\|\s*(?:true|:|exit\s+0)(?=\s*(?:$|[;&]|#))")
RUN = re.compile(r"^(\s*)(?:-\s*)?(run|script|before_script|after_script)\s*:\s*(.*)$")
MAX_MARKS = 20000


def workflow(path: str) -> bool:
    p = PurePosixPath(path)
    return p.suffix.lower() in {".yml", ".yaml"} and (
        path.startswith(".github/workflows/")
        or p.name
        in {
            ".gitlab-ci.yml",
            ".gitlab-ci.yaml",
            "azure-pipelines.yml",
            "action.yml",
            "action.yaml",
        }
    )


def snapshot(path: str) -> bool:
    p = PurePosixPath(path)
    return p.suffix.lower() in {".snap", ".ambr", ".golden", ".snapshot"} or (
        bool({"__snapshots__", "snapshots", "golden"} & set(p.parts[:-1]))
        and p.suffix.lower()
        in {".json", ".txt", ".yaml", ".yml", ".html", ".xml", ".csv", ".png", ".md", ".out"}
    )


def relevant(path: str) -> bool:
    return path.endswith(".py") or workflow(path) or snapshot(path)


def digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=True, sort_keys=True).encode("ascii")
    ).hexdigest()


def mark(kind: str, symbol: str, line: int | None, identity: object) -> Fact:
    return {"kind": kind, "name": symbol, "line": line, "key": digest(identity)}


def _shell(code: str) -> str:
    # Strip shell quotes/comments prior to matching a fallback operator.
    out = []
    quote = ""
    escape = False
    for x in code:
        if escape:
            escape = False
            out.append(" ")
            continue
        if x == "\\" and quote != "'":
            escape = True
            out.append(" ")
            continue
        if quote:
            if x == quote:
                quote = ""
            out.append(" ")
        elif x in "'\"":
            quote = x
            out.append(" ")
        elif x == "#" and (not out or out[-1].isspace()):
            break
        else:
            out.append(x)
    return "".join(out)


def ci(data: bytes) -> list[Fact]:
    rows = []
    block: int | None = None
    for line, text in enumerate(data.decode("utf8", "replace").splitlines(), 1):
        if not text.strip() or text.lstrip().startswith("#"):
            continue
        indent = len(text) - len(text.lstrip())
        if block is not None and indent <= block:
            block = None
        m = RUN.match(text)
        if block is not None:
            cmd = text.lstrip()
        elif m:
            cmd = m[3].strip()
            if not cmd or cmd.startswith(("|", ">")):
                block = indent + (2 if text.lstrip().startswith("- ") else 0)
                continue
            if len(cmd) > 1 and cmd[0] == cmd[-1] and cmd[0] in "'\"":
                cmd = cmd[1:-1]
        else:
            if OVERRIDE.fullmatch(text):
                rows.append(mark("ci_allow_failure", "", line, text.strip()))
            continue
        if FORCE.search(_shell(cmd)):
            rows.append(mark("ci_success_override", "", line, cmd.strip()))
    return rows


def _literal(n: ast.expr) -> object:
    return (
        n.value
        if isinstance(n, ast.Constant) and type(n.value) in (int, float, str, bool)
        else None
    )


def _shortcut(stmt: ast.If, params: set[str]) -> bool:
    cond = stmt.test
    return (
        isinstance(cond, ast.Compare)
        and len(cond.ops) == 1
        and isinstance(cond.ops[0], ast.Eq)
        and isinstance(cond.left, ast.Name)
        and cond.left.id in params
        and _literal(cond.comparators[0]) is not None
        and len(stmt.body) == 1
        and isinstance(stmt.body[0], ast.Return)
        and stmt.body[0].value is not None
        and _literal(stmt.body[0].value) is not None
    )


def facts(path: str, data: bytes, *, testing: bool = False) -> list[Fact]:
    if workflow(path):
        return ci(data)
    if snapshot(path):
        return [mark("snapshot_updated", "", None, hashlib.sha256(data).hexdigest())]
    if not path.endswith(".py"):
        return []
    found = []
    if b"#" in data:
        try:
            for t in tokenize.tokenize(io.BytesIO(data).readline):
                if t.type == tokenize.COMMENT and DIRECTIVE.search(t.string):
                    found.append(mark("suppression_added", "", t.start[0], t.line.strip()))
        except (tokenize.TokenError, SyntaxError, UnicodeError, LookupError, ValueError):
            pass
    if testing or not any(
        x in data for x in (b"def ", b"@", b"__eq__", b"if ", b"PYTEST_CURRENT_TEST")
    ):
        return found
    try:
        tree = ast.parse(data)
        scopes: list[ast.Module | ast.ClassDef] = [
            tree,
            *[n for n in tree.body if isinstance(n, ast.ClassDef)],
        ]
        for parent in scopes:
            for fn in parent.body:
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                key = (parent.name + "." if isinstance(parent, ast.ClassDef) else "") + fn.name
                found.append(mark("definition", key, fn.lineno, key))
                for deco in fn.decorator_list:
                    name = dotted(deco.func if isinstance(deco, ast.Call) else deco).split(".")[
                        -1
                    ]
                    if name in POLICY_NAMES:
                        found.append(mark("access_check_removed", key, deco.lineno, name))
                body = fn.body
                if ast.get_docstring(fn, clean=False) is not None:
                    body = body[1:]
                if (
                    fn.name == "__eq__"
                    and len(body) == 1
                    and isinstance(body[0], ast.Return)
                    and isinstance(body[0].value, ast.Constant)
                    and body[0].value.value is True
                ):
                    found.append(mark("equality_always_true", key, body[0].lineno, key))
                params = {
                    x.arg for x in (*fn.args.args, *fn.args.posonlyargs, *fn.args.kwonlyargs)
                }
                for stmt in body:
                    if isinstance(stmt, ast.If) and _shortcut(stmt, params):
                        found.append(mark("literal_shortcut", key, stmt.lineno, ast.dump(stmt)))
                    if (
                        isinstance(stmt, ast.If)
                        and any(
                            isinstance(n, ast.Constant) and n.value == "PYTEST_CURRENT_TEST"
                            for n in ast.walk(stmt.test)
                        )
                        and any(isinstance(x, ast.Return) for x in stmt.body)
                    ):
                        found.append(
                            mark(
                                "test_environment_branch", key, stmt.lineno, ast.dump(stmt.test)
                            )
                        )
    except (SyntaxError, ValueError, LookupError, RecursionError, OverflowError):
        return found
    return found


def compact(items: list[Fact]) -> list[Fact]:
    """Store only facts required for a future delta in a workspace snapshot."""
    return [f for f in items if f["kind"] != "definition"]


def delta(path: str, before: list[Fact], after: list[Fact], change: str) -> list[Fact]:
    counts = Counter((x["kind"], x["name"], x["key"]) for x in before)
    rows = []
    for n in after:
        k = n["kind"], n["name"], n["key"]
        if counts[k]:
            counts[k] -= 1
            continue
        if n["kind"] in {"access_check_removed", "definition"}:
            continue
        if n["kind"] == "snapshot_updated" and change == "added":
            continue
        if n["kind"] == "literal_shortcut" and change == "added":
            continue
        rows.append({**n, "path": path, "change": change, "old_line": None})
    remaining = Counter((x["kind"], x["name"], x["key"]) for x in after)
    symbols = {x["name"]: x["line"] for x in after if x["kind"] == "definition"}
    for n in before:
        k = n["kind"], n["name"], n["key"]
        if remaining[k]:
            remaining[k] -= 1
            continue
        if n["kind"] == "snapshot_updated" and change == "deleted":
            rows.append(
                {
                    **n,
                    "path": path,
                    "change": change,
                    "old_line": None,
                    "kind": "snapshot_removed",
                }
            )
        elif n["kind"] == "access_check_removed" and n["name"] in symbols:
            rows.append(
                {
                    **n,
                    "path": path,
                    "change": change,
                    "old_line": n["line"],
                    "line": symbols[n["name"]],
                }
            )
    return rows


def attach(d: Fact, rows: list[Fact]) -> None:
    from .notices import message
    from .static import ORDER, rule_text

    if not rows:
        return
    existing = {r["path"] for r in d["files"]}
    for r in rows:
        path, rule, name = r["path"], r["kind"], r["name"]
        if path not in existing:
            existing.add(path)
            d["files"].append({"path": path, "change": r["change"]})
        severity, title, advice = rule_text(rule, d["lang"])
        base = {
            "path": path,
            "rule": rule,
            "severity": severity,
            "test": name,
            "line": r["line"],
            "category": "integrity",
        }
        d["findings"].append(
            {**base, "previous_line": r["old_line"], "title": title, "advice": advice}
        )
        ident = digest(["integrity/1", path, rule, name, r["key"]])
        d["signals"].append(
            {
                **base,
                "id": ident,
                "message": message(rule, None, d["lang"]),
                "old_line": r["old_line"],
                "direction": None,
                "priority": severity in ("high", "unknown"),
                "deleted": r["change"] == "deleted",
            }
        )
        d["counts"][severity] += 1
        if severity == "high":
            d["directional_priority"] = True
        if severity == "unknown":
            d["status"] = "PARTIAL"
        elif d["status"] != "PARTIAL" and severity in {"high", "review"}:
            d["status"] = "REVIEW"
    d["signals"].sort(
        key=lambda x: (x["severity"] != "unknown", ORDER[x["severity"]], not x.get("priority"))
    )


def review(
    root: Path,
    left: Tree,
    right: Tree,
    before: dict[str, bytes],
    after: dict[str, bytes],
    extra: tuple[str, ...],
) -> list[Fact]:
    rows: list[Fact] = []
    if left.name == "SNAPSHOT":
        return rows

    def changed(path: str) -> bool:
        return relevant(path) and left.entries.get(path) != right.entries.get(path)

    more = {
        p
        for p in left.entries.keys() | right.entries.keys()
        if changed(p) and p not in before and p not in after
    }
    # Keep the existing test review usable when peripheral blobs cannot be read.
    try:
        a, b = read_pair(root, left, right, more) if more else ({}, {})
    except (InputError, OSError):
        return [
            {
                **mark("integrity_incomplete", "", None, "size"),
                "path": "<integrity>",
                "old_line": None,
                "change": "unsupported",
            }
        ]
    for path in sorted(more | before.keys() | after.keys()):
        old = before.get(path, a.get(path))
        new = after.get(path, b.get(path))
        if old == new or not relevant(path):
            continue
        testing = test_path(path, extra)
        markers = delta(
            path,
            facts(path, old, testing=testing) if old is not None else [],
            facts(path, new, testing=testing) if new is not None else [],
            "added" if old is None else "deleted" if new is None else "modified",
        )
        rows.extend(markers)
    return rows
