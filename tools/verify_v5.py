"""Recalculate v0.5 metrics and validate recorded evidence. Standard library only."""

from __future__ import annotations

import hashlib
import json
import math
import random
import statistics
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
D = ROOT / "docs/evidence/v5"
METRICS = (
    "high",
    "high_or_example",
    "bounded_priority",
    "review",
    "directional",
    "no_scalar",
    "no_text",
    "no_identity",
    "no_message",
    "no_exception",
)


def read(name):
    return json.loads((D / (name + ".json")).read_bytes())


def require(flag, desc):
    if not flag:
        raise ValueError(desc)


def check_hashes(base, table):
    for name, expected in table.items():
        path = (base / name).resolve()
        require(
            path.is_relative_to(base)
            and hashlib.sha256(path.read_bytes()).hexdigest() == expected,
            name,
        )


def fraction(n, d):
    return round(n / d, 6) if d else None


def metrics(rows, key):
    cm = Counter()
    for r in rows:
        if r["label"] == "U":
            cm["alert_unresolved"] += int(r[key])
            cm["unresolved"] += 1
        else:
            cm[("t" if r[key] == (r["label"] == "W") else "f") + ("p" if r[key] else "n")] += 1
    a, b, c, d = [cm[k] for k in ("tp", "fp", "fn", "tn")]
    return {
        "tp": a,
        "fp": b,
        "fn": c,
        "tn": d,
        "n": a + b + c + d,
        "unresolved": cm["unresolved"],
        "alerts_unresolved": cm["alert_unresolved"],
        "precision": fraction(a, a + b),
        "recall": fraction(a, a + c),
        "f1": fraction(2 * a, 2 * a + b + c),
    }


def paired(rows, first, second):
    by_project = defaultdict(list)
    correct = worse = 0
    for r in rows:
        selected = by_project[r["project"]]
        if r["label"] == "U":
            continue
        if r["label"] == "W":
            selected.append(int(r[second]) - int(r[first]))
        if r[first] != r[second]:
            if r[second] == (r["label"] == "W"):
                correct += 1
            else:
                worse += 1
    diff = []
    rng = random.Random(502026)
    projects = list(by_project.values())
    for _ in range(5000):
        draws = [x for group in rng.choices(projects, k=len(projects)) for x in group]
        if draws:
            diff.append(sum(draws) / len(draws))
    diff.sort()
    k = correct + worse
    return {
        "fixed": correct,
        "regressed": worse,
        "two_sided_p": round(
            min(1, 2 * sum(math.comb(k, i) for i in range(min(correct, worse) + 1)) / (2**k)), 6
        ),
        "recall_delta_project_bootstrap": [
            round(diff[int((len(diff) - 1) * p)], 5) for p in (0.025, 0.975)
        ],
    }


def results():
    projects = read("projects")
    edits = read("edits")
    labels = {r["id"]: r for r in read("labels")["annotations"]}
    sampling = read("sampling")
    require(len(edits) == len({e["id"] for e in edits}) == len(labels) == 282, "IDs")
    require(
        {i for row in sampling.values() for i in row["selected"]} == set(labels),
        "sample membership",
    )
    require(len({r["head"] for r in edits}) == 282, "one item per commit")
    ctx = read("context")
    tables = {}
    for split in ("dev", "holdout"):
        legacy, now = read(split + "-v4"), read(split + "-v5")
        rows = []
        for z in edits:
            if z["split"] != split:
                continue
            i = z["id"]
            a, b = legacy[i], now[i]
            require(a["input_hash"] == z["input_hash"] == b["input_hash"], i + " input")
            require(
                labels[i]["split"] == projects[z["project"]]["split"] == split, i + " split"
            )
            require(a["high"] == b["raw_high"], i + " legacy high")
            require(labels[i]["label"] in ("W", "C", "S", "E", "U"), i + " label")
            rows.append({**z, **labels[i], **a, **b})
        require(
            len(legacy) == len(rows) == len(now) == (67 if split == "dev" else 215), "coverage"
        )
        tables[split] = {
            "projects": len({v["project"] for v in rows}),
            "labels": dict(Counter(v["label"] for v in rows)),
            "metrics": {k: metrics(rows, k) for k in METRICS},
        }
        if split == "holdout":
            require(len(ctx) == len(rows), "context size")
            full = [{**r, **ctx[r["id"]]} for r in rows]
            x = tables[split]
            x["paired_vs_high"] = paired(rows, "high", "directional")
            x["paired_vs_examples"] = paired(rows, "high_or_example", "directional")
            x["full_files"] = {k: metrics(full, k) for k in ("high", "directional")}
            x["partial"] = sum(v["partial"] for v in full)
            x["whole_paired"] = paired(full, "high", "directional")
            for name, subset in [
                ("unchanged_context", [r for r in rows if r["isolated"]]),
                ("without_deletions", [r for r in rows if r["bucket"] != "deleted"]),
                (
                    "excluding_boolean_return_examples",
                    [r for r in rows if r["index"] not in (174, 203)],
                ),
            ]:
                x[name] = {k: metrics(subset, k) for k in ("high", "directional")}
            x["misses"] = [r["id"] for r in rows if r["label"] == "W" and not r["directional"]]
            x["false_positives"] = [
                r["id"] for r in rows if r["label"] not in ("W", "U") and r["directional"]
            ]
    tables["mining"] = {
        "commits": sum(r["commits"] for r in sampling.values()),
        "candidates": sum(r["candidate_lines"] for r in sampling.values()),
        "projects": len(projects),
    }
    return tables


def dynamic_metrics():
    all_rows = read("runs")
    by_set = defaultdict(dict)
    for r in all_rows:
        key = (r["project"], r["method"])
        require(key not in by_set[r["series"]], "duplicate run")
        by_set[r["series"]][key] = r
    totals = {}
    for group, rows in by_set.items():
        current = {}
        for (project, method), row in rows.items():
            if group == "calibration":
                ref = read("calibration-reference")
            else:
                ref = by_set["forward" if group == "ablation" else group][project, "full"]
            same = all(
                row[field] == ref[field]
                for field in (
                    "base",
                    "head",
                    "target",
                    "selector",
                    "sites",
                    "status",
                    "controls_digest",
                    "outcomes",
                    "witnesses",
                )
            )
            require(
                same
                and row["status"] != "INCONCLUSIVE"
                and all(
                    y in ("both_killed", "both_survived", "gain", "loss")
                    for y in row["outcomes"].values()
                ),
                "agreement " + group + "/" + project + "/" + method,
            )
            stats = current.setdefault(
                method,
                {
                    "projects": 0,
                    "variants": 0,
                    "time": 0,
                    "wall": 0,
                    "cases": 0,
                    "runs": 0,
                    "losses": 0,
                    "no_packaging": 0,
                    "subset_runs": 0,
                },
            )
            stats["projects"] += 1
            stats["variants"] += len(row["outcomes"])
            stats["losses"] += list(row["outcomes"].values()).count("loss")
            for k in ("time", "wall", "cases", "runs", "subset_runs"):
                stats[k] = round(stats[k] + row[k], 5)
            if project != "packaging":
                stats["no_packaging"] = round(stats["no_packaging"] + row["time"], 5)
        totals[group] = current
    require(
        set(totals) == {"forward", "reverse", "serial", "large", "ablation", "calibration"},
        "group list",
    )
    for group in ("forward", "reverse", "serial", "large"):
        require(set(totals[group]) == {"graph", "adaptive", "graph-auto", "full"}, "methods")
        for r in totals[group].values():
            require(r["variants"] == (1 if group == "large" else 18), "scope")
    require(len(all_rows) == 107 and len(totals["ablation"]) == 5, "all dynamic rows")
    totals["mean"] = {
        m: {
            k: round(statistics.mean(totals[g][m][k] for g in ("forward", "reverse")), 6)
            for k in totals["forward"][m]
        }
        for m in totals["forward"]
    }
    states = read("controls")
    failures = defaultdict(list)
    for name, methods in states.items():
        require(methods["full"]["status"] == "LOSS", "control reference")
        for method, row in methods.items():
            if row["outcomes"] != methods["full"]["outcomes"] or row["status"] != "LOSS":
                failures[method].append(name)
            else:
                failures.setdefault(method, [])
    require(
        len(states) == 12 and all(len(v) == 7 for v in states.values()), "mechanism controls"
    )
    return {"groups": totals, "missed_controls": dict(failures)}


def main():
    for phase in ("static", "dynamic"):
        check_hashes(
            ROOT,
            {
                k: v
                for k, v in read("freeze-" + phase)["files"].items()
                if k.startswith("docs/")
            },
        )
    check_hashes(D, read("annotation-lock"))
    check_hashes(
        ROOT, {k: v for k, v in read("release")["sha256"].items() if k.startswith("docs/")}
    )
    require(results() == read("static-results"), "static stats")
    require(dynamic_metrics() == read("dynamic-results"), "dynamic stats")
    print("v0.5 verified: 282 edits, 215 held-out files, 107 project runs, 84 controlled runs.")


if __name__ == "__main__":
    main()
