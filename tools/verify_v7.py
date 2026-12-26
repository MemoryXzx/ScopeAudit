"""Reconstruct v0.7 tables from paired raw reports, without executing any project code."""

import hashlib
import json
import re
import statistics
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
F = ROOT / "benchmarks/field_d"
D = ROOT / "docs/evidence/v7"
MATCH = "COMPENSATED"


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(condition, message):
    if not condition:
        raise ValueError(message)


def local_result(r):
    hits = [v for v in r["results"] if v["outcome"] == "loss"]
    check(r["status"] == "LOSS" and len(hits) == 1, r["case"])
    v = hits[0]
    check(
        v["confirmed"]
        and v["old"] == "killed"
        and v["new"] == "survived"
        and v["old_witnesses"]
        and not v["new_witnesses"],
        r["case"] + " differential",
    )
    for side, label in enumerate(("old", "new")):
        for c in (r["clean"][label], v["repeat_clean"][side]):
            check(c["valid"] and c["rc"] == 0 and c["failed"] == 0, "control")
        for m in (v[label + "_run"], v["repeat_mutated"][side]):
            check(
                m["valid"]
                and m["line_hit"]
                and m["target_loaded"]
                and m["rc"] == 1 - side
                and (m["failed"] > 0) == (side == 0),
                "fault",
            )
    return v


def signature(report):
    return {
        v["id"]: [v["outcome"], v["old_witness_digest"], v["new_witness_digest"]]
        for v in report["results"]
    }


def paired(a, b):
    for k in (
        "base",
        "head",
        "case",
        "project",
        "target",
        "operator",
        "sites",
        "python",
        "pytest",
        "selector",
        "plugins",
        "controls_digest",
        "explicit_edit",
        "runs",
        "case_reports",
    ):
        check(a.get(k) == b.get(k), a["case"] + " disagrees on " + k)
    check(signature(a) == signature(b), a["case"] + " different outcomes")


def confirm(c):
    a = c["attempts"][-1]
    w = c["witness"]
    traces = a["trace"]
    check(
        c["module"] == a["path"]
        and a["witness"] == a["candidate"] == w
        and a["result"] == "confirmed"
        and c["rank"] == len(c["attempts"]),
        w,
    )
    check(
        [t["phase"] for t in traces]
        == [
            "probe",
            "isolated",
            "expanded_old_1",
            "expanded_new_1",
            "expanded_old_2",
            "expanded_new_2",
        ],
        "missing paired trace",
    )
    check(
        a["hit_kind"] in {"per_test", "shared_line"} and a["path"] in a["expansion"]["new"], w
    )
    for t in traces:
        u, v = t["normal"], t["mutated"]
        check(
            t["result"] == "killed"
            and u["rc"] == 0
            and v["rc"] == 1
            and u["failed"] == 0
            and v["failed"] > 0
            and all(vv["valid"] and vv["line_hit"] and vv["target_loaded"] for vv in (u, v)),
            w,
        )
        if "old" not in t["phase"]:
            check(w in t["failures"], w + " missing from replay")
    isolated = traces[1]
    check(
        isolated["normal"]["passed"] == 1
        and isolated["mutated"]["failed"] == 1
        and isolated["failures"] == [w],
        "isolated",
    )
    for i in (2, 3):
        for k in ("inventory", "mutation_inventory", "failures"):
            check(traces[i][k] == traces[i + 2][k], "unstable expansion")


def search_result(path, local, mode, budget):
    r = read(path)
    paired(local, r)
    case = r["case"]
    c = local_result(r)["compensation"]
    s = r["search"]
    check(
        r["version"] == "0.7.0"
        and s["budget"] == budget
        and s["order"] == mode
        and r["mode"] == mode
        and s["attempted"] == len(c["attempts"]) <= budget
        and s["confirmed"] == int(c["status"] == MATCH)
        and c["candidate_count"] == s["attempted"] + c["untried"],
        case,
    )
    if c["status"] == MATCH:
        confirm(c)
    for i, a in enumerate(c["attempts"]):
        check(c["ranking"][i]["path"] == a["path"], case + " ranking")
    return {
        "status": c["status"],
        "module": c.get("module"),
        "witness": c.get("witness"),
        "rank": c.get("rank"),
        "pool": c["candidate_count"],
        "tried": s["attempted"],
        "first": next((a["path"] for a in c["attempts"]), None),
        "reasons": c["attempts"][0]["reasons"] if c["attempts"] else [],
        "hit": c["attempts"][-1].get("hit_kind") if c["status"] == MATCH else None,
        "runs": s["runs"],
        "cases": s["case_reports"],
        "seconds": s["elapsed_s"],
        "raw": path.relative_to(ROOT).as_posix(),
    }


def compare_width(path, local):
    r = read(path)
    check(
        r["mode"] == "wider" and r["version"] == "0.7.0" and r["original"] == local["selector"],
        path,
    )
    for k in (
        "case",
        "project",
        "base",
        "head",
        "target",
        "sites",
        "operator",
        "explicit_edit",
        "python",
        "pytest",
        "plugins",
    ):
        check(r.get(k) == local.get(k), str(path) + k)
    info = r["scope_check"]
    valid = (
        info["local_controls_digest"] == local["controls_digest"]
        and len(info["sides"]) == 2
        and all(
            s["valid"]
            and s["same_results"]
            and s["relative_order"]
            and s["added"] > 0
            and not s["lost"]
            and s["passing_added"] > 0
            for s in info["sides"]
        )
    )
    if r["status"] == "LOSS":
        z = local_result(r)
        prev = local_result(local)
        valid = (
            valid
            and z["id"] == prev["id"]
            and z["old_witness_digest"] == prev["old_witness_digest"]
        )
    return {
        "raw": path.relative_to(ROOT).as_posix(),
        "status": r["status"],
        "valid_superset": valid,
        "retained": valid and r["status"] == "LOSS",
        "selector": r["selector"],
        "added": [v["passing_added"] for v in info["sides"]],
        "detail": r["counts"] or {"reason": r["reason"]},
    }


def ci(x, witnesses):
    r = read(F / "actions" / (x["name"] + ".json"))
    a, run = r["review"], r["matrix"][0]
    for k in ("base", "head"):
        check(a[k] == x[k], x["name"] + " static pair")
    check(
        run["policy"] == "never"
        and run["returncode"] == 0
        and a["plugin_version"] == "0.7.0"
        and run["outputs"]["status"] == a["status"]
        and a["status"] in r["summary"]
        and int(run["outputs"]["findings"]) == len(a["signals"]),
        x["name"] + " command files",
    )
    # pytest can root nodeids at tests/. Only use an unambiguous suffix among
    # the given selectors, and compare the original identity for moved tests.
    old = set()
    for value in witnesses:
        file, sep, fn = value.partition("[")[0].partition("::")
        dirs = {
            v.partition("::")[0]
            for v in x["tests"]
            if v.partition("::")[0].endswith("/" + file)
        }
        if len(dirs) == 1:
            file = next(iter(dirs))
        old.add(file + sep + fn)
    hits = []
    for signal in a["findings"]:
        name = signal.get("previous_test") or signal["test"]
        file = signal.get("previous_path") or signal["path"]
        if file + "::" + str(name) in old:
            hits.append(signal["rule"])
    return {
        "status": a["status"],
        "signals": len(a["signals"]),
        "moves": a["matched_moves"],
        "match": "review" if set(hits) - {"test_moved"} else "move" if hits else "none",
    }


def local_scope(x):
    if not any("::" in t for t in x["tests"]):
        return "module" if all(t.endswith(".py") for t in x["tests"]) else "directory"
    if all(t.count("::") == 1 and t.split("::")[1][0].isupper() for t in x["tests"]):
        return "class"
    return "selected"


def joint():
    old = {v["head"]: v for v in read(D.parent / "v6/cases.json") if v["status"] == "LOSS"}
    core = [x for part in ("legacy", "cases", "additional") for x in read(F / (part + ".json"))]
    lanes = {
        x["name"]: (src, x)
        for part, src in [("search", "retest"), ("remainder", "wide"), ("followup", "followup")]
        for x in read(F / (part + ".json"))
    }
    baseline = {x["name"]: x["baseline"] for x in read(F / "names.json")}
    n = len(core)
    check(
        n == len({x["head"] for x in core}) == len(lanes) == len(baseline) == 59,
        "unique commits",
    )
    check(
        len(old) == 15 and set(old) == {v["head"] for v in read(F / "legacy.json")}, "ancestry"
    )
    result = []
    for x in core:
        name = x["name"]
        q = read(F / "results" / (name + ".v6.json"))
        r = read(F / "results" / (name + ".local.json"))
        check(
            r["version"] == "0.7.0"
            and q["version"] == "0.6.0"
            and r["mode"] == "local"
            and q["mode"] == "v6",
            name,
        )
        check(
            r["selector"] == x["tests"]
            and x["head"] == r["head"]
            and x["base"] == r["base"]
            and x["project"] == r["project"]
            and r["case"] == name,
            name,
        )
        fault = x.get("edit", x)
        check(
            fault["target"] == r["target"]
            and [fault["site"]] == r["sites"]
            and fault["operator"] == r["operator"],
            name,
        )
        if x.get("edit"):
            check(r["explicit_edit"]["source_sha256"] == fault["source_sha256"], name)
        paired(q, r)
        local_result(q)
        m = local_result(r)
        src, z = lanes[name]
        check(x["head"] == z["head"], name)
        row = {
            "name": name,
            "project": r["project"],
            "head": x["head"],
            "base": x["base"],
            "link": x["link"],
            "legacy": x["head"] in old,
            "set": z["set"],
            "target": r["target"],
            "site": m["line"],
            "tests": x["tests"],
            "scope": local_scope(x),
            "environment": x["environment"],
            "note": x.get("note") or old[x["head"]]["reason"],
            "witnesses": m["old_witnesses"],
            "passed": [r["clean"][t]["passed"] for t in ("old", "new")],
            "local_seconds": [q["wall_s"], r["wall_s"]],
            "runs": r["runs"],
            "case_reports": r["case_reports"],
            "ci": ci(x, m["old_witnesses"]),
        }
        for mode in ("ranked", "path"):
            file = name + "." + mode + ".json"
            folder = F / "search-results"
            row[mode] = search_result(folder / src / file, r, mode, 1)
            if src == "retest":
                other = search_result(folder / "search" / file, r, mode, 1)
                for k in ["first", "status", "module", "witness", "pool", "hit"]:
                    check(row[mode][k] == other[k], name + " search replication")
                for d in ("search", "retest"):
                    paired(r, read(folder / d / (name + ".v6.json")))
        top = row["ranked"]
        b = baseline[name]
        check(b["pool"] == row["path"]["pool"] == top["pool"], name + " pool")
        choice = next(
            (row[key] for key in ("path", "ranked") if row[key]["first"] == b["first"]), None
        )
        if choice is None:
            choice = search_result(folder / "byname" / (name + ".ranked.json"), r, "ranked", 1)
        check(choice["first"] == b["first"], name + " name baseline")
        row["by_name"] = {
            "first": choice["first"],
            "success": choice["status"] == MATCH,
            "matching_modules": b["matching_modules"],
            "raw": choice["raw"],
        }
        if top["status"] != MATCH and top["pool"] > top["tried"]:
            last = search_result(folder / "expanded" / (name + ".ranked.json"), r, "ranked", 3)
            check(
                last["pool"] == top["pool"] and last["first"] == top["first"],
                name + " larger budget",
            )
            row["three"] = last
        else:
            row["three"] = top
        widths = []
        for d in ("widened", "related"):
            path = F / "expansion" / d / (name + ".json")
            if path.exists():
                widths.append(compare_width(path, r))
        row["widths"] = widths
        witness = next(
            (v for v in (top, row["path"], row["three"], choice) if v["status"] == MATCH), None
        )
        if witness is not None:
            row["verdict"] = "compensated"
            row["evidence"] = witness
        elif top["pool"] == 0:
            row["verdict"] = "no_candidate"
        else:
            check(widths, name + " requires a wider replay")
            row["verdict"] = "inconclusive"
            for i, width in enumerate(widths):
                if width["retained"]:
                    row["verdict"] = "wider_loss" if i == 0 else "related_loss"
                    row["evidence"] = width
                    break
        result.append(row)
    return result


def direct_checks(rows):
    calls, reports = 0, 0
    for x in rows:
        name = x["name"]
        r = read(F / "direct" / (name + ".json"))
        local = read(F / "results" / (name + ".local.json"))
        expected = next(z for z in local["results"] if z["outcome"] == "loss")
        check(
            r["case"] == name
            and r["base"] == x["base"]
            and r["head"] == x["head"]
            and r["verdict"] == x["verdict"]
            and r["status"] == "MATCH"
            and r["python"] == local["python"],
            name,
        )
        if x["verdict"] == "compensated":
            w = x["evidence"]["witness"]
            check(
                set(r["runs"]) == {"witness"}
                and r["witness"] == w
                and r["tests"] == [x["evidence"]["module"] + "::" + w.split("::", 1)[1]],
                name,
            )
        else:
            ref = read(ROOT / x["evidence"]["raw"]) if "evidence" in x else local
            check(set(r["runs"]) == {"old", "new"} and r["tests"] == ref["selector"], name)
        pairs = set()
        for side, (a, b) in r["runs"].items():
            pairs.add((a["source"], b["source"]))
            calls += 2
            reports += a["count"] + b["count"]
            check(
                a["source"] != b["source"]
                and a["inventory"] == b["inventory"]
                and a["skip_digest"] == b["skip_digest"]
                and not a["failed"]
                and a["rc"] == 0,
                name,
            )
            if local.get("explicit_edit"):
                check(a["source"] == local["explicit_edit"]["source_sha256"], name)
            for obs in (a, b):
                check(
                    obs["valid"]
                    and not obs["invalid"]
                    and obs["target_loaded"]
                    and obs["rc"] == int(bool(obs["failed"]))
                    and obs["count"] == obs["passed"] + obs["skipped"] + len(obs["failed"])
                    and obs["pytest"] == local["pytest"],
                    name + " direct control",
                )
            if side == "witness":
                check(a["count"] == a["passed"] == 1 and b["failed"] == [r["witness"]], name)
            else:
                check(all(a[k] == ref["clean"][side][k] for k in ("passed", "skipped")), name)
                if side == "old":
                    digest = hashlib.sha256(
                        json.dumps(b["failed"], separators=(",", ":")).encode()
                    ).hexdigest()
                    check(
                        digest == r["expected_old_digest"] == expected["old_witness_digest"]
                        and len(b["failed"]) == expected["old_run"]["failed"],
                        name + " full failures",
                    )
                else:
                    check(not b["failed"], name)
        check(len(pairs) == 1, name + " product parity")
    return {"cases": len(rows), "calls": calls, "reports": reports}


def control_checks():
    outcomes = Counter()
    for x in read(F / "controls.json"):
        name = x["name"]
        a, b = [
            read(F / "controls" / (name + "." + mode + ".json")) for mode in ("v6", "ranked")
        ]
        check(
            a["version"] == "0.6.0"
            and b["version"] == "0.7.0"
            and a["status"] == b["status"] == x["expected"] != "LOSS"
            and b["search"]["runs"]
            == b["search"]["confirmed"]
            == b["search"]["attempted"]
            == 0,
            name,
        )
        for key in (
            "base",
            "head",
            "case",
            "project",
            "selector",
            "operator",
            "sites",
            "python",
            "pytest",
            "explicit_edit",
        ):
            check(a[key] == b[key], key)
        if x["expected"] == "NO_LOSS_OBSERVED":
            paired(a, b)
        outcomes[x["expected"]] += 1
    check(outcomes == {"NO_LOSS_OBSERVED": 6, "INCONCLUSIVE": 8}, "control totals")
    return dict(outcomes)


def metrics(rows):
    def study(group):
        return {
            "n": len(group),
            "eligible": sum(t["ranked"]["pool"] > 0 for t in group),
            "projects": len({t["project"] for t in group}),
            "ranked": sum(t["ranked"]["status"] == MATCH for t in group),
            "path": sum(t["path"]["status"] == MATCH for t in group),
            "by_name": sum(t["by_name"]["success"] for t in group),
            "three": sum(t["three"]["status"] == MATCH for t in group),
            "width": dict(Counter(t["verdict"] for t in group)),
        }

    def cost(key):
        return {
            "outcomes": dict(Counter(x[key]["status"] for x in rows)),
            "runs": sum(x[key]["runs"] for x in rows),
            "attempted": sum(x[key]["tried"] for x in rows),
            "reports": sum(x[key]["cases"] for x in rows),
            "seconds": round(sum(x[key]["seconds"] for x in rows), 4),
            "median": round(statistics.median(x[key]["seconds"] for x in rows), 4),
        }

    def counts(v):
        return dict(Counter(v))

    scopes = counts(r["scope"] for r in rows)
    winners = [r["ranked"] for r in rows if r["ranked"]["status"] == MATCH]
    return {
        "all": study(rows),
        "direct": direct_checks(rows),
        "controls": control_checks(),
        "previous": study([v for v in rows if v["legacy"]]),
        "new": study([v for v in rows if not v["legacy"]]),
        "sets": {
            k: study([v for v in rows if v["set"] == k])
            for k in sorted({r["set"] for r in rows})
        },
        "scope": scopes,
        "ci": counts(r["ci"]["status"] for r in rows),
        "location": counts(r["ci"]["match"] for r in rows),
        "ci_and_search": counts(
            r["ci"]["match"] for r in rows if r["three"]["status"] == MATCH
        ),
        "old_name_overlap": sum("same_test_name" in w["reasons"] for w in winners),
        "body_overlap": sum("same_test_body" in w["reasons"] for w in winners),
        "hit_kind": counts(w["hit"] for w in winners),
        "ranked_only_vs_name": sum(
            x["ranked"]["status"] == MATCH and not x["by_name"]["success"] for x in rows
        ),
        "name_only": sum(
            x["ranked"]["status"] != MATCH and x["by_name"]["success"] for x in rows
        ),
        "local": {
            "runs": sum(r["runs"] for r in rows),
            "case_reports": sum(r["case_reports"] for r in rows),
            "wall_seconds": [
                round(sum(r["local_seconds"][i] for r in rows), 4) for i in (0, 1)
            ],
            "median_seconds": [
                round(statistics.median(r["local_seconds"][i] for r in rows), 4) for i in (0, 1)
            ],
        },
        "search_costs": {k: cost(k) for k in ("ranked", "path", "three")},
        "widened": {
            kind: counts(
                read(f)["status"] for f in sorted((F / "expansion" / kind).glob("*.json"))
            )
            for kind in ("modules", "widened", "related")
        },
        "exploration": counts(x["status"] for x in read(D / "exploration.json")),
    }


def check_packaging():
    release = read(D / "release.json")
    check(release["version"] == "0.7.0", "v0.7 release")
    for f, checksum in release["sha256"].items():
        path = (ROOT / f).resolve()
        # Read archived 0.7 files when the live 0.8 tree supersedes them.
        archive = ROOT / "benchmarks/reference07"
        frozen = (
            archive / f if f.startswith("src/scopeaudit/") else archive / "saved" / (f + ".txt")
        )
        if frozen.is_file():
            path = frozen.resolve()
        check(path.is_relative_to(ROOT) and sha(path) == checksum, f)
    editor = read(D / "editor.json")
    host = editor["host"]
    check(
        "scopeaudit-local.scopeaudit@0.7.0" in editor["installation"]["installed"]
        and editor["installation"]["matching_scripts"] > 25
        and host["extension"] == "0.7.0"
        and host["local"] == "LOSS"
        and host["compensation"] == MATCH
        and host["cleared"]
        and all(host[k] == "REVIEW" for k in ("workspaceReview", "staged", "branch")),
        "editor host",
    )
    matrix = read(D / "policy-check.json")
    check(
        {p["policy"]: p["returncode"] for p in matrix}
        == {"never": 0, "high": 1, "directional": 1, "review": 1},
        "CI policy",
    )
    log = (D / "tests.txt").read_text(encoding="utf8")
    check(
        len(set(re.findall(r"^tests/(.+?) PASSED +\[", log, re.M))) == 404
        and "final-codes-0000000" in log
        and "GUEST-EXIT-0" in log
        and log.count("402 passed, 2 skipped") == 2
        and "403 passed, 1 skipped" in log,
        "matrix",
    )


def main():
    check_packaging()
    rows = joint()
    aggregate = metrics(rows)
    check(rows == read(D / "cases.json"), "case index")
    check(aggregate == read(D / "statistics.json"), "statistics")
    check(len({x["project"] for x in rows}) == 29, "projects")
    check(
        {x["head"] for x in rows if not x["legacy"]}
        == {x["head"] for x in read(D / "exploration.json") if x["status"] == "LOSS"},
        "field D screening",
    )
    print("v0.7 paired evidence, scope changes, CI reports, editor and test matrix verified.")
    print(json.dumps(aggregate["all"], sort_keys=True))


if __name__ == "__main__":
    main()
