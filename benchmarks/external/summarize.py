"""Recompute comparative results using only the standard library. Never starts pytest."""

import argparse
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
METHODS = ("full", "testmon", "coverage", "adaptive")
CASES = json.loads((HERE / "pairs.json").read_bytes())
SMALL = [name for name in CASES if name not in {"packaging", "more-itertools"}]
GROUPS = {
    "small": SMALL + ["more-itertools"],
    "reverse": SMALL + ["more-itertools"],
    "large": ["packaging"],
    "large-reverse": ["packaging"],
    "controls": ["defaults", "fixture", "ambient", "opaque_library"],
}
KEYS = (
    "project",
    "inputs",
    "versions",
    "python",
    "platform",
    "scopeaudit",
    "signatures",
    "mutants",
    "implementation",
)


def check(ok, label):
    if not ok:
        raise ValueError(label)


def row_info(r, ref, path):
    records = r["records"]
    for k in KEYS:
        check(r.get(k) == ref.get(k), f"{path}: {k}")
    check(len(records) == r["runs"], str(path))
    check(
        sum(t["passed"] + t["failed"] + t["skipped"] for t in records) == r["cases"],
        str(path),
    )
    check(
        abs(sum(t["seconds"] for t in records[:2]) - r["initial_s"]) < 0.00001,
        str(path),
    )
    check(set(r["states"]) == set(ref["mutants"]), str(path))
    for rec, original in zip(records[:2], ref["records"][:2], strict=True):
        check(
            rec["line"] == 0 and rec["valid"] and rec["target_loaded"] and rec["rc"] == 0,
            str(path),
        )
        check(
            rec["inventory"] == original["inventory"]
            and rec["skipped_digest"] == original["skipped_digest"],
            f"{path}: inventory",
        )
    hits = sum(t["line"] > 0 and t["hit"] for t in records[2:])
    if r["method"] in ("testmon", "coverage"):
        check(len(records) == 2 + 2 * len(r["states"]), str(path))
        for i, t in enumerate(records[2:]):
            mystate = r["states"][t["mutation"]][i % 2]
            if mystate != "inconclusive":
                check(
                    t["valid"]
                    and t["target_loaded"]
                    and t["hit"]
                    and mystate == ("killed" if t["failed"] else "survived"),
                    str(path),
                )
        if r["method"] == "testmon":
            check(all(t["database_bytes"] > 0 for t in records[:2]), str(path))
    mismatches = [uid for uid, v in r["states"].items() if v != ref["states"][uid]]
    positives = [uid for uid, v in ref["states"].items() if v == ["killed", "survived"]]
    if r["project"] == "more-itertools" and not mismatches:
        # In this two-mutant control only one mutation failed, on the old side.
        failures = {t["failure_digest"] for t in records if t["failed"]}
        actual = {t["failure_digest"] for t in ref["records"] if t["failed"]}
        check(len(positives) == 1 and len(actual) == 1 and failures == actual, "witness")
    return {
        "seconds": r["seconds"],
        "initial_s": r["initial_s"],
        "post_initial_s": round(r["seconds"] - r["initial_s"], 6),
        "runs": r["runs"],
        "cases": r["cases"],
        "cases_after_initial": sum(
            t["passed"] + t["failed"] + t["skipped"] for t in records[2:]
        ),
        "variants": len(r["states"]),
        "agree": len(r["states"]) - len(mismatches),
        "loss_refs": len(positives),
        "losses_recovered": sum(uid not in mismatches for uid in positives),
        "inconclusive": sum("inconclusive" in v for v in r["states"].values()),
        "mutant_processes": sum(t["line"] > 0 for t in records),
        "hit_processes": hits,
        "subset_processes": sum(t["subset"] for t in records),
        "clean_order_differences": sum(
            records[i]["order"] != ref["records"][i]["order"] for i in (0, 1)
        ),
        "full_fallbacks": sum(t.get("selection_source") == "full_fallback" for t in records),
    }


def summarize(base):
    raw = {}
    digests = {}
    settings = set()
    revisions = set()
    for group, names in GROUPS.items():
        raw[group] = {}
        for name in names:
            ref = json.loads((base / group / (name + ".full.json")).read_bytes())
            if name in CASES:
                check(ref["inputs"] == CASES[name], name + " configuration")
            if group == "controls":
                check(
                    list(ref["states"].values()) == [["killed", "survived"]],
                    "control reference",
                )
            if group in ("reverse", "large-reverse"):
                alt = json.loads(
                    (
                        base
                        / ("small" if group == "reverse" else "large")
                        / (name + ".full.json")
                    ).read_bytes()
                )
                check(alt["states"] == ref["states"], name + " reference drift")
                for k in KEYS:
                    check(alt.get(k) == ref.get(k), name + "/" + k + " differs by round")
            raw[group][name] = {}
            for method in METHODS:
                path = base / group / (name + "." + method + ".json")
                row = json.loads(path.read_bytes())
                check(row["method"] == method and row["project"] == name, str(path))
                raw[group][name][method] = row_info(row, ref, path)
                digests[path.relative_to(base).as_posix()] = hashlib.sha256(
                    path.read_bytes()
                ).hexdigest()
                settings.add(
                    json.dumps(
                        {k: row[k] for k in ("versions", "python", "platform", "scopeaudit")},
                        sort_keys=True,
                    )
                )
                if "implementation" in row:
                    revisions.add(json.dumps(row["implementation"], sort_keys=True))
    check(len(settings) == 1 and len(revisions) == 1, "mixed versions")
    check(
        len(digests) == 72
        and {p.relative_to(base).as_posix() for p in base.glob("*/*.json")} == set(digests),
        "unexpected raw files",
    )

    def average(groups, names):
        return {
            m: {
                k: round(sum(raw[g][n][m][k] for g in groups for n in names) / len(groups), 6)
                for k in raw[groups[0]][names[0]][m]
            }
            for m in METHODS
        }

    totals = {
        "five_projects": average(["small", "reverse"], SMALL),
        "positive_control": average(["small", "reverse"], ["more-itertools"]),
        "large": average(["large", "large-reverse"], ["packaging"]),
        "synthetic": average(["controls"], GROUPS["controls"]),
    }
    for group, others in (
        ("six_projects", ("five_projects", "large")),
        ("all_repos", ("five_projects", "large", "positive_control")),
    ):
        totals[group] = {
            method: {
                k: round(sum(totals[n][method][k] for n in others), 6)
                for k in totals["large"][method]
            }
            for method in METHODS
        }
    return {
        "env": json.loads(settings.pop()),
        "code": json.loads(revisions.pop()),
        "totals": totals,
        "rows": raw,
        "sha256": digests,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--results", type=Path, default=HERE / "results")
    p.add_argument("--save", type=Path)
    args = p.parse_args()
    summary = summarize(args.results)
    for group, entries in summary["totals"].items():
        print(group)
        for method, t in entries.items():
            print(
                method,
                *[
                    round(t[k], 3)
                    for k in (
                        "seconds",
                        "initial_s",
                        "post_initial_s",
                        "cases",
                        "cases_after_initial",
                        "runs",
                        "agree",
                        "variants",
                        "losses_recovered",
                        "loss_refs",
                        "full_fallbacks",
                        "clean_order_differences",
                    )
                ],
            )
    if args.save:
        with args.save.open("x", encoding="utf8") as f:
            json.dump(summary, f, indent=2)
    else:
        check(
            summary == json.loads((HERE / "summary.json").read_bytes()),
            "summary or checksums differ",
        )
        print("Verified", len(summary["sha256"]), "raw records")


if __name__ == "__main__":
    main()
