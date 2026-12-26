"""Recalculate the two project holdouts, old regressions and editor timings offline."""

import json
import re
from pathlib import Path
from statistics import median

from verify_v8 import check, compare, interval, read, score, sha

ROOT = Path(__file__).resolve().parents[1]
E = ROOT / "docs/evidence"
B = ROOT / "benchmarks"
RC = E / "v9"
FINAL = RC / "final"
SIX = (32, 180, 283, 333, 344, 349)


def fingerprint(root):
    return {p.name: sha(p) for p in (root / "src/scopeaudit").glob("*.py")}


def compare_runs(items, labels, old, new):
    rows = read(items)
    keys = {r["id"] for r in rows}
    check(len(keys) == len(rows) == len({t["head"] for t in rows}), "unique commits")
    preds = []
    versions = set()
    for f, version in ((old, 8), (new, 9)):
        data = read(f)
        check(
            data["manifest_sha256"] == sha(items) and data["version"] == f"0.{version}.0",
            str(f),
        )
        check(set(data["predictions"]) == keys, "prediction coverage")
        check(
            data["engine"] == read(f.parent / "freeze.json")["engine" + str(version)],
            "source fingerprint",
        )
        versions.add(data["python"])
        preds.append(data["predictions"])
    check(len(versions) == 1, "Python version")
    out = []
    for x in rows:
        key = x["id"]
        check(
            not set(x) & {"label", "gold", "reference", "weakened"},
            "labels in prediction input",
        )
        a, b = (p[key] for p in preds)
        check(a["sha256"] == b["sha256"] and len(a["sha256"]) == 2, key + " input mismatch")
        check(type(a["directional"]) is type(b["directional"]) is bool, key + " decision")
        check(labels[key] in {"W", "C", "E", "U", "S"}, "unknown label")
        out.append(
            dict(
                x,
                label=labels[key],
                v7=a["directional"],
                v8=b["directional"],
                partial=a["partial"] or b["partial"],
            )
        )
    return out


def names(stats):
    # Use the same metric implementation as v0.8, remapping its two slots.
    if "v7" in stats:
        stats["v9"] = stats.pop("v8")
        stats["v8"] = stats.pop("v7")
    return stats


def summarize(rows):
    return names(score(rows))


def verify_set(folder, history):
    lock = read(folder / "lock.json")
    freeze = read(folder / "freeze.json")
    check(
        sha(folder / "freeze.json") == lock["protocol_and_engine"]
        and sha(folder / "labels.json") == lock["labels"],
        "label lock",
    )
    check(
        freeze["utc"] < lock["utc"] and sha(folder / "protocol.md") == freeze["label_protocol"],
        "protocol lock",
    )
    check(sha(folder / "unseen.json") == freeze["dataset"], "dataset")
    check(fingerprint(B / "reference08") == freeze["engine8"], "reference 0.8")
    check(
        fingerprint(B / "reference09" if folder == FINAL else B / "reference09rc")
        == freeze["engine9"],
        "candidate build",
    )
    for file, h in freeze["scripts"].items():
        check(sha(B / file) == h, file)
    annotations = read(folder / "labels.json")
    labels = {r["id"]: r["label"] for r in annotations}
    rows = compare_runs(
        folder / "unseen.json", labels, folder / "unseen-v8.json", folder / "unseen-v9.json"
    )
    check(len(rows) == len(labels) == len(annotations), "label coverage")
    projects = read(folder / "projects.json")
    excluded = read(folder / "excluded.json")
    previous = set(read(folder / "past.json"))
    check(not (previous | set(excluded)) & {n.lower() for n in projects}, "repository overlap")
    check({r["project"] for r in rows} <= set(projects), "manifest membership")
    check(not {x["head"] for x in history} & {r["head"] for r in rows}, "commit overlap")
    inputs = {r["input_hash"] for r in history}
    unique = []
    for r in rows:
        if r["input_hash"] not in inputs:
            unique.append(r)
            inputs.add(r["input_hash"])
    return {
        "primary": summarize(rows),
        "no_deletion": summarize([r for r in rows if r["bucket"] != "deleted"]),
        "only_isolated": summarize([r for r in rows if r["isolated"]]),
        "dedup": summarize(unique),
        "buckets": {
            k: summarize([x for x in rows if x["bucket"] == k])
            for k in sorted({y["bucket"] for y in rows})
        },
        "bootstrap": interval(rows),
        "paired": compare(rows),
        "repositories": len(projects),
        "excluded": excluded,
        "histories": sum(r["commits"] for r in projects.values()),
        "candidates": sum(r["candidates"] for r in projects.values()),
    }


def timing():
    data = read(RC / "speed.json")
    report = data["records"]
    check(
        len(report) == 2 * data["rounds"] and data["python"][0] == data["python"][1],
        "latency experiment",
    )
    check(data["ids"] == [read(E / "v8/unseen.json")[i]["id"] for i in SIX], "workload")
    for i, r in enumerate(report):
        check(
            r["round"] == i // 2 and r["version"] == 8 + ((i % 2) ^ (r["round"] % 2)),
            "alternating order",
        )
        if r["version"] == 9:
            check(
                (r["coldHits"], r["repeatHits"], r["editHits"]) == (0, 6, 5),
                "cache invalidation",
            )
    out = {}
    for key in ("cold", "repeat", "edit", "cli"):
        a, b = (median([r[key] for r in report if r["version"] == n]) for n in (8, 9))
        out[key] = {
            "v8_ms": round(a, 3),
            "v9_ms": round(b, 3),
            "reduction": round(1 - b / a, 5),
        }
    return out


def calculate():
    older = read(E / "v5/edits.json")
    prev = read(E / "v8/unseen.json")
    first = verify_set(RC, older + prev)
    final = verify_set(FINAL, older + prev + read(RC / "unseen.json"))
    checks = {}
    for path, folder, tag, pred in [
        ("archive", E / "v8", "archive", "archive"),
        ("prior", E / "v8", "unseen", "prior"),
        ("candidate", RC, "unseen", "candidate"),
    ]:
        annotated = (
            read(folder / "labels.json")
            if tag != "archive"
            else read(E / "v5/labels.json")["annotations"]
        )
        instances = compare_runs(
            folder / (tag + ".json"),
            {r["id"]: r["label"] for r in annotated},
            folder / (tag + "-v8.json"),
            FINAL / (pred + "-v9.json"),
        )
        if path == "prior":
            check(
                [
                    i
                    for i, x in enumerate(instances)
                    if x["label"] != "U" and x["v7"] != (x["label"] == "W")
                ]
                == list(SIX),
                "old error IDs",
            )
            check(
                all(instances[i]["v8"] == (instances[i]["label"] == "W") for i in SIX),
                "six targeted fixes",
            )
        checks[path] = summarize(instances)
    flags = {}
    for n in (8, 9):
        records = read(FINAL / f"queue-v{n}.json")
        actual = records["files"]
        exact = read(FINAL / f"unseen-v{n}.json")["predictions"]
        check(
            set(actual) == set(exact) and records["version"] == f"0.{n}.0", "whole file scope"
        )
        flags[f"v{n}"] = {
            k: sum(q[k] for q in actual.values()) for k in ("directional", "high", "findings")
        }
    return {
        "first_blind": first,
        "final_blind": final,
        "regression": checks,
        "queue": flags,
        "time": timing(),
    }


def check_interactive():
    shared = read(FINAL / "shared.json")
    queue = read(FINAL / "queue-v9.json")["files"]
    verdicts = read(FINAL / "unseen-v9.json")["predictions"]
    check(shared["hits"] + shared["misses"] == 2 * len(verdicts), "file count")
    check(
        shared["observations"]
        == {k: [r["directional"], queue[k]["directional"]] for k, r in verdicts.items()},
        "warm versus cold",
    )
    targets = read(RC / "targets.json")
    original = read(E / "v8/unseen.json")
    check([x["case"] for x in targets] == [original[i]["id"] for i in SIX], "targets")
    for x in targets:
        data = read(RC / "six" / (x["project"] + ".json"))
        check(
            data["head"] == x["head"]
            and data["focus"] == x["file"]
            and data["plugin_version"] == "0.9.0",
            "source match",
        )
        hits = [
            s
            for s in data["signals"]
            if s["test"] == x["test"] and (s["line"] == x["new"] or s["old_line"] == x["old"])
        ]
        check(x["v8"] != x["v9"] == any(t["priority"] for t in hits), x["project"])
    check(read(RC / "install.json")["matching_scripts"] == 37, "VSIX scripts")


def main():
    check_interactive()
    release = read(RC / "release.json")
    check(
        release["version"] == "0.9.0"
        and release["vsix_sha256"] == read(RC / "speed.json")["vsix"][1],
        "version",
    )
    for name, h in release["sha256"].items():
        reference = B / "reference09"
        path = (
            reference / name
            if name.startswith("src/scopeaudit/")
            else reference / "saved" / (name + ".txt")
        )
        if not path.exists():
            path = ROOT / name
        check(path.resolve().is_relative_to(ROOT) and sha(path) == h, name)
    host = read(RC / "editor.json")
    check(
        host["extension"] == "0.9.0"
        and host["warmHits"] > 0
        and host["compare"]
        and host["filtered"]
        and host["cleared"]
        and host["compensation"] == "COMPENSATED",
        "extension",
    )
    log = (RC / "tests.txt").read_text(encoding="utf8")
    check(
        "final-codes-0000000" in log
        and "GUEST-EXIT-0" in log
        and len(set(re.findall(r"^tests/(.+?) PASSED +\[", log, re.M))) == 533,
        "Linux tests",
    )
    check(
        log.count("531 passed, 2 skipped") == 2 and "532 passed, 1 skipped" in log,
        "Windows tests",
    )
    result = calculate()
    check(result == read(RC / "summary.json"), "summary")
    print(
        "0.9 offline validation passed. Both holdouts, all three regressions and paired timings were recomputed."
    )
    print(json.dumps(result["final_blind"]["primary"]))


if __name__ == "__main__":
    main()
