"""Recreate the v0.8 report from locked, offline data with the standard library."""

import hashlib
import json
import math
import random
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
D = ROOT / "docs/evidence/v8"
OLD = D.parent / "v5"
REF = ROOT / "benchmarks/reference07"


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def read(p):
    return json.loads(p.read_bytes())


def check(ok, why):
    if not ok:
        raise ValueError(why)


def record(group):
    freeze = read(D / "freeze.json")
    manifest = D / (group + ".json")
    rows = read(manifest)
    source = (
        read(D / "labels.json")
        if group == "unseen"
        else read(OLD / "labels.json")["annotations"]
    )
    label = {r["id"]: r["label"] for r in source}
    check(
        len(rows) == len({x["head"] for x in rows}) == len({x["id"] for x in rows}),
        "duplicate head or ID",
    )
    predictions = []
    for n, base in ((7, REF), (8, ROOT / "benchmarks/reference08")):
        run = read(D / f"{group}-v{n}.json")
        check(
            run["manifest_sha256"] == sha(manifest) and run["version"] == f"0.{n}.0",
            "input or version",
        )
        check(
            run["engine"]
            == freeze["engine" + str(n)]
            == {f.name: sha(f) for f in (base / "src/scopeaudit").glob("*.py")},
            "engine drift",
        )
        check(set(run["predictions"]) == {r["id"] for r in rows}, "coverage")
        predictions.append(run)
    check(predictions[0]["python"] == predictions[1]["python"], "different interpreters")
    out = []
    for r in rows:
        k = r["id"]
        a, b = (p["predictions"][k] for p in predictions)
        check(a["sha256"] == b["sha256"] and len(a["sha256"]) == 2, k + " file mismatch")
        check(
            not (set(r) & {"label", "gold", "reference", "weakened"}), k + " labels in inputs"
        )
        check(type(a["directional"]) is bool and type(b["directional"]) is bool, k)
        check(label[k] in {"W", "S", "E", "C", "U"}, k)
        out.append(
            dict(
                r,
                label=label[k],
                v7=a["directional"],
                v8=b["directional"],
                partial=a["partial"] or b["partial"],
            )
        )
    return out


def cells(records, version):
    c = Counter()
    for t in records:
        y = t["label"]
        pred = t[version]
        if y == "U":
            c["unknown"] += 1
            c["unknown_alerts"] += int(pred)
        else:
            c["tp" if y == "W" and pred else "fn" if y == "W" else "fp" if pred else "tn"] += 1
    return [c[k] for k in ("tp", "fp", "fn", "tn", "unknown", "unknown_alerts")]


def metrics(c):
    tp, fp, fn, tn, u, a = c

    def rate(x, n):
        return round(x / n, 6) if n else None

    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "unknown": u,
        "unknown_alerts": a,
        "precision": rate(tp, tp + fp),
        "recall": rate(tp, tp + fn),
        "fpr": rate(fp, tn + fp),
        "f1": rate(2 * tp, 2 * tp + fn + fp),
        "accuracy": rate(tp + tn, tp + fp + fn + tn),
    }


def score(rows):
    return {
        "n": len(rows),
        "projects": len({r["project"] for r in rows}),
        "positive_projects": len({r["project"] for r in rows if r["label"] == "W"}),
        "labels": dict(Counter(v["label"] for v in rows)),
        "partial": sum(r["partial"] for r in rows),
        **{s: metrics(cells(rows, s)) for s in ("v7", "v8")},
    }


def interval(rows):
    # Paired bootstrap, resampling repository names rather than individual edits.
    rng = random.Random(8059)
    projects = defaultdict(list)
    for r in rows:
        projects[r["project"]].append(r)
    pools = [
        cells(group, "v7")[:4] + cells(group, "v8")[:4] for _, group in sorted(projects.items())
    ]
    measures = defaultdict(list)
    for _ in range(5000):
        sample = rng.choices(pools, k=len(pools))
        counts = [sum(c) for c in zip(*sample, strict=True)]
        left, right = (metrics(counts[i : i + 4] + [0, 0]) for i in (0, 4))
        for k in ("recall", "precision", "fpr"):
            if left[k] is not None and right[k] is not None:
                measures[k].append(right[k])
                measures[k + "_delta"].append(round(right[k] - left[k], 6))
    return {
        k: [sorted(z)[int(len(z) * p)] for p in (0.025, 0.975)] for k, z in measures.items()
    }


def compare(rows):
    valid = [r for r in rows if r["label"] != "U" and r["v7"] != r["v8"]]
    up = sum(r["v8"] == (r["label"] == "W") for r in valid)
    down = len(valid) - up
    n = len(valid)
    p = min(1.0, 2 * sum(math.comb(n, k) for k in range(min(up, down) + 1)) / (2**n))
    return {"better": up, "worse": down, "exact_p_ignoring_clustering": p}


def calculate():
    lock = read(D / "lock.json")
    check(
        lock["labels"] == sha(D / "labels.json")
        and lock["protocol_and_engine"] == sha(D / "freeze.json"),
        "frozen labels",
    )
    frozen = read(D / "freeze.json")
    check(
        sha(D / "protocol.md") == frozen["label_protocol"]
        and sha(D / "unseen.json") == frozen["dataset"],
        "protocol or sample changed",
    )
    for n, h in frozen["scripts"].items():
        check(sha(ROOT / "benchmarks" / n) == h, n)
    x = record("unseen")
    y = record("archive")
    check(len(x) == len(read(D / "labels.json")) == 362 and len(y) == 215, "sizes")
    original = read(OLD / "context.json")
    check(all(original[r["id"]]["directional"] == r["v7"] for r in y), "old benchmark parity")
    seen = set(read(D / "past.json"))
    projects = read(D / "projects.json")
    check(not seen.intersection(s.lower() for s in projects), "repository reuse")
    check(all(r["project"] in projects for r in x), "unknown project")
    prior = read(OLD / "edits.json")
    check(not {r["head"] for r in x} & {t["head"] for t in prior}, "commit reuse")
    inputs = {r["input_hash"] for r in prior}
    unique = []
    for r in x:
        if r["input_hash"] not in inputs:
            unique.append(r)
            inputs.add(r["input_hash"])
    return {
        "archive": score(y),
        "unseen": score(x),
        "without_deletions": score([t for t in x if t["bucket"] != "deleted"]),
        "unseen_dedup": score(unique),
        "isolated": score([t for t in x if t["isolated"]]),
        "unseen_buckets": {
            k: score([t for t in x if t["bucket"] == k])
            for k in sorted({q["bucket"] for q in x})
        },
        "bootstrap": interval(x),
        "paired": compare(x),
        "paired_positive": compare([t for t in x if t["label"] == "W"]),
        "repo_count": len(projects),
        "mined": sum(r["commits"] for r in projects.values()),
        "candidates": sum(r["candidates"] for r in projects.values()),
    }


def verify_external():
    assets = D / "upstream"
    controls = 0
    for name in ("faker", "msgspec", "django-import-export"):
        ref = read(assets / (name + ".json"))
        old = read(assets / (name + "-scan.json"))
        new = read(assets / (name + "-patched.json"))
        check(
            old["head"] == ref["commit"] and old["plugin_version"] == "0.8.0",
            name + " snapshot",
        )
        check(
            new["after"] == 0 and new["before"] == len(old["findings"]),
            name + " changed findings",
        )
        for path, line in ref["locations"]:
            check(
                any(t["path"] == path and t["line"] == line for t in old["findings"]),
                name + " location",
            )
        check(set(ref["checks"]) == {"3.11.18", "3.14.7"}, name + " versions")
        for record_set in ref["checks"].values():
            qty = record_set["original-control"]["passed"]
            check(qty > 0 and record_set["fixed-control"]["failed"] == qty, name + " control")
            check(
                record_set["original"]["passed"] == qty == record_set["fixed"]["passed"],
                name + " normal",
            )
            check(
                record_set["original-full"] == record_set["fixed-full"]
                and not record_set["fixed-full"]["failed"],
                name + " module",
            )
            controls += qty
    check(controls == 32, "two environments")
    for num, total in [(7, 134), (8, 127)]:
        queue = read(D / f"queue-v{num}.json")["files"]
        exact = read(D / f"unseen-v{num}.json")["predictions"]
        check(
            set(queue) == set(exact) and sum(r["directional"] for r in queue.values()) == total,
            "file flags",
        )
        check(
            all(queue[k]["directional"] for k, r in exact.items() if r["directional"]),
            "local flags",
        )
    check(read(D / "editor.json")["extension"] == "0.8.0", "editor")
    log = (D / "tests.txt").read_text(encoding="utf8")
    check(
        "final-codes-0000000" in log
        and "GUEST-EXIT-0" in log
        and log.count("450 passed, 2 skipped") == 2
        and "451 passed, 1 skipped" in log,
        "test matrix",
    )


def main():
    summary = calculate()
    verify_external()
    check(summary == read(D / "summary.json"), "summary mismatch")
    release = read(D / "release.json")
    for name, h in release["sha256"].items():
        p = (ROOT / name).resolve()
        base = ROOT / "benchmarks/reference08"
        original = (
            (base / name)
            if name.startswith("src/scopeaudit/")
            else (base / "saved" / (name + ".txt"))
        )
        if original.is_file():
            p = original.resolve()
        check(p.is_relative_to(ROOT) and sha(p) == h, name)
    print("v0.8 file predictions, frozen inputs and recomputed statistics verified.")
    print(json.dumps(summary["unseen"]))


if __name__ == "__main__":
    main()
