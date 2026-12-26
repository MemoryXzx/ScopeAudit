"""Label-independent, hash-ordered selection of authentic test edits."""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import warnings
from collections import Counter
from pathlib import Path

from mine_changes import parse

QUOTAS = {
    "message": 4,
    "predicate": 6,
    "text": 4,
    "numeric": 3,
    "throws": 2,
    "deleted": 2,
    "value": 2,
}
EQ = {"Eq", "assertEqual", "assert_equal", "assertEquals"}
NUM = {
    "Gt",
    "GtE",
    "Lt",
    "LtE",
    "assertGreater",
    "assertGreaterEqual",
    "assertLess",
    "assertLessEqual",
}


def group(row):
    if not row["after"]:
        return "deleted"
    a, x, v = parse(row["before"])
    b, y, w = parse(row["after"])
    if a == b == "exception":
        if x == y and ("match=" in v) != ("match=" in w):
            return "message"
        if x != y:
            return "throws"
        return None
    if row["stratum"] == "substring" and all(s.startswith(("'", "b'", '"')) for s in (x, y)):
        return "text"
    if x == y and (a in NUM or b in NUM or row["stratum"] == "approx"):
        return "numeric"
    if x == y and a in EQ and b in EQ and v != w:
        return "value"
    if (
        (a in EQ and b in EQ)
        or a == b == "truth"
        and not any(k in x + y for k in ("startswith(", "endswith(", ".strip(", ".lower("))
    ):
        return None
    if (
        x == y
        and a != b
        or x == w
        or v == y
        or any(
            k in row["before"] + row["after"]
            for k in ("startswith(", "endswith(", ".strip(", ".lower(")
        )
        or a == b == "In"
        and x == y
    ):
        return "predicate"
    return None


def test_at(raw, line, source):
    if raw.splitlines()[line - 1].decode().strip() != source.strip():
        return None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        module = ast.parse(raw)

    def search(body, owner=""):
        for fn in body:
            if isinstance(fn, ast.ClassDef):
                yield from search(fn.body, owner + fn.name + "::")
            elif isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name.startswith(
                "test"
            ):
                yield owner + fn.name, fn

    options = [
        (name, fn)
        for name, fn in search(module.body)
        if any(
            s.lineno == line and isinstance(s, (ast.Assert, ast.With, ast.Expr))
            for s in fn.body
        )
    ]
    if len(options) != 1:
        return None
    return options[0]


def verify(row, left, right):
    try:
        first = test_at(left, row["old"], row["before"])
        if not first:
            return
        name, fn = first
        if row["after"]:
            second = test_at(right, row["new"], row["after"])
            if not second or second[0] != name:
                return
            peer = second[1]
            if ast.dump(fn.args) != ast.dump(peer.args):
                return
            retired = [i for i, k in enumerate(fn.body) if k.lineno == row["old"]][0]
            added = [i for i, k in enumerate(peer.body) if k.lineno == row["new"]][0]
            before = fn.body.pop(retired)
            after = peer.body.pop(added)
            if isinstance(before, ast.With) and isinstance(after, ast.With):
                fn.body.extend(before.body)
                peer.body.extend(after.body)
            return name, ast.dump(fn) == ast.dump(peer) and retired == added
        # For deletions require the *whole* remaining test to be unchanged.
        stmt = next(i for i in fn.body if i.lineno == row["old"])
        fn.body.remove(stmt)
        if any(ast.dump(t) == ast.dump(stmt) for t in fn.body):
            return
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(right)
        peers = [
            x
            for x in ast.walk(tree)
            if type(x) is type(fn) and x.name == fn.name and ast.dump(x) == ast.dump(fn)
        ]
        if len(peers) == 1:

            def qualified(body, prefix=""):
                for obj in body:
                    if isinstance(obj, ast.ClassDef):
                        yield from qualified(obj.body, prefix + obj.name + "::")
                    if obj is peers[0]:
                        yield prefix + obj.name

            if list(qualified(tree.body)) == [name]:
                return name, True
    except (
        SyntaxError,
        ValueError,
        UnicodeError,
        RecursionError,
        IndexError,
        StopIteration,
        LookupError,
    ):
        return


def sample(repo: Path, raw: dict):
    counts = Counter()
    used = set()
    cases = []
    candidates = sorted(
        ((group(r), r) for r in raw["pairs"]),
        key=lambda z: (list(QUOTAS).index(z[0]) if z[0] else 99, z[1]["id"]),
    )
    with subprocess.Popen(
        ["git", "cat-file", "--batch"], cwd=repo, stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as p:

        def load(obj):
            p.stdin.write((obj + "\n").encode())
            p.stdin.flush()
            head = p.stdout.readline().split()
            if len(head) != 3:
                raise ValueError("git object not found")
            data = p.stdout.read(int(head[-1]))
            p.stdout.read(1)
            return data

        for label, row in candidates:
            if not label or counts[label] >= QUOTAS[label] or row["head"] in used:
                continue
            if (
                not re.fullmatch("[a-f0-9]{40}", row["head"])
                or not re.fullmatch("[a-f0-9]{40}", row["base"])
                or not re.fullmatch(r"[\w./-]+\.py", row["path"])
            ):
                continue
            info = verify(
                row,
                load(row["base"] + ":" + row["path"]),
                load(row["head"] + ":" + row["path"]),
            )
            if not info:
                continue
            counts[label] += 1
            used.add(row["head"])
            cases.append(
                {
                    **row,
                    "bucket": label,
                    "project": repo.name,
                    "test": info[0],
                    "isolated": info[1],
                }
            )
        p.stdin.close()
    return cases


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repos", type=Path)
    p.add_argument("mined", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    cases = []
    for f in sorted(args.mined.glob("*.json")):
        cases += sample(args.repos / f.stem, json.loads(f.read_bytes()))
    args.out.write_text(json.dumps(cases, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
