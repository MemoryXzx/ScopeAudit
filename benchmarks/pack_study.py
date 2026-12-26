"""Condense the full reproducible run files. Preserve digests, evidence vectors and planner costs."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def compact(d):
    plans = {}
    for side, graph in d.get("graphs", {}).items():
        scheduler = graph.get("scheduler", {})
        groups = [{**g, "members": len(g["members"])} for g in scheduler.get("groups", [])]
        plans[side] = {
            "n": len(graph["nodes"]),
            "edges": len(graph["edges"]),
            "unknown": len(graph["uncertain"]),
            "plans": {
                k: {
                    "seeds": len(p["seeds"]),
                    "closure": len(p["closure"]),
                    "planned": p["scheduled"],
                    "reason": p["reason"],
                }
                for k, p in graph["plans"].items()
            },
            "groups": groups,
            "startup": scheduler.get("startup_s"),
            "full": scheduler.get("full_s"),
        }
    return {
        "version": d.get("version", "0.4.0"),
        "project": d.get("project"),
        "method": d.get("method"),
        "time": d["elapsed_s"],
        "wall": d.get("wall"),
        "cases": d["case_reports"],
        "runs": d["runs"],
        "status": d["status"],
        "fallback": d["strategy"]["fallback_runs"],
        "subset_runs": d["strategy"]["subset_runs"],
        "normal_subsets": d["strategy"]["subset_controls"],
        "controls_digest": d["controls_digest"],
        "outcomes": {r["id"]: r["outcome"] for r in d["results"]},
        "witnesses": {
            r["id"]: [r["old_witness_digest"], r["new_witness_digest"], r["confirmed"]]
            for r in d["results"]
            if r["outcome"] in ("loss", "gain")
        },
        "sources": [r.get("sources") for r in d["results"]],
        "plan": plans,
        **{
            k: d.get(k)
            for k in (
                "base",
                "head",
                "target",
                "selector",
                "sites",
                "pytest",
                "python",
                "clean",
            )
        },
    }


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pack(base, dest, extras):
    def write(n, v):
        (dest / (n + ".json")).write_text(
            json.dumps(v, indent=2, ensure_ascii=False), encoding="utf8"
        )

    dest.mkdir(exist_ok=True, parents=True)
    records = []
    for series in ("forward", "reverse", "ablation", "large", "serial", "calibration"):
        directory = base / series if series == "calibration" else base / "runs" / series
        for f in sorted(directory.glob("*.json")):
            row = compact(json.loads(f.read_bytes()))
            records.append(
                {
                    "series": series,
                    "path": f.relative_to(base).as_posix(),
                    "sha256": digest(f),
                    **row,
                }
            )
    write("runs", records)
    full_ref = extras / "complete-loss/full.json"
    write("calibration-reference", compact(json.loads(full_ref.read_bytes())))
    controls = {}
    for f in sorted((base / "state").glob("*.json")):
        obj = json.loads(f.read_bytes())
        controls.setdefault(obj["case"], {})[obj["method"]] = {
            "sha256": digest(f),
            **compact(obj),
        }
    write("controls", controls)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("base", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument(
        "--archive",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "docs/evidence/v4/runs",
    )
    args = p.parse_args()
    pack(args.base, args.out, args.archive)


if __name__ == "__main__":
    main()
