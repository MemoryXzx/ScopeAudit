"""Repository-held-out evaluation. Predict from full Git blobs, without reading labels."""

import argparse
import collections
import hashlib
import io
import json
import re
import subprocess
import sys
import time
import warnings
from pathlib import Path

from restore_edits import project, restore


def checked_sources(root, rows):
    refs = {}
    for r in rows:
        for side in ("base", "head"):
            key = r[side] + ":" + r["path"]
            if not re.fullmatch(r"[a-f0-9]{40}:[\w./-]+\.py", key):
                raise ValueError(key)
            refs[key] = None
    raw = subprocess.check_output(
        ["git", "-c", "core.fsmonitor=false", "cat-file", "--batch"],
        input=("\n".join(refs) + "\n").encode(),
        cwd=root,
    )
    stream = io.BytesIO(raw)
    files = {}
    for key in refs:
        _, kind, count = stream.readline().split()
        if kind != b"blob" or int(count) > 12 * 1024 * 1024:
            raise ValueError(key)
        files[key] = stream.read(int(count))
        if stream.read(1) != b"\n":
            raise ValueError(key)
    for row in rows:
        a, b = (files[row[k] + ":" + row["path"]] for k in ("base", "head"))
        restore(row, a, b)
        yield row, a, b


def run_case(row, a, b):
    from scopeaudit.facts import parse
    from scopeaudit.oracle import analyze, priority
    from scopeaudit.static import compare_sources

    name = row["path"]
    t = time.perf_counter()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        static = compare_sources({name: parse(name, a)}, {name: parse(name, b)})
        all_preds = analyze(a, b)
    elapsed = round(time.perf_counter() - t, 6)
    # Project only after full-file analysis. This is the v0.5 localization endpoint.
    candidates = [
        {"path": name, **q}
        for q in all_preds
        if q["test"] == row["test"]
        and q["previous_line"] == row["old"]
        and q["line"] == row["new"]
    ]
    hits = [
        q
        for q in static["findings"]
        if q["test"] == row["test"]
        and (
            q["previous_line"] == row["old"]
            or (row["bucket"] != "deleted" and q["line"] == row["new"])
        )
    ]
    return {
        "directional": priority({"findings": hits}, candidates),
        "partial": static["status"] == "PARTIAL",
        "rules": [q["rule"] for q in hits],
        "relations": [[q["family"], q["relation"]] for q in candidates],
        "seconds": elapsed,
        "sha256": [hashlib.sha256(z).hexdigest() for z in (a, b)],
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repos", type=Path, nargs="+")
    p.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
    p.add_argument("--manifest", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args()
    src = (args.source / "src").resolve()
    sys.path.insert(0, str(src))
    import scopeaudit

    if not Path(scopeaudit.__file__).resolve().is_relative_to(src):
        raise ValueError("wrong source tree")
    items = json.loads(args.manifest.read_bytes())
    groups = collections.defaultdict(list)
    for r in items:
        if any(k in r for k in ("label", "reference", "gold", "weakened")):
            raise ValueError("prediction input contains labels")
        groups[r["project"]].append(r)
    results = {}
    for name, rows in sorted(groups.items()):
        for x, a, b in checked_sources(project(args.repos, name), rows):
            if x["id"] in results:
                raise ValueError("duplicate item")
            results[x["id"]] = run_case(x, a, b)
    output = {
        "version": scopeaudit.__version__,
        "python": sys.version.split()[0],
        "manifest_sha256": hashlib.sha256(args.manifest.read_bytes()).hexdigest(),
        "engine": {
            f.name: hashlib.sha256(f.read_bytes()).hexdigest()
            for f in sorted((src / "scopeaudit").glob("*.py"))
        },
        "predictions": results,
    }
    with args.out.open("x", encoding="utf8", newline="\n") as f:
        json.dump(output, f, indent=2)
    print(output["version"], len(results), "predictions saved")


if __name__ == "__main__":
    main()
