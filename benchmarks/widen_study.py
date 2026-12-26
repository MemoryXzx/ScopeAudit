"""Run a strictly larger real scope and recheck that both local inventories survive.

Use in an isolated, trusted project environment. This reads Git snapshots, then
runs arbitrary tests as the current user. No selection, caching or search.
"""

import argparse
import json
import sys
import time
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from search_study import ROOT, execute


def measure(repo, row):
    import pytest

    import scopeaudit
    from scopeaudit import prove as engine
    from scopeaudit.history import key_of

    assert scopeaudit.__version__ == "0.7.0"
    site = row.get("edit", row)
    plan = engine.Plan(
        site["target"],
        operator=site["operator"],
        sites=(site["site"],),
        edit=row.get("edit"),
        tests=tuple(row["wider"]),
        plugins=tuple(row.get("plugins", [])),
        timeout=row.get("timeout", 150),
    )
    if plan.tests == tuple(row["tests"]):
        raise ValueError("Identical selectors")
    start = time.perf_counter()
    captures = []
    original_controls = engine.Trial.controls

    def record_controls(trial, mutants):
        # The original driver and its return data are left unchanged. These
        # additional controls are fresh child processes with local selectors.
        original_controls(trial, mutants)
        local_plan = replace(plan, tests=tuple(row["tests"]))
        narrow = [engine._execute(trial.files[i], local_plan, 0) for i in (0, 1)]
        sides = []
        for a, b in zip(narrow, trial.clean, strict=True):
            small, large = a.get("selected_order", []), b.get("selected_order", [])
            own = set(small)
            sides.append(
                {
                    "valid": engine.clean_ok(a) and engine.clean_ok(b),
                    "local": len(small),
                    "wider": len(large),
                    "added": len(set(large) - own),
                    "lost": len(own - set(large)),
                    "passing_added": len(set(b.get("passed", [])) - set(a.get("passed", []))),
                    "relative_order": [n for n in large if n in own] == small,
                    "same_results": all(
                        set(a.get(key, [])) <= set(b.get(key, []))
                        for key in ("passed", "skipped")
                    ),
                }
            )
        captures.append(
            {
                "local_controls_digest": key_of(
                    [
                        [r.get(k) for k in ("passed", "skipped", "selected_order")]
                        for r in narrow
                    ]
                ),
                "additional_local_controls": 2,
                "sides": sides,
            }
        )

    with patch.object(engine.Trial, "controls", record_controls):
        r = execute(repo, row, plan)
    if len(captures) != 1:
        raise ValueError("No inventory observation")
    r.update(
        case=row["name"],
        project=row["project"],
        mode="wider",
        version=scopeaudit.__version__,
        python=sys.version.split()[0],
        pytest=pytest.__version__,
        original=row["tests"],
        scope_check=captures[0],
        wall_s=round(time.perf_counter() - start, 4),
    )
    return r


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repos", nargs="+", type=Path)
    p.add_argument("--case", action="append")
    p.add_argument("--manifest", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--trust", action="store_true")
    args = p.parse_args()
    if not args.trust:
        p.error("Review the snapshots, dependencies, tests and mutations before --trust")
    sys.path.insert(0, str(ROOT / "src"))
    rows = json.loads(args.manifest.read_bytes())
    if args.case and set(args.case) - {x["name"] for x in rows}:
        p.error("Unknown case")
    args.out.mkdir(exist_ok=True, parents=True)
    for row in rows:
        if args.case and row["name"] not in args.case:
            continue
        if (
            not row["name"].replace("-", "").isascii()
            or not row["name"].replace("-", "").isalnum()
        ):
            raise ValueError("Invalid name")
        dst = args.out / (row["name"] + ".json")
        if dst.exists():
            raise FileExistsError(dst)
        repo = next(
            d / row["project"] for d in args.repos if (d / row["project"] / ".git").is_dir()
        )
        r = measure(repo, row)
        dst.write_text(json.dumps(r, indent=2), encoding="utf8")
        print(
            row["name"],
            r["status"],
            r["counts"],
            [s["added"] for s in r["scope_check"]["sides"]],
            flush=True,
        )


if __name__ == "__main__":
    main()
