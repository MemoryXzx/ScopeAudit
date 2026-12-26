"""Mine test assertion edits without importing the detector or executing repositories."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import subprocess
import warnings
from pathlib import Path


def run(repo, *args):
    return subprocess.check_output(["git", "--no-pager", *args], cwd=repo)


def parse(line):
    s = line.strip()
    if len(s) > 240 or not re.match(
        r"(assert\s|self\.assert|with (?:pytest\.raises|self\.assertRaises))", s
    ):
        return None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            node = ast.parse(s + ("\n    pass" if s.startswith("with ") else "")).body[0]
            if isinstance(node, ast.Assert):
                body = node.test
                if isinstance(body, ast.Compare) and len(body.ops) == 1:
                    return (
                        type(body.ops[0]).__name__,
                        ast.unparse(body.left),
                        ast.unparse(body.comparators[0]),
                    )
                return "truth", ast.unparse(body), ""
            if isinstance(node, ast.With):
                expr = node.items[0].context_expr
                return "exception", ast.unparse(expr.args[0]), ast.unparse(expr)
            expr = node.value
            return expr.func.attr, ast.unparse(expr.args[0]), ast.unparse(expr)
    except (SyntaxError, AttributeError, IndexError, ValueError, RecursionError):
        return None


def group(old, new):
    a, x, v = old
    b, y, w = new
    if old == new:
        return None
    if a == b == "exception":
        return (
            "exception"
            if (x != y or ("match=" in v) != ("match=" in w) or "Regex" in v + w)
            else "pattern"
        )
    if "exception" in (a, b):
        return None
    if v == w and a == b and a in ("In", "NotIn"):
        return "substring"
    if x == y:
        if a == b:
            if a in ("Eq", "assertEqual", "Is"):
                return "approx" if "approx(" in v + w else "value"
            return "boundary"
        return "operator"
    if (v == y and v) or (x == w and x) or x in y or y in x or v in (x, y) and v:
        return "rewrite"
    if (
        v == w
        and v
        and (
            x.startswith(("sorted(", "set(", "list("))
            or y.startswith(("sorted(", "set(", "list("))
        )
    ):
        return "rewrite"
    return None


def mine(folder, tip, limit):
    raw = run(
        folder,
        "log",
        tip,
        "--no-merges",
        "--format=@@@%H %P",
        "-n",
        str(limit),
        "--no-ext-diff",
        "--no-textconv",
        "--no-renames",
        "--unified=0",
        "-p",
        "--",
        "tests/*.py",
        "testing/*.py",
        "test_*.py",
        "*/tests/*.py",
        "*/test_*.py",
        "*_test.py",
    ).decode("utf8", "replace")
    commits = 0
    seen = set()
    out = []
    for item in raw.split("@@@")[1:]:
        header, _, rest = item.partition("\n")
        if not re.fullmatch(r"[a-f0-9]{40} [a-f0-9]{40}", header):
            continue
        head, base = header.split()
        commits += 1
        for section in rest.split("\ndiff --git ")[1:]:
            file = re.search(r"^\+\+\+ b/([^\n]+\.py)$", section, re.M)
            if not file:
                continue
            path = file[1]
            for m in re.finditer(
                r"^@@ -(\d+)(?:,1)? \+(\d+),0 @@[^\n]*\n-([^\n]+)", section, re.M
            ):
                a, b, x = m.groups()
                if not x[0].isspace() or not x.lstrip().startswith("assert ") or not parse(x):
                    continue
                id_ = hashlib.sha256(f"{head}/{path}/{a}/{b}/deleted".encode()).hexdigest()[:12]
                out.append(
                    {
                        "id": id_,
                        "base": base,
                        "head": head,
                        "path": path,
                        "old": int(a),
                        "new": int(b),
                        "before": x.strip(),
                        "after": "",
                        "stratum": "deleted",
                    }
                )
            for m in re.finditer(
                r"^@@ -(\d+)(?:,1)? \+(\d+)(?:,1)? @@[^\n]*\n-([^\n]+)\n\+([^\n]+)",
                section,
                re.M,
            ):
                a, b, x, y = m.groups()
                if not x[0].isspace() or len(x) - len(x.lstrip()) != len(y) - len(y.lstrip()):
                    continue
                before, after = parse(x), parse(y)
                if not before or not after:
                    continue
                bucket = group(before, after)
                if not bucket or (before, after) in seen:
                    continue
                seen.add((before, after))
                id_ = hashlib.sha256(f"{head}/{path}/{a}/{b}".encode()).hexdigest()[:12]
                out.append(
                    {
                        "id": id_,
                        "base": base,
                        "head": head,
                        "path": path,
                        "old": int(a),
                        "new": int(b),
                        "before": x.strip(),
                        "after": y.strip(),
                        "stratum": bucket,
                    }
                )
    return {"tip": tip, "commits": commits, "pairs": sorted(out, key=lambda x: x["id"])}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repos", type=Path)
    p.add_argument(
        "--manifest",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "docs/evidence/v5/projects.json",
    )
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--split", choices=["dev", "holdout"])
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for repo, info in json.loads(args.manifest.read_bytes()).items():
        if args.split and info["split"] != args.split:
            continue
        rows = mine(args.repos / repo, info["tip"], info["limit"])
        (args.out / (repo + ".json")).write_text(json.dumps(rows), encoding="utf-8")
        print(repo, rows["commits"], len(rows["pairs"]), flush=True)


if __name__ == "__main__":
    main()
