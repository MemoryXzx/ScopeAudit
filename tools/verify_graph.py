"""Offline checks of the v0.4 reports. Uses the standard library only."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs" / "evidence" / "v4"
MODES = [
    "full",
    "direct",
    "prefix",
    "graph",
    "auto",
    "history-cold",
    "history-warm",
    "hybrid-cold",
    "hybrid-warm",
]
SIZES = {
    "iterators": (725, 4),
    "idna": (25, 4),
    "six": (199, 3),
    "sensitivity": (3, 2),
    "complete-loss": (725, 2),
}
CONTROLS = (
    "alias",
    "fixture",
    "relay",
    "dynamic",
    "indirect",
    "defaults",
    "ambient",
    "declared",
)


def require(ok, why):
    if not ok:
        raise ValueError(why)


def read(path):
    return json.loads(path.read_bytes())


def vector(r):
    return {row["id"]: row["outcome"] for row in r["results"]}


def check_against(ref, row, label):
    require(vector(row) == vector(ref) and row["status"] == ref["status"], label + " outcomes")
    require(row["controls_digest"] == ref["controls_digest"], label + " inventory")
    for key in ("base", "head", "target", "selector", "operator", "sites", "limit"):
        require(row[key] == ref[key], label + " " + key)
    for first, second in zip(ref["results"], row["results"], strict=True):
        require(first["id"] == second["id"], label + " order")
        if first["outcome"] in ("loss", "gain"):
            for side in ("old", "new"):
                k = side + "_witness_digest"
                require(first[k] == second[k] and second["confirmed"], label + " witness")


def check_dag(record):
    # Independent fixed-point check of reverse reachability on the recorded edges.
    n = len(record["nodes"])
    edges = record["edges"]
    require(all(0 <= e["from"] < e["to"] < n and e["via"] for e in edges), "invalid edge")
    for plan in record["plans"].values():
        seen = set(plan["seeds"])
        depth = 0
        while True:
            spread = {e["from"] for e in edges if e["to"] in seen}
            if spread <= seen:
                break
            seen.update(spread)
            depth += 1
        require(sorted(seen) == plan["closure"] and depth == plan["max_depth"], "closure")
        require(sorted(seen - set(plan["seeds"])) == plan["added"], "predecessors")
        require(plan["scheduled"] == (len(seen) if plan["reason"] == "closure" else n), "plan")


def extract(base=DATA):
    table = {}
    for name, (n, count) in SIZES.items():
        complete = name == "complete-loss"
        modes = ["full", "graph", "prefix"] if complete else MODES
        suite = {"n": n, "k": count, "rows": {m: [] for m in modes}}
        for ext in [""] if complete else ["", "-reverse"]:
            directory = base / "runs" / (name + ext)
            ref = read(directory / "full.json")
            meta = read(directory / "matrix.json")
            require(
                len(vector(ref)) == count and meta["n"] == n and ref["tested"] == count, name
            )
            require(
                ref["counts"]
                == (
                    {"loss": 1, "both_survived": 1}
                    if name in ("complete-loss", "sensitivity")
                    else {"both_killed": count}
                ),
                name + " labels",
            )
            require(
                set(meta["rows"]) == set(modes) and meta["scopeaudit"] == "0.4.0",
                name + " matrix",
            )
            if ext:
                require(vector(ref) == suite["outcomes"], name + " order effect")
            else:
                suite.update(
                    outcomes=vector(ref),
                    base=ref["base"],
                    head=ref["head"],
                    target=ref["target"],
                    tests=ref["selector"],
                )
            for mode in modes:
                row = read(directory / (mode + ".json"))
                label = name + ext + "/" + mode
                check_against(ref, row, label)
                facts = meta["rows"][mode]
                require(
                    facts["state"] == "MATCH" and facts["outcomes"] == vector(row),
                    label + " match",
                )
                for a, b in (
                    ("time", "elapsed_s"),
                    ("cases", "case_reports"),
                    ("processes", "runs"),
                    ("wall", "wall_with_extra_audit_s"),
                ):
                    require(facts[a] == row[b], label + " matrix " + a)
                if mode == "direct":
                    require(row["audit"]["state"] == "MATCH", label + " built-in audit")
                if name + ext == "iterators-reverse" and mode.startswith("history-"):
                    if mode.endswith("warm"):
                        require(
                            row["strategy"]["hits_reused"] == 0,
                            label + " expected invalidation",
                        )
                        suite["invalidated_s"] = row["elapsed_s"]
                    row = read(base / "recheck" / (mode + ".json"))
                    check_against(ref, row, label + " repeat")
                if mode.endswith("-warm"):
                    require(
                        row["strategy"]["hits_reused"] > 0, label + " unverified warm cache"
                    )
                if mode.endswith("-cold"):
                    require(row["strategy"]["hits_reused"] == 0, label + " nonempty cache")
                suite["rows"][mode].append(
                    {
                        "s": row["elapsed_s"],
                        "wall": row["wall_with_extra_audit_s"],
                        "cases": row["case_reports"],
                        "runs": row["runs"],
                        "hits": row["strategy"]["hits_reused"],
                        "fallbacks": row["strategy"]["fallback_runs"],
                    }
                )
                for dag in row.get("graphs", {}).values():
                    check_dag(dag)
                if mode == "graph" and not ext:
                    graph = row["graphs"]["new"]
                    suite["details"] = {
                        "edges": len(graph["edges"]),
                        "uncertain": len(graph["uncertain"]),
                        "plans": {},
                    }
                    for line, p in graph["plans"].items():
                        suite["details"]["plans"][line] = [
                            len(p["seeds"]),
                            len(p["closure"]),
                            p["scheduled"],
                            p["reason"],
                            p["max_depth"],
                        ]
        table[name] = suite
    require(
        table["sensitivity"]["outcomes"] == table["complete-loss"]["outcomes"],
        "scope changed labels",
    )
    controls = {}
    for name in CONTROLS:
        records = read(base / "controls" / (name + ".json"))
        ref = records["full"]
        require(
            ref["status"] == "LOSS" and records["direct"]["audit"]["state"] == "MISMATCH", name
        )
        g = records["graph"]
        require(
            g["audit"]["state"] == ("MISMATCH" if name == "ambient" else "MATCH"),
            name + " audit",
        )
        require(
            g["status"] == ("INCONCLUSIVE" if name == "ambient" else "LOSS"), name + " decision"
        )
        require(g["audit"]["full_outcomes"] == vector(ref), name + " reference")
        require((vector(g) == vector(ref)) == (name != "ambient"), name + " candidate")
        require(records["prefix"]["match_reference"] == "MATCH", name + " prefix")
        dag = g["graphs"]["new"]
        check_dag(dag)
        p = dag["plans"]["2"]
        controls[name] = [
            len(dag["nodes"]),
            p["scheduled"],
            p["reason"],
            p["max_depth"],
            g["audit"]["state"],
            records["graph-auto"]["match_reference"],
        ]
    return {"projects": table, "controls": controls}


def main():
    data = extract()
    require(data == read(DATA / "summary.json"), "summary")
    evidence = read(DATA / "release.json")
    # This distribution carries archived results, plus the current source tree.
    for name, digest in evidence["sha256"].items():
        if not name.startswith("docs/"):
            continue
        path = ROOT / name
        require(
            path.resolve().is_relative_to(ROOT)
            and hashlib.sha256(path.read_bytes()).hexdigest() == digest,
            name,
        )
    logs = (DATA / "tests.txt").read_text(encoding="utf8")
    ids = re.findall(r"^tests/([^\n]+?) PASSED +\[", logs, re.M)
    require(
        len(set(ids)) == 291
        and "290 passed, 1 skipped" in logs
        and logs.count("289 passed, 2 skipped") == 2,
        "platform logs",
    )
    print(
        "Graph checks passed. 72 main runs, 3 full-suite sensitivity runs, 2 cache repeats and 8 controls."
    )


if __name__ == "__main__":
    main()
