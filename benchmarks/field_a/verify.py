"""Offline integrity checks for targeted replays. No target code is executed."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def check(ok, label):
    if not ok:
        raise ValueError(label)


def verify():
    confirmed = set()
    projects = set()
    for name, n in [("cases", 9), ("supplemental", 6)]:
        entries = json.loads((HERE / (name + ".json")).read_bytes())
        check(len(entries) == n, name)
        for e in entries:
            case = e["name"]
            f = HERE / e["report"]
            check(
                f.resolve().is_relative_to(HERE)
                and hashlib.sha256(f.read_bytes()).hexdigest() == e["sha256"],
                case + " checksum",
            )
            x = json.loads(f.read_bytes())
            for key in (
                "base",
                "head",
                "target",
                "status",
                "source_sha256",
                "python",
                "pytest",
                "project",
                "operator",
            ):
                check(x[key] == e[key], case + " " + key)
            check(
                x["case"] == case and x["selector"] == e["tests"] and x["sites"] == [e["site"]],
                case + " scope",
            )
            check(
                not x["strategy"]["impact"] and not x["strategy"]["incremental"], case + " full"
            )
            check(
                {r["id"]: r["outcome"] for r in x["results"]} == e["outcomes"],
                case + " outcomes",
            )
            if not e["standard"]:
                edit = json.loads((HERE / "edits" / (case + ".json")).read_bytes())
                check(
                    all(
                        edit[k] == e[k]
                        for k in (
                            "source_sha256",
                            "site",
                            "operator",
                            "target",
                            "before",
                            "after",
                        )
                    ),
                    case + " patch",
                )
                if x["tested"]:
                    raw = json.dumps(
                        [e["before"], e["after"]], sort_keys=True, separators=(",", ":")
                    ).encode()
                    check(
                        hashlib.sha256(raw).hexdigest() == x["explicit_edit"]["edit_digest"],
                        case + " edit digest",
                    )
            if name == "supplemental":
                check(x["status"] != "LOSS", case + " unexpected positive")
                continue
            check(x["status"] == "LOSS" and x["counts"].get("loss") == 1, case + " verdict")
            row = next(r for r in x["results"] if r["outcome"] == "loss")
            check(
                row["confirmed"] and row["old_witnesses"] == e["witnesses"] and e["witnesses"],
                case + " witness",
            )
            check(
                row["old"] == "killed"
                and row["new"] == "survived"
                and row["sources"] == ["full", "full"],
                case + " direction",
            )
            for idx, key in enumerate(("old", "new")):
                clean = x["clean"][key]
                check(
                    clean["valid"]
                    and clean["passed"]
                    and clean["rc"] == 0
                    and not clean["failed"],
                    case + " control",
                )
                for field in ("passed", "skipped", "failed", "rc", "valid"):
                    check(row["repeat_clean"][idx][field] == clean[field], case + " repeat")
                for run in (row[key + "_run"], row["repeat_mutated"][idx]):
                    check(
                        run["valid"] and run["line_hit"] and run["target_loaded"],
                        case + " observed mutant",
                    )
                    check(
                        run["passed"] + run["failed"] == clean["passed"]
                        and run["skipped"] == clean["skipped"],
                        case + " inventory",
                    )
                    check((run["failed"] > 0) == (idx == 0), case + " repeated direction")
            confirmed.add(e["head"])
            projects.add(e["project"])
    check(len(confirmed) == 9 and len(projects) == 4, "unique revisions")
    print("9 targeted loss cases in 4 projects and 6 comparison/failed runs verified.")


if __name__ == "__main__":
    verify()
