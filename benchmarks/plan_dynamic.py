"""Freeze conditional sites using only clean coverage and collection, before running any mutation."""

import argparse
import json
from collections import Counter
from pathlib import Path

from scopeaudit.gitio import CONFIGS, InputError, git, read_tree, test_path, tree
from scopeaudit.mutations import generate
from scopeaudit.prove import Plan, _execute, clean_ok, summary


def choose(repo, ref):
    head = ref["latest_test"]
    plan = Plan(ref["target"], operator="condition", tests=tuple(ref["tests"]), timeout=100)
    manifest = dict(ref, release=ref["head"], head=head, operator=plan.operator, attempts=[])
    for line in (
        git(repo, "log", "--no-merges", "--format=%H %P", "-n", "4", head, "--", *plan.tests)
        .decode()
        .splitlines()
    ):
        if len(line.split()) != 2:
            continue
        h, b = line.split()
        record = {"head": h, "base": b}
        manifest["attempts"].append(record)
        try:
            a, z = tree(repo, b), tree(repo, h)
            if a.special or z.special:
                record["reason"] = "special_entries"
                continue
            if any(a.entries.get(p) != z.entries.get(p) for p in CONFIGS):
                record["reason"] = "changed_config"
                continue
            files = read_tree(repo, z, z.entries)
            old = {p: v for p, v in files.items() if not test_path(p)}
            old.update(read_tree(repo, a, [p for p in a.entries if test_path(p)]))
            sites = Counter(x.line for x in generate(files[plan.target], operator="condition"))
            watch = tuple(k for k, v in sites.items() if v == 1)
            if not watch:
                record["reason"] = "no_mutation_site"
                continue
            controls = [_execute(x, plan, 0, watch) for x in (old, files)]
            record["clean"] = [summary(x) for x in controls]
            if not all(map(clean_ok, controls)):
                record["reason"] = "not_clean"
                continue
            common = [
                k
                for k in watch
                if all(c["by_line"].get(str(k)) and k not in c["shared"] for c in controls)
            ]
            if not common:
                record["reason"] = "no_joint_coverage"
                continue
            selected = sorted({common[int((len(common) - 1) * q)] for q in (0.15, 0.50, 0.85)})
            record["reason"] = "ready"
            manifest.update(base=b, head=h, sites=selected, common=common)
            return manifest
        except (InputError, KeyError, ValueError) as exc:
            record["reason"] = "input:" + str(exc)[:100]
    return manifest


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repos", type=Path)
    p.add_argument("config", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--trust", action="store_true")
    args = p.parse_args()
    if not args.trust:
        p.error("review snapshots before running their tests")
    jobs = {}
    for name, ref in json.loads(args.config.read_bytes()).items():
        data = choose(args.repos / name, ref)
        jobs[name] = data
        print(
            name,
            data.get("sites"),
            [
                (
                    r["head"][:8],
                    r["reason"],
                    [(z["passed"], z["problem"]) for z in r.get("clean", [])],
                )
                for r in data["attempts"]
            ],
            flush=True,
        )
        args.out.write_text(json.dumps(jobs, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
