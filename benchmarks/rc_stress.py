"""Synthetic positive and negative controls embedded in historical file contexts.

Each control is repeated. The independent unit is the template, not a file times
a template. Neither original projects nor tests are executed by this script.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import sys
import warnings
from pathlib import Path

from file_study import checked_sources

ROOT = Path(__file__).resolve().parents[1]

# Name, signature, before, after, target index inside the test body.
CASES = [
    (
        "threshold",
        "x",
        "limit = 3\ncap = limit\nassert x < cap",
        "limit = 5\ncap = limit\nassert x < cap",
        2,
    ),
    (
        "order",
        "x: list[int], y: list[int]",
        "assert x == y",
        "assert sorted(x) == sorted(y)",
        0,
    ),
    (
        "counts",
        "x: list[int], y: list[int]",
        "assert sorted(x) == sorted(y)",
        "assert set(x) == set(y)",
        0,
    ),
    ("member", "x", "assert x == [1, 2]", "assert 1 in x", 0),
    ("helper", "x", "assert x == 3", "assert x >= 3", 0),
    ("boolean_helper", "x", "return x == 3", "return x >= 3", 0),
]


def panel():
    for key, args, a, b, i in CASES:
        yield key + "_loss", args, a, b, i, "W"
        yield key + "_gain", args, b, a, i, "S"
    yield "typed", "x: bool", "assert x is True", "assert x", 0, "E"
    yield "same_values", "x", "assert x == [1, 2]", "assert x == [2, 1]", 0, "C"
    yield "typed_container", "x:list[str]", "assert 'price' in x", "assert 'pri' in x", 0, "C"


def make(data):
    lines = data.decode("utf-8-sig").splitlines()
    outputs = [list(lines), list(lines)]
    targets = []
    for key, args, a, b, i, label in panel():
        fn = "test_scopeaudit_rc_" + key
        helper = "_scopeaudit_guard_" + key
        loc = []
        for text, body in zip(outputs, (a, b), strict=True):
            text.append("")
            if "helper" in key:
                text.extend([f"def {helper}(x):", "    " + body])
                loc.append(len(text))
                prefix = "assert " if "boolean" in key else ""
                text.extend([f"def {fn}(x):", f"    {prefix}{helper}(x)"])
            else:
                text.extend([f"def {fn}({args}):"])
                loc.append(len(text) + 1 + i)
                text.extend("    " + stmt for stmt in body.splitlines())
        targets.append((fn, key, label, loc))
    return [("\n".join(s) + "\n").encode() for s in outputs], targets


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repos", type=Path)
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    opts = p.parse_args()
    source = (opts.source / "src").resolve()
    sys.path.insert(0, str(source))
    import scopeaudit
    from scopeaudit.facts import parse
    from scopeaudit.oracle import analyze, priority
    from scopeaudit.static import compare_sources

    if not Path(scopeaudit.__file__).is_relative_to(source):
        raise RuntimeError("wrong source")
    rows = json.loads((ROOT / "docs/evidence/rc1/unseen.json").read_bytes())
    seen = set()
    records = []
    for row in sorted(rows, key=lambda r: r["id"]):
        project = row["project"]
        if project in seen:
            continue
        _, a, _ = next(checked_sources(opts.repos / project, [row]))
        try:
            (before, after), targets = make(a)
        except UnicodeError:
            continue
        path = row["path"]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            ast.parse(before)
            ast.parse(after)
            diff = compare_sources({path: parse(path, before)}, {path: parse(path, after)})
            model = analyze(before, after)
        seen.add(project)
        results = {}
        for fn, key, label, (old, new) in targets:
            preds = [
                dict(q, path=path)
                for q in model
                if q["test"] == fn and q["previous_line"] == old and q["line"] == new
            ]
            hits = [
                f
                for f in diff["findings"]
                if f["test"] == fn and (f["line"] == new or f["previous_line"] == old)
            ]
            results[key] = {"directional": priority({"findings": hits}, preds), "label": label}
        records.append(
            {
                "project": project,
                "context": row["id"],
                "sha256": [hashlib.sha256(b).hexdigest() for b in (before, after)],
                "results": results,
            }
        )
    with opts.out.open("x", encoding="utf8", newline="\n") as f:
        json.dump({"version": scopeaudit.__version__, "records": records}, f, indent=2)
    print(len(records), "contexts,", len(list(panel())), "synthetic templates")


if __name__ == "__main__":
    main()
