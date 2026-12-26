"""Compare ScopeAudit's decision with the independent pytest replay."""

import argparse
import importlib.metadata
import json
import sys
from pathlib import Path

from replay import CASES, digest, git, load


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repos", type=Path)
    parser.add_argument(
        "--source", type=Path, default=Path(__file__).resolve().parents[2] / "src"
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--case", action="append", choices=list(CASES))
    parser.add_argument("--trust", action="store_true")
    args = parser.parse_args()
    if not args.trust:
        parser.error("Review the upstream sources, tests and dependencies before --trust")
    sys.path.insert(0, str(args.source.resolve()))
    from scopeaudit import __version__
    from scopeaudit.prove import Plan, compare_mutants

    if __version__ != "0.6.0":
        raise ValueError("Use the pinned 0.6.0 source")
    args.out.mkdir(parents=True, exist_ok=True)
    for key in args.case or CASES:
        row = CASES[key]
        repo = args.repos / row.get("repo", key)
        head = row["head"]
        base = git(repo, "rev-parse", head + "^").decode().strip()
        (old, new), changed = load(repo, head, base)
        if key == "dateutil":
            dep = importlib.metadata.distribution("python-dateutil")
            name = "dateutil/zoneinfo/dateutil-zoneinfo.tar.gz"
            data = dep.locate_file(name).read_bytes()
            old["src/" + name] = new["src/" + name] = data
        content = new[row["file"]]
        before = row["before"].encode()
        if content.count(before) != 1 or old[row["file"]] != content:
            raise ValueError("anchor")
        site = content[: content.index(before)].count(b"\n") + 1
        edit = {
            "source_sha256": digest(content),
            "target": row["file"],
            "site": site,
            "before": row["before"],
            "after": row["after"],
            "operator": "historical-" + key,
        }
        plan = Plan(
            edit["target"],
            edit=edit,
            tests=tuple(row["tests"]),
            plugins=tuple(row.get("plugins", [])),
            timeout=120,
        )
        result = compare_mutants(old, new, plan, impact="adaptive")
        record = {
            "version": __version__,
            "base": base,
            "head": head,
            "changed": changed,
            "edit": edit,
            "result": result,
        }
        with (args.out / (key + ".json")).open("x", encoding="utf8") as f:
            json.dump(record, f, indent=2)
        print(key, result["status"], result["reason"], result["counts"], flush=True)


if __name__ == "__main__":
    main()
