"""Audit v0.6 artifacts offline, without importing or executing any upstream code."""

import hashlib
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
D = ROOT / "docs/evidence/v6"
B = ROOT / "benchmarks"


def read(f):
    return json.loads(f.read_bytes())


def sha(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def check(x, n):
    if not x:
        raise ValueError(n)


def review():
    rows = read(D / "review.json")
    before = {
        r["id"]: r["label"]
        for r in read(D.parent / "v5/labels.json")["annotations"]
        if r["split"] == "holdout"
    }
    check(
        len(rows) == 215
        and {r["id"] for r in rows} == set(before)
        and {x["order"] for x in rows} == set(range(215)),
        "review index",
    )
    for r in rows:
        check(
            r["second"] in list("WSECU") and r["reason"] and r["first"] == before[r["id"]],
            r["id"],
        )
    a, b = [Counter(r[k] for r in rows) for k in ("first", "second")]
    hits = sum(x["first"] == x["second"] for x in rows)
    exp = sum(a[k] * b[k] for k in a) / (215 * 215)
    common = [x for x in rows if x["first"] == x["second"] != "U"]
    metrics = {}
    for field, path in [("high", "holdout-v4"), ("directional", "holdout-v5")]:
        base = read(D.parent / "v5" / (path + ".json"))
        counts = Counter()
        for x in common:
            pred = base[x["id"]][field]
            counts[("t" if pred == (x["first"] == "W") else "f") + ("p" if pred else "n")] += 1
        metrics[field] = dict(counts)
    return {
        "n": len(rows),
        "agree": hits,
        "kappa": round((hits / 215 - exp) / (1 - exp), 5),
        "common": len(common),
        "counts": metrics,
        "joint": dict(Counter(x["first"] + x["second"] for x in rows)),
    }


def outcome(r):
    return {x["id"]: x["outcome"] for x in r["results"]}


def inspect_cases():
    rows = read(D / "cases.json")
    check(
        len(rows) == 27
        and len({x["head"] for x in rows}) == 19
        and len({x["project"] for x in rows}) == 12,
        "project coverage",
    )
    loss = [r for r in rows if r["status"] == "LOSS"]
    check(len(loss) == len({x["head"] for x in loss}) == 15, "unique loss")
    check(len({x["project"] for x in loss}) == 10, "project count")
    check(sum(x["scope"] in {"module", "directory"} for x in loss) == 11, "scope count")
    for row in rows:
        path = ROOT / row["path"]
        check(path.resolve().is_relative_to(B) and path.is_file(), row["id"])
        obj = read(path)
        result = obj.get("result", obj)
        check(
            row["status"] == result["status"]
            and row["head"] == obj["head"]
            and row["base"] == obj["base"],
            row["id"] + " commit",
        )
        check([result["clean"][k]["passed"] for k in ("old", "new")] == row["passed"], "counts")
        if row["status"] == "LOSS":
            hits = [x for x in result["results"] if x["outcome"] == "loss"]
            check(
                len(hits) == 1
                and hits[0]["confirmed"]
                and hits[0]["old_witnesses"] == row["witnesses"]
                and not hits[0]["new_witnesses"],
                row["id"] + " confirmation",
            )
            check(hits[0]["sources"] == ["full", "full"], row["id"] + " full scope")
        if row.get("candidate"):
            candidate = read(ROOT / row["candidate"])
            check(
                outcome(candidate) == outcome(result)
                and result["controls_digest"] == candidate["controls_digest"],
                row["id"] + " candidate",
            )
            check(
                [
                    r.get("old_witness_digest")
                    for r in candidate["results"]
                    if r["outcome"] == "loss"
                ]
                == [
                    r.get("old_witness_digest")
                    for r in result["results"]
                    if r["outcome"] == "loss"
                ],
                "witnesses",
            )
        if row["id"].startswith("C-"):
            check(result["audit"]["state"] == "MATCH", "independent audit")
    check(
        Counter(x["status"] for x in rows)
        == {"LOSS": 15, "INCONCLUSIVE": 6, "NO_LOSS_OBSERVED": 6},
        "outcomes",
    )
    return len(rows)


def costs():
    rows = read(D / "cost.json")
    check(len(rows) == 43, "runs")
    ref = {(r["panel"], r["project"]): r for r in rows if r["method"] == "full"}
    output = {}
    for panel in ("main", "large"):
        for method in ("v5", "adaptive", "full", "graph"):
            totals = []
            for order in ("A", "B"):
                r = [
                    x
                    for x in rows
                    if x["panel"] == panel and x["method"] == method and x["order"] == order
                ]
                if not r:
                    check(method in ("full", "graph"), "missing pair")
                    continue
                check(
                    len(r) == len({x["project"] for x in r}) == (6 if panel == "main" else 1),
                    "size",
                )
                for x in r:
                    base = ref[panel, x["project"]]
                    check(
                        x["status"] != "INCONCLUSIVE"
                        and all(
                            x[k] == base[k]
                            for k in (
                                "base",
                                "head",
                                "target",
                                "selector",
                                "sites",
                                "status",
                                "outcomes",
                                "controls_digest",
                                "witnesses",
                            )
                        ),
                        x["project"],
                    )
                    check(
                        x["version"] == ("0.6.0" if method == "adaptive" else "0.5.0"),
                        "version",
                    )
                totals.append(
                    {
                        k: round(sum(x[k] for x in r), 6)
                        for k in ("time", "wall", "cases", "runs", "subset_runs")
                    }
                )
            output.setdefault(panel, {})[method] = {
                "rounds": totals,
                **{k: round(sum(x[k] for x in totals) / len(totals), 6) for k in totals[0]},
            }
    return output


def main():
    for name, digest in read(D / "release.json")["sha256"].items():
        if not name.startswith(("docs/", "benchmarks/field_", "benchmarks/external")):
            continue
        p = (ROOT / name).resolve()
        check(p.is_relative_to(ROOT) and sha(p) == digest, name)
    for script in (
        "field_a/verify.py",
        "field_b/verify.py",
        "external/summarize.py",
        "external_extra/verify_positive.py",
    ):
        subprocess.run([sys.executable, str(B / script)], check=True, stdout=subprocess.DEVNULL)
    check(costs() == read(D / "cost-summary.json"), "timing summary")
    check(review() == read(D / "agreement.json"), "annotation agreement")
    inspect_cases()
    states = [read(p) for p in (D / "state").glob("*.json")]
    check(len(states) == 12 and all(x["status"] == "LOSS" for x in states), "state checks")
    check(read(D / "state/opaque_library.json")["audit"]["state"] == "MATCH", "CSV")
    print(
        "v0.6 offline checks passed: 27 field configurations, 43 cost runs, 215 reviews, 72 primary external comparisons and 12 state controls."
    )


if __name__ == "__main__":
    main()
