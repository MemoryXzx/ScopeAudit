"""Offline RC checks. No project downloads, tests, or network access."""

import json
import re
from pathlib import Path
from statistics import median

from verify_v8 import check, compare, interval, read, score, sha
from verify_v9 import fingerprint

ROOT = Path(__file__).resolve().parents[1]
B = ROOT / "benchmarks"
E = ROOT / "docs/evidence"
D = E / "rc1"
OLD = E / "v9/final"
ENGINE = "1.0.0rc1"
PANELS = {
    "unseen": (D / "unseen.json", D / "labels.json", D / "unseen-09.json"),
    "extra": (D / "extra.json", D / "extra-labels.json", D / "extra-09.json"),
    "final": (OLD / "unseen.json", OLD / "labels.json", OLD / "unseen-v9.json"),
    "pilot": (E / "v9/unseen.json", E / "v9/labels.json", OLD / "candidate-v9.json"),
    "prior": (E / "v8/unseen.json", E / "v8/labels.json", OLD / "prior-v9.json"),
    "archive": (E / "v8/archive.json", E / "v5/labels.json", OLD / "archive-v9.json"),
}


def panel(name):
    manifest, truth, old = PANELS[name]
    annotations = read(truth)
    if name == "archive":
        # The original 0.5 label pool includes edits that could not be
        # restored to whole-file pairs in the historical 0.8 study.
        valid = {x["id"] for x in read(manifest)}
        annotations = [z for z in annotations["annotations"] if z["id"] in valid]
    labels = {i["id"]: i["label"] for i in annotations}
    items = read(manifest)
    keys = {r["id"] for r in items}
    check(
        len(keys) == len(items) == len(labels) == len(annotations) and set(labels) == keys,
        "row coverage",
    )
    a, b, c = [read(f) for f in (old, D / f"{name}-rc.json", D / f"release-{name}-rc.json")]
    check(a["version"] == "0.9.0" and b["version"] == c["version"] == ENGINE, "versions")
    freeze = read(D / "freeze.json")
    check(
        a["engine"] == freeze["engine9"] and b["engine"] == freeze["engineRC"], "frozen engines"
    )
    check(c["engine"] == fingerprint(ROOT), "release engine")
    check(a["python"] == b["python"] == c["python"], "different Python runtimes")
    for obj in a, b, c:
        check(obj["manifest_sha256"] == sha(manifest), "manifest mismatch")
        check(set(obj["predictions"]) == keys, "missing predictions")
    rows = []
    for x in items:
        k = x["id"]
        check(not {"label", "gold", "weakened", "truth"} & x.keys(), "label in detector input")
        p, q, r = [obj["predictions"][k] for obj in (a, b, c)]
        check(
            p["sha256"] == q["sha256"] == r["sha256"] and len(p["sha256"]) == 2, "source bytes"
        )
        check(
            {key: val for key, val in q.items() if key != "seconds"}
            == {key: val for key, val in r.items() if key != "seconds"},
            "frozen versus release after integration fixes",
        )
        check(type(p["directional"]) is type(r["directional"]) is bool, "invalid verdict")
        check(labels[k] in {"W", "S", "E", "C", "U"}, "label")
        rows.append(
            dict(
                x,
                label=labels[k],
                v7=p["directional"],
                v8=r["directional"],
                partial=p["partial"] or r["partial"],
            )
        )
    return rows


def stats(rows):
    result = score(rows)
    result["v09"] = result.pop("v7")
    result["rc1"] = result.pop("v8")
    return result


def paired(rows):
    return {"summary": stats(rows), "comparison": compare(rows), "interval": interval(rows)}


def locks():
    old = read(D / "lock.json")
    freeze = read(D / "freeze.json")
    check(
        old["protocol_and_engine"] == sha(D / "freeze.json")
        and old["labels"] == sha(D / "labels.json"),
        "label lock",
    )
    check(
        old["utc"] >= freeze["utc"]
        and freeze["dataset"] == sha(D / "unseen.json")
        and freeze["label_protocol"] == sha(D / "protocol.md"),
        "protocol",
    )
    check(freeze["engine9"] == fingerprint(B / "reference09"), "0.9 sources")
    check(freeze["engineRC"] == fingerprint(B / "reference10pre"), "pre-portability sources")
    live = fingerprint(ROOT)
    check(
        live.keys() == freeze["engineRC"].keys()
        and {k for k in live if live[k] != freeze["engineRC"][k]} == {"facts.py", "static.py"},
        "engine changes",
    )
    for f, h in freeze["scripts"].items():
        check(sha(B / f) == h, "frozen collector")
    for p, h in read(D / "extra-lock.json")["sha256"].items():
        check((D / p).resolve().is_relative_to(ROOT) and sha(D / p) == h, "supplement lock")


def runtime():
    results = {}
    originals = {
        r["name"]: r
        for f in ("search", "controls")
        for r in read(B / "field_d" / (f + ".json"))
    }
    for p in sorted((D / "replay").glob("*.json")):
        q = read(p)
        ref = originals[q["case"]]
        check(
            (q["project"], q["base"], q["head"]) == (ref["project"], ref["base"], ref["head"]),
            "runtime source",
        )
        check(q["version"] == ENGINE and q["tested"] == 1, "replay version")
        (x,) = q["results"]
        if q["status"] == "LOSS":
            check(
                x["confirmed"]
                and x["outcome"] == "loss"
                and x["old"] == "killed"
                and x["new"] == "survived",
                "loss",
            )
            check(x["repeat_mutated"] == [x["old_run"], x["new_run"]], "repeat")
            check(x["repeat_clean"] == [q["clean"]["old"], q["clean"]["new"]], "clean repeat")
            check(x["old_witnesses"] and not x["new_witnesses"], "witness")
        comp = x.get("compensation", {})
        if comp.get("status") == "COMPENSATED":
            match = [t for t in comp["attempts"] if t.get("witness") == comp["witness"]]
            check(
                len(match) == 1
                and match[0]["result"] == "confirmed"
                and [r["phase"] for r in match[0]["trace"]]
                == [
                    "probe",
                    "isolated",
                    "expanded_old_1",
                    "expanded_new_1",
                    "expanded_old_2",
                    "expanded_new_2",
                ],
                "independent witness",
            )
        results[p.stem] = {
            "project": q["project"],
            "scope": q["selector"],
            "status": q["status"],
            "reason": q["reason"],
            "compensation": comp.get("status"),
            "witness": comp.get("witness"),
            "rank": comp.get("rank"),
            "clean_passes": [q["clean"][key]["passed"] for key in ("old", "new")],
        }
    check(
        len(results) == 12 and len({r["project"] for r in results.values()}) == 8,
        "runtime panel",
    )
    return results


def stress():
    a, b = [read(D / ("stress-" + k + ".json")) for k in ("09", "rc")]
    check(a["version"] == "0.9.0" and b["version"] == ENGINE, "stress versions")
    out = {}
    for r, s in zip(a["records"], b["records"], strict=True):
        check(r["context"] == s["context"] and r["sha256"] == s["sha256"], "stress file")
        check(set(r["results"]) == set(s["results"]), "stress coverage")
        for k, z in r["results"].items():
            other = s["results"][k]
            check(z["label"] == other["label"], "stress label")
            group = out.setdefault(
                k, {"label": z["label"], "contexts": 0, "flags09": 0, "flagsRC": 0}
            )
            group["contexts"] += 1
            group["flags09"] += int(z["directional"])
            group["flagsRC"] += int(other["directional"])
    check(len(out) == 15 and all(t["contexts"] == 48 for t in out.values()), "stress templates")
    return out


def calculate():
    locks()
    test = {k: panel(k) for k in PANELS}
    primary = test["unseen"]
    older = sum([test[k] for k in ("final", "pilot", "prior", "archive")], [])
    roster = read(D / "projects.json")
    check(not set(read(D / "past.json")) & {k.casefold() for k in roster}, "prior repositories")
    check(
        {x["project"] for x in primary} <= set(roster) and not read(D / "excluded.json"),
        "project mismatch",
    )
    check(not {x["head"] for x in older} & {x["head"] for x in primary}, "prior commits")
    check(
        len({x["head"] for x in primary + test["extra"]}) == len(primary) + len(test["extra"]),
        "overlap",
    )
    check(
        (len(primary), len({r["project"] for r in primary}), len(roster)) == (293, 48, 59),
        "predeclared size",
    )
    seen = {s["input_hash"] for s in older}
    clean = []
    for r in primary:
        if r["input_hash"] not in seen:
            clean.append(r)
            seen.add(r["input_hash"])
    complex_rows = [r for r in primary if r["bucket"] != "deleted"]
    queues = {}
    check(read(D / "queue-rc.json") == read(D / "release-queue-rc.json"), "file queue parity")
    for k in ("09", "rc"):
        f = read(D / f"queue-{k}.json")["files"]
        check(set(f) == {x["id"] for x in primary}, "queue coverage")
        queues[k] = sum(z["directional"] for z in f.values())
    return {
        "primary": paired(primary),
        "nondeletion": paired(complex_rows),
        "deduplicated": stats(clean),
        "isolated": stats([r for r in primary if r["isolated"]]),
        "buckets": {
            k: stats([r for r in primary if r["bucket"] == k])
            for k in sorted({x["bucket"] for x in primary})
        },
        "files_with_directional_signal": queues,
        "commits_examined": sum(r["commits"] for r in roster.values()),
        "candidates": sum(r["candidates"] for r in roster.values()),
        "other": {k: stats(rows) for k, rows in test.items() if k != "unseen"},
        "final_nondeletion": stats([r for r in test["final"] if r["bucket"] != "deleted"]),
        "all_rechecked": sum(len(q) for q in test.values()),
        "runtime": runtime(),
        "stress": stress(),
    }


def speed(filename="speed.json"):
    raw = read(D / filename)
    rows = raw["records"]
    check(len(rows) == 2 * raw["rounds"] and raw["python"][0] == raw["python"][1], "rounds")
    out = {}
    for i, r in enumerate(rows):
        check(
            r["round"] == i // 2 and r["version"] == 9 + ((i % 2) ^ ((i // 2) % 2)),
            "balanced order",
        )
        check((r["coldHits"], r["repeatHits"], r["editHits"]) == (0, 6, 5), "cache hits")
    for metric in ("cold", "repeat", "edit", "cli"):
        out[metric] = {
            str(v): round(median(row[metric] for row in rows if row["version"] == v), 3)
            for v in (9, 10)
        }
    return out


def main():
    result = calculate()
    check(result == read(D / "summary.json"), "summary")
    release = read(D / "release.json")
    check(
        release["version"] == ENGINE
        and release["vsix_sha256"] == read(D / "speed.json")["vsix"][1],
        "candidate",
    )
    for name, h in release["sha256"].items():
        f = (ROOT / name).resolve()
        check(f.is_relative_to(ROOT) and sha(f) == h, name)
    check(
        read(D / "speed-loaded.json")["vsix"] == read(D / "speed.json")["vsix"],
        "loaded timing artifacts",
    )
    speed("speed-loaded.json")
    report = read(D / "editor.json")
    check(
        report["policyReload"]
        and report["engine"] == ENGINE
        and report["extension"] == "0.99.1"
        and report["compensation"] == "COMPENSATED",
        "VS Code",
    )
    actions = read(D / "actions.json")
    check(
        len(actions) == 6 and all(len(x["matrix"]) == 4 for x in actions.values()),
        "Action checks",
    )
    demo = actions["demo"]
    check(
        [demo["baseline"][k] for k in ("new", "known", "ignored")] == [2, 1, 1],
        "baseline integration",
    )
    check([r["returncode"] for r in demo["matrix"]] == [0, 0, 1, 1], "policies")
    check(actions["faker-snapshot"]["rules"] == ["generator_assert"], "real snapshot")
    interop = read(D / "interop.json")
    check(
        interop["sarif"]["scenarios"] == 6
        and len(interop["records"]) == 4
        and len({tuple(x["ids"]) for x in interop["records"]}) == 1
        and all(
            (r["output"]["new"], r["output"]["known"], r["output"]["ignored"])
            == ("2", "1", "1")
            for r in interop["records"]
        ),
        "portable identities",
    )
    life = read(D / "faker-integration.json")
    check(
        life["snapshot_files"] == 66
        and life["initial"]["new"] == 1
        and life["before_fix"]["known"] == 1
        and life["after_fix"]["new"] == 0
        and life["after_fix"]["unmatched"] == 1
        and life["combined"]["new"] == 0
        and life["pr_rules"] == ["generator_consumed"]
        and not life["priority"]
        and life["gate"] == 0,
        "Faker review integration",
    )
    rep = read(D / "faker.json")
    check(
        len(rep["replays"]) == 6 and len(rep["report"]["python"]) == 6,
        "Faker environment coverage",
    )
    for run in rep["replays"]:
        check(len(run["runs"]) == 8, "fault matrix")
        for item in run["runs"]:
            should_fail = item["input"] != "clean" and item["version"] == "patched"
            check(item["result"] == ("3 failed" if should_fail else "3 passed"), "Faker replay")
    log = (D / "tests.txt").read_text(encoding="utf8")
    check(
        "final-codes-0000000" in log
        and "GUEST-EXIT-0" in log
        and len(set(re.findall(r"^tests/(.+?) PASSED +\[", log, re.M))) == 642,
        "Linux suite",
    )
    check(
        log.count("640 passed, 2 skipped") == 2 and "641 passed, 1 skipped" in log,
        "Windows suites",
    )
    print(
        "Release comparison, 1,675 source pairs, controls, runtime traces, Actions, and VSIX verified."
    )
    print(json.dumps({"primary": result["primary"]["summary"], "speed": speed()}))


if __name__ == "__main__":
    main()
