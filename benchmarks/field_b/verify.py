"""Offline check of both record sets. No project is imported or executed."""

import json
from collections import Counter
from pathlib import Path

from replay import CASES, classify

HERE = Path(__file__).resolve().parent


def check(value, name):
    if not value:
        raise ValueError(name)


def main():
    pairs = Counter()
    heads = set()
    runs = 0
    for name, spec in CASES.items():
        row = json.loads((HERE / "official" / (name + ".json")).read_bytes())
        match = json.loads((HERE / "decisions" / (name + ".json")).read_bytes())
        decision = match["result"]
        check(all(row[k] == v for k, v in spec.items()), name)
        check(
            row["head"] == match["head"]
            and row["base"] == match["base"]
            and row["changed"] == match["changed"],
            name,
        )
        heads.add(row["head"])
        check(row["verdict"] == classify(row["records"]), name)
        check(
            all(p.split("/")[0] in ("test", "tests", "testing") for p in row["changed"]), name
        )
        check(
            match["edit"]["site"] == row["line"]
            and match["edit"]["target"] == row["file"]
            and match["edit"]["source_sha256"] == row["identity"],
            name,
        )
        check(all(match["edit"][k] == row[k] for k in ("before", "after")), name)
        for repeat in row["records"]:
            for k, v in repeat.items():
                check(
                    v["source_hash"] == row["identity" if k.endswith("normal") else "mutated"],
                    name,
                )
        check(
            decision["strategy"]["impact_mode"] == "adaptive"
            and not decision["strategy"]["subset_runs"],
            name,
        )
        if decision["status"] == "LOSS":
            sample = decision["results"][0]
            check(
                sample["confirmed"]
                and sample["old_witnesses"] == row["records"][0]["old_mutant"]["failed"]
                and not sample["new_witnesses"],
                name,
            )
        runs += decision["runs"]
        pairs[row["verdict"], decision["status"]] += 1
    check(len(heads) == 7 and runs == 50, "counts")
    check(
        pairs
        == Counter(
            {
                ("LOSS", "LOSS"): 4,
                ("LOSS", "INCONCLUSIVE"): 1,
                ("BOTH_KILLED", "NO_LOSS_OBSERVED"): 1,
                ("UNSTABLE", "INCONCLUSIVE"): 1,
                ("UNCOVERED", "INCONCLUSIVE"): 2,
            }
        ),
        "verdict matrix",
    )
    print("B: 7 commits, 9 configurations, 72 reference + 50 candidate runs verified.")


if __name__ == "__main__":
    main()
