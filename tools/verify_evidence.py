"""Offline consistency checks. Does not import the detector, execute projects or use the network."""

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs" / "evidence"


def read(name):
    return json.loads((DATA / (name + ".json")).read_bytes())


def require(condition, description):
    if not condition:
        raise ValueError(description)


def verify_code():
    manifest = read("manifest")
    src = ROOT / "src" / "scopeaudit"
    historical = ROOT / "benchmarks/reference07/src/scopeaudit"
    for name, expected in manifest["classifier_files_sha256"].items():
        require(hashlib.sha256((historical / name).read_bytes()).hexdigest() == expected, name)
    wheels = ROOT / "wheelhouse"
    if not wheels.is_dir():
        print("Source checkout only. No wheels to check.")
        return
    for line in (wheels / "SHA256SUMS.txt").read_text(encoding="ascii").splitlines():
        sha, name = line.split()
        require(name == Path(name).name, "invalid wheel name")
        require(hashlib.sha256((wheels / name).read_bytes()).hexdigest() == sha, name)
    (plugin,) = wheels.glob("pytest_scopeaudit-*.whl")
    require(
        hashlib.sha256(plugin.read_bytes()).hexdigest() == read("rc1/release")["wheel_sha256"],
        "release digest",
    )
    with ZipFile(plugin) as z:
        require(z.testzip() is None, "wheel archive")
        for file in src.iterdir():
            if file.suffix in (".py", ".html", ".json"):
                require(z.read("scopeaudit/" + file.name) == file.read_bytes(), file.name)
    print("Wheel contents, dependencies and detector files verified.")


def verify_score(label):
    path = ROOT / "src/scopeaudit/corpus.json" if label == "core" else DATA / "transfer.json"
    data = json.loads(path.read_bytes())
    runs = read(label + "-scores")
    require(
        runs["dataset_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest(),
        label + " dataset hash",
    )
    rows = {c["id"]: c for c in data["cases"]}
    legacy = read(label + "-v02")
    blind = {r["id"]: r for r in read(label + "-unlabeled")["cases"]}
    n = {"core": 80, "transfer": 280}[label]
    require(
        len(data["cases"])
        == len(rows)
        == len(runs["results"])
        == len(blind)
        == len(legacy)
        == n,
        label + " counts",
    )
    require(set(rows) == {r["id"] for r in runs["results"]}, label + " ids")
    for r in runs["results"]:
        c = rows[r["id"]]
        a, b = set(c["old_accept"]), set(c["new_accept"])
        require(
            bool(a & b) and (a | b) <= set(range(len(data["domains"][c["family"]]))),
            "observation index",
        )
        require(
            bool(b - a) == c["loss"] == r["loss"] and sorted(b - a) == c["lost_witnesses"],
            c["id"],
        )
        opaque = hashlib.sha256(("scopeaudit-blind-v1:" + r["id"]).encode()).hexdigest()[:24]
        require(
            blind[opaque] == {"id": opaque, "before": c["before"], "after": c["after"]},
            "blind content",
        )
        require(legacy[opaque] == r["predictions"]["external"], "legacy score")
    for method, score in runs["scores"].items():
        ct = Counter((c["loss"], c["predictions"][method]) for c in runs["results"])
        tp, fp, tn, fn = ct[True, True], ct[False, True], ct[False, False], ct[True, False]
        require(
            [tp, fp, tn, fn] == [score[k] for k in ("tp", "fp", "tn", "fn")],
            method + " confusion matrix",
        )
        for key, num, den in (
            ("precision", tp, tp + fp),
            ("recall", tp, tp + fn),
            ("f1", 2 * tp, 2 * tp + fp + fn),
        ):
            require(score[key] == (round(num / den, 6) if den else None), method + key)
    print(label, n, "reference labels, legacy mappings and confusion matrices verified.")


def verify_runs():
    series = read("sequence")
    expected = {"cold": (10, 10), "next": (17, 20), "repeat": (4, 10)}
    require(
        len(series) == 7 and sum(i["result"]["tested"] for i in series) == 11, "series size"
    )
    for kind, pair in expected.items():
        items = [r["result"] for r in series if r["kind"] == kind]
        require(
            (sum(r["runs"] for r in items), sum(r["audit"]["full_runs"] for r in items))
            == pair,
            kind + " counts",
        )
    for i in series + [{"result": read("impact-more")}, {"result": read("impact-idna")}]:
        d = i["result"]
        a = d["audit"]
        require(
            a["state"] == "MATCH" and not a["differences"] and not a["different_controls"],
            "agreement",
        )
        require(
            a["full_outcomes"] == {m["id"]: m["outcome"] for m in d["results"]},
            "per-mutant match",
        )
        require(d["runs"] + a["full_runs"] == a["combined_runs"], "total runs")
        for m in d["results"]:
            if m["outcome"] in {"loss", "gain"}:
                require(m["confirmed"] and m["sources"] == ["full", "full"], "fresh pair")
                require(m["repeat_mutated"] == [m["old_run"], m["new_run"]], "repeated pair")
    ctrl = read("order")
    require(
        ctrl["direct"]["audit"]["state"] == "MISMATCH"
        and ctrl["direct"]["status"] == "INCONCLUSIVE",
        "order control",
    )
    require(
        ctrl["prefix"]["status"] == "LOSS" and ctrl["prefix"]["audit"]["state"] == "MATCH",
        "prefix control",
    )
    changes = sum(read("history").values(), [])
    require(
        len({x["head"] for x in changes}) == 80
        and sum(x["status"] == "REVIEW" for x in changes) == 29,
        "Git cohort",
    )
    projects = read("projects")
    require(
        len(projects) == 5
        and sum(x["full"]["selected"] for x in projects) == 1224
        and all(x["matching_junit"] and x["inventory_reconciled"] for x in projects),
        "project controls",
    )
    require(read("more-local")["local_checks"][0]["example"] == 14, "conditional witness")
    logs = (DATA / "test-runs.txt").read_text(encoding="utf8")
    cases = re.findall(r"^tests/([^\n]+?) PASSED +\[", logs, re.M)
    require(
        len(set(cases)) == 253
        and "252 passed, 1 skipped" in logs
        and logs.count("251 passed, 2 skipped") == 2,
        "test coverage",
    )
    print("Mutation records, failure control, source history and test matrix verified.")


if __name__ == "__main__":
    verify_code()
    verify_score("core")
    verify_score("transfer")
    verify_runs()
    from verify_graph import main as graph_checks

    graph_checks()
    from verify_v5 import main as field_checks

    field_checks()
    from verify_v6 import main as checks6

    checks6()
    from verify_v7 import main as checks7

    checks7()
    from verify_v8 import main as checks8

    checks8()
    from verify_v9 import main as checks9

    checks9()
    from verify_rc import main as check_rc

    check_rc()
    print("Consistency checks passed. No external projects were executed.")
