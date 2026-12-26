"""Compare selectors under the same interpreters, fixtures, scopes and injected faults.
Run only reviewed snapshots. Child processes execute repository code without a sandbox.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as meta
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

HERE = Path(__file__).resolve().parent
METHODS = ("full", "testmon", "coverage", "adaptive")


def execute(source, files, plan, line, method, subset, db):
    from scopeaudit.gitio import relative

    with TemporaryDirectory(prefix="sa-") as tmp:
        p = Path(tmp).resolve()
        root = p / "project"
        home = p / "home"
        root.mkdir()
        home.mkdir()
        for path, raw in files.items():
            dest = root / relative(path)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as file:
                file.write(raw)
        if db:
            with (root / ".testmondata").open("xb") as file:
                file.write(db)
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in {
                "PATH",
                "SYSTEMROOT",
                "WINDIR",
                "SYSTEMDRIVE",
                "COMSPEC",
                "PATHEXT",
                "LANG",
                "LC_ALL",
                "TZ",
            }
        }
        env.update(
            dict.fromkeys(
                (
                    "HOME",
                    "USERPROFILE",
                    "TEMP",
                    "TMP",
                    "TMPDIR",
                    "APPDATA",
                    "LOCALAPPDATA",
                    "XDG_CACHE_HOME",
                ),
                str(home),
            )
        )
        env.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTEST_ADDOPTS="", NO_COLOR="1")
        output = p / "probe.json"
        cfg = {
            "source": str(source),
            "target": plan.target,
            "line": line,
            "method": method,
            "tests": plan.tests,
            "sites": plan.sites,
            "subset": subset,
            "output": str(output),
        }
        r = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", str(HERE / "external_probe.py")],
            cwd=root,
            env=env,
            capture_output=True,
            check=False,
            input=json.dumps(cfg).encode(),
            timeout=plan.timeout,
        )
        if r.returncode or not output.exists():
            raise RuntimeError((r.stdout + r.stderr).decode("utf8", "replace")[-1800:])
        result = json.loads(output.read_bytes())
        if not result["valid"] or not result["loaded"]:
            print(
                "Invalid collection or run",
                result["rc"],
                len(result["selected_order"]),
                r.stdout[-320:],
                r.stderr[-240:],
                file=sys.stderr,
            )
        if method == "testmon" and not line:
            db = (root / ".testmondata").read_bytes()
            if not db.startswith(b"SQLite format 3") or (root / ".testmondata-wal").exists():
                raise RuntimeError("Unusable testmon basis")
        return result, db


def compact(r, line, seconds, subset=False):
    from scopeaudit.history import key_of

    passed, skipped, failed = (r.get(k, []) for k in ("passed", "skipped", "failed"))
    return {
        "line": line,
        "seconds": round(seconds, 6),
        "passed": len(passed),
        "skipped": len(skipped),
        "failed": len(failed),
        "valid": r.get("valid"),
        "rc": r.get("rc"),
        "target_loaded": r.get("loaded"),
        "hit": r.get("hit"),
        "subset": subset,
        "inventory": key_of(sorted(passed + skipped + failed)),
        "skipped_digest": key_of(sorted(skipped)),
        "failure_digest": key_of(sorted(failed)),
        "order": key_of(r.get("selected_order", [])),
    }


def extern(source, versions, plan, method, mutants):
    from scopeaudit.prove import clean_ok

    records = []
    states = {}
    controls = []
    for files in versions:
        t0 = perf_counter()
        clean, db = execute(source, files, plan, 0, method, (), None)
        cold = compact(clean, 0, perf_counter() - t0)
        if db:
            cold["database_bytes"] = len(db)
        records.append(cold)
        if not clean_ok(clean) or not clean["loaded"]:
            raise RuntimeError("Green baseline required")
        controls.append((clean, db))
    for uid, m in mutants:
        states[uid] = []
        for files, (clean, db) in zip(versions, controls, strict=True):
            t0 = perf_counter()
            modified = {**files, plan.target: m.apply(files[plan.target])}
            ids = clean.get("contexts", {}).get(str(m.line), [])
            # Line-only fallback for collection (empty context) or a missing hit.
            subset = ids if ids and "" not in ids else []
            run, _ = execute(source, modified, plan, m.line, method, subset, db)
            record = compact(
                run,
                m.line,
                perf_counter() - t0,
                len(run.get("selected_order", [])) < len(clean["selected_order"]),
            )
            record["mutation"] = uid
            if method == "coverage":
                record["selection_source"] = "contexts" if subset else "full_fallback"
                record["line_contexts"] = len(ids)
            records.append(record)
            observed = set(run.get("selected_order", ()))
            valid = (
                run["valid"]
                and run["loaded"]
                and run["hit"]
                and observed
                and observed <= set(clean["selected_order"])
                and set(run["skipped"]) == observed.intersection(clean["skipped"])
            )
            state = ("killed" if run["failed"] else "survived") if valid else "inconclusive"
            states[uid].append(state)
    return states, records, {"independent_full_reconfirmation": False}


def native(versions, plan, method):
    from scopeaudit import prove

    records = []
    original = prove._execute

    def timed(files, params, line, watch=(), subset=()):
        t0 = perf_counter()
        r = original(files, params, line, watch, subset)
        records.append(compact(r, line, perf_counter() - t0, bool(subset)))
        return r

    # Wall clock around the unchanged runner, no extra plugins in its pytest process.
    prove._execute = timed
    try:
        result = prove.compare_mutants(
            *versions, plan, impact=False if method == "full" else method
        )
    finally:
        prove._execute = original
    if result["status"] == "INCONCLUSIVE":
        raise RuntimeError(result["reason"])
    states = {r["id"]: [r["old"], r["new"]] for r in result["results"]}
    if result["case_reports"] != sum(r["passed"] + r["skipped"] + r["failed"] for r in records):
        raise RuntimeError("accounting mismatch")
    details = {
        "status": result["status"],
        "strategy": result["strategy"],
        "independent_full_reconfirmation": True,
        "decisions": [
            {k: r[k] for k in ("id", "outcome", "sources", "confirmed") if k in r}
            for r in result["results"]
        ],
    }
    return states, records, details


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, default=HERE.parents[1] / "src")
    p.add_argument("--repos", type=Path, nargs="+", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--project", action="append")
    p.add_argument("--method", choices=METHODS, action="append")
    p.add_argument("--reverse", action="store_true")
    p.add_argument("--trust", action="store_true")
    args = p.parse_args()
    if not args.trust:
        p.error("Review trusted revisions and installed packages before --trust")
    source = args.source.resolve()
    sys.path.insert(0, str(source))
    from scopeaudit import __version__
    from scopeaudit.gitio import CONFIGS, read_tree, test_path, tree
    from scopeaudit.history import key_of, tree_signature
    from scopeaudit.mutations import generate
    from scopeaudit.prove import Plan

    manifest = json.loads((HERE / "pairs.json").read_bytes())
    args.out.mkdir(parents=True, exist_ok=True)
    projects = args.project or list(manifest)
    methods = args.method or list(METHODS)
    if args.reverse:
        methods = methods[::-1]
        projects = projects[::-1]
    for project in projects:
        item = manifest[project]
        root = next(p / project for p in args.repos if (p / project / ".git").exists())
        a, b = (tree(root, item[k]) for k in ("base", "head"))
        if a.special or b.special or any(a.entries.get(c) != b.entries.get(c) for c in CONFIGS):
            raise ValueError(project)
        new = read_tree(root, b, b.entries)
        old = {n: v for n, v in new.items() if not test_path(n)}
        old.update(read_tree(root, a, [n for n in a.entries if test_path(n)]))
        versions = (old, new)
        plan = Plan(
            item["target"],
            operator=item["operator"],
            tests=tuple(item["tests"]),
            sites=tuple(item["sites"]),
            timeout=160,
        )
        raw = new[plan.target]
        mutants = [
            (key_of([plan.target, m.summary(), m.replacement.hex()])[:24], m)
            for m in generate(raw, operator=plan.operator)
            if m.line in plan.sites
        ]
        if len(mutants) > plan.limit or not mutants:
            raise ValueError("invalid plan")
        metadata = {
            "project": project,
            "inputs": item,
            "signatures": list(map(tree_signature, versions)),
            "mutants": {
                uid: dict(m.summary(), sha256=hashlib.sha256(m.apply(raw)).hexdigest())
                for uid, m in mutants
            },
            "versions": {
                k: meta.version(k) for k in ("pytest", "coverage", "pytest-testmon", "pretend")
            },
            "python": sys.version.split()[0],
            "platform": sys.platform,
            "scopeaudit": __version__,
            "implementation": {
                f.name: hashlib.sha256(f.read_bytes()).hexdigest()
                for f in sorted((source / "scopeaudit").glob("*.py"))
                if f.stem
                in {
                    "prove",
                    "mutations",
                    "_probe",
                    "_graph_probe",
                    "adaptive",
                    "dependency",
                    "ambient",
                }
            },
        }
        for method in methods:
            path = args.out / (project + "." + method + ".json")
            if path.exists():
                raise FileExistsError(path)
            t0 = perf_counter()
            if method in ("full", "adaptive"):
                states, records, details = native(versions, plan, method)
            else:
                states, records, details = extern(source, versions, plan, method, mutants)
            elapsed = round(perf_counter() - t0, 6)
            if set(states) != set(metadata["mutants"]):
                raise RuntimeError("Mutation mismatch")
            data = dict(
                metadata,
                method=method,
                seconds=elapsed,
                runs=len(records),
                states=states,
                details=details,
                cases=sum(r["passed"] + r["skipped"] + r["failed"] for r in records),
                initial_s=round(sum(r["seconds"] for r in records[:2]), 6),
                records=records,
            )
            with path.open("x", encoding="utf8") as f:
                json.dump(data, f, indent=2)
            print(
                project,
                method,
                elapsed,
                len(records),
                data["cases"],
                list(states.values()),
                flush=True,
            )


if __name__ == "__main__":
    main()
