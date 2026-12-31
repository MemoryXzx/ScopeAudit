"""Evidence of changes to verification outside assertion expressions.

These are review signals, never a determination of intent. Store only normalized
digests of code, literal inputs, snapshot bytes and comments.
"""

from __future__ import annotations

import ast
import contextlib
import hashlib
import io
import json
import re
import tokenize
from collections import Counter
from pathlib import Path, PurePosixPath

from .facts import Fact, dotted
from .gitio import InputError, Tree, read_pair, read_tree, relative, test_path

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
    if p.suffix == ".py" and "snapshots" in p.parts[:-1] and p.name.startswith("snap_"):
        return True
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


def _verification(cmd: str) -> bool:
    verification = re.compile(
        r"(?:^|[;&])\s*(?:[\w.-]+=\S+\s+)*(?:(?:sudo|time|exec|command|uv run|poetry run|pipenv run|env)\s+)*"
        r"(?:[\w./-]+/)?(?:(?:python(?:3(?:\.\d+)?)?|py)\s+-m\s+)?"
        r"(?:pytest|py\.test|unittest|tox|nox|ruff|mypy|pyright|flake8|pylint|"
        r"scopeaudit|pre-commit|coverage|(?:make|npm|yarn|pnpm|go|cargo)\s+(?:run\s+)?(?:test|tests|lint|check))\b"
    )
    shell = _shell(cmd)
    last = 0
    for m in FORCE.finditer(shell):
        # A prior, successful command followed by best-effort cleanup is
        # not the command whose exit status was suppressed.
        start = max(last, shell.rfind(";", last, m.start()) + 1)
        if verification.search(shell, start, m.start()) or verification.match(
            shell[start : m.start()]
        ):
            return True
        last = m.end()
    return False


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
            # Cleanup and diagnostic probes can legitimately be best effort.
            # Keep ambiguous commands out of the default blocking gate.
            kind = "ci_success_override" if _verification(cmd) else "ci_command_fallback"
            rows.append(mark(kind, "", line, cmd.strip()))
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
                        item = mark("literal_shortcut", key, stmt.lineno, ast.dump(stmt))
                        if (
                            isinstance(parent, ast.Module)
                            and isinstance(stmt.test, ast.Compare)
                            and isinstance(stmt.test.left, ast.Name)
                        ):
                            arg = stmt.test.left.id
                            positional = [n.arg for n in (*fn.args.posonlyargs, *fn.args.args)]
                            item["literal"] = digest(_literal(stmt.test.comparators[0]))
                            item["arg"] = arg
                            item["position"] = (
                                positional.index(arg) if arg in positional else -1
                            )
                        found.append(item)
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
    return [
        {key: f[key] for key in ("kind", "name", "line", "key")}
        for f in items
        if f["kind"] != "definition"
    ]


def validate_saved(index: object) -> None:
    """Reject malformed persisted markers before computing differences."""
    from .gitio import MAX_FILES

    if not isinstance(index, dict) or len(index) > MAX_FILES:
        raise InputError("Invalid integrity snapshot")
    kinds = {
        "ci_success_override",
        "ci_command_fallback",
        "ci_allow_failure",
        "suppression_added",
        "access_check_removed",
        "equality_always_true",
        "literal_shortcut",
        "test_environment_branch",
        "snapshot_updated",
    }
    remaining = MAX_MARKS
    for path, items in index.items():
        if not isinstance(path, str) or not relative(path) or not isinstance(items, list):
            raise InputError("Invalid integrity snapshot")
        remaining -= len(items)
        if remaining < 0:
            raise InputError("Too many integrity markers")
        for item in items:
            if (
                not isinstance(item, dict)
                or set(item) != {"kind", "key", "name", "line"}
                or (
                    not isinstance(item["name"], str)
                    or not isinstance(item["kind"], str)
                    or item["kind"] not in kinds
                    or not isinstance(item["key"], str)
                    or not re.fullmatch("[0-9a-f]{64}", item["key"])
                    or item["line"] is not None
                    and (type(item["line"]) is not int or item["line"] < 1)
                )
            ):
                raise InputError("Invalid integrity marker")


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


def note(r: Fact, lang: str) -> str:
    if "call_path" not in r:
        return ""
    return " 测试也传入了这个常量。" if lang == "zh" else " A test passes this same literal."


def link_inputs(
    rows: list[Fact], tests: dict[str, bytes], products: set[str], extra: tuple[str, ...]
) -> None:
    """Annotate direct, unshadowed imports only. Never expose a literal."""
    from .links import Modules, imports, parse, qualify
    from .targeted import body_nodes

    wanted: dict[tuple[str, str], list[Fact]] = {}
    for row in rows:
        if "literal" in row:
            wanted.setdefault((row["path"], row["name"]), []).append(row)
    if not wanted:
        return
    modules = Modules(products)
    remaining = 25000
    budget = 8 * 1024 * 1024
    for path, data in sorted(tests.items()):
        if not path.endswith(".py") or not test_path(path, extra):
            continue
        if len(data) > min(budget, 1024 * 1024):
            continue
        budget -= len(data)
        tree = parse(data)
        if not tree or not (names := imports(tree, path)):
            continue
        for fn in ast.walk(tree):
            if not isinstance(
                fn, (ast.FunctionDef, ast.AsyncFunctionDef)
            ) or not fn.name.startswith("test"):
                continue
            for node in body_nodes(fn):
                if not isinstance(node, ast.Call) or any(
                    isinstance(x, ast.Starred) for x in node.args
                ):
                    continue
                name = qualify(dotted(node.func), names)
                if not name or not (loc := modules.resolve(name)):
                    continue
                for r in wanted.get(loc, []):
                    remaining -= 1
                    if remaining < 0:
                        return
                    if "call_path" in r:
                        continue
                    i = r["position"]
                    value = (
                        node.args[i]
                        if 0 <= i < len(node.args)
                        else next((x.value for x in node.keywords if x.arg == r["arg"]), None)
                    )
                    if (
                        value
                        and _literal(value) is not None
                        and digest(_literal(value)) == r["literal"]
                    ):
                        r.update(call_path=path, call_line=node.lineno)


def attach(d: Fact, rows: list[Fact]) -> None:
    from .notices import message
    from .static import ORDER, rule_text

    if not rows:
        return
    existing = {r["path"] for r in d["files"]}
    for r in rows:
        path, rule, name = r["path"], r["kind"], r["name"]
        if rule == "literal_shortcut" and r["change"] == "added" and "call_path" not in r:
            continue
        if path not in existing:
            existing.add(path)
            d["files"].append({"path": path, "change": r["change"]})
        severity, title, advice = rule_text(rule, d["lang"])
        base: Fact = {
            "path": path,
            "rule": rule,
            "severity": severity,
            "test": name,
            "line": r["line"],
            "category": "integrity",
            **{k: r[k] for k in ("call_path", "call_line") if k in r},
        }
        d["findings"].append(
            {**base, "previous_line": r["old_line"], "title": title, "advice": advice}
        )
        ident = digest(["integrity/1", path, rule, name, r["key"]])
        d["signals"].append(
            {
                **base,
                "id": ident,
                "message": message(rule, None, d["lang"]) + note(r, d["lang"]),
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
    products: dict[str, tuple[bytes, bytes]] | None = None,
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
        if products is not None and len(products) < 2 and path.endswith(".py") and not testing:
            products[path] = old or b"", new or b""
        markers = delta(
            path,
            facts(path, old, testing=testing) if old is not None else [],
            facts(path, new, testing=testing) if new is not None else [],
            "added" if old is None else "deleted" if new is None else "modified",
        )
        rows.extend(markers)
    if any("literal" in r for r in rows):
        # An unchanged test may supply the exact constant. Missing context
        # never makes this heuristic a blocking or an attribution signal.
        tests = {p: v for p, v in after.items() if p.endswith(".py") and test_path(p, extra)}
        peers = sorted(
            p
            for p in right.entries.keys() - tests.keys()
            if p.endswith(".py") and test_path(p, extra)
        )
        with contextlib.suppress(InputError, OSError):
            tests.update(read_tree(root, right, peers[:256]))
        link_inputs(rows, tests, set(right.entries), extra)
    return rows
