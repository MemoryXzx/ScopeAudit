"""Cross-check a subset of outcomes with a separate direct pytest driver.

Independent from the ScopeAudit package, but shares fault definitions, selectors,
environments and Git revisions with the study. Only run on trusted code.
"""

import argparse
import hashlib
import importlib.metadata
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "field_b"))
from replay import git, tree  # noqa: E402 - trusted sibling script


def read(path):
    return json.loads(path.read_bytes())


def digest(data):
    return hashlib.sha256(data).hexdigest()


def materialize(repo, items):
    ids = sorted(set(items.values()))
    stream = io.BytesIO(git(repo, "cat-file", "--batch", payload=b"\n".join(ids) + b"\n"))
    cache = {}
    for oid in ids:
        key, kind, size = stream.readline().split()
        if key != oid or kind != b"blob":
            raise ValueError("bad tree")
        cache[oid] = stream.read(int(size))
        if stream.read(1) != b"\n":
            raise ValueError("truncated source")
    return {k: cache[v] for k, v in items.items()}


def test_file(name):
    p = PurePosixPath(name)
    return bool(set(p.parts[:-1]) & {"test", "tests", "testing"}) or (
        p.suffix == ".py"
        and (
            p.name in ("conftest.py", "test.py")
            or p.name.startswith("test_")
            or p.name.endswith("_test.py")
        )
    )


def source_views(repo, x):
    a, b = tree(repo, x["base"]), tree(repo, x["head"])
    before = {k: v for k, v in b.items() if not test_file(k)}
    before.update({k: v for k, v in a.items() if test_file(k)})
    old, new = materialize(repo, before), materialize(repo, b)
    if x.get("zoneinfo_data"):
        name = "dateutil/zoneinfo/dateutil-zoneinfo.tar.gz"
        data = importlib.metadata.distribution("python-dateutil").locate_file(name).read_bytes()
        if digest(data) != x["zoneinfo_data"]:
            raise ValueError("zoneinfo version")
        old["src/" + name] = new["src/" + name] = data
    edit = x.get("edit", x)
    content = new[edit["target"]]
    if "edit" in x:
        u, v = edit["before"], edit["after"]
        if digest(content) != edit["source_sha256"]:
            raise ValueError("source digest")
    elif x["name"] == "parameter-exit":
        u, v = "standalone_mode", "not (standalone_mode)"
    elif x["name"] == "guid-limits":
        u, v = "size < 20", "size <= 20"
    else:
        raise ValueError("unsupported standard mutation")
    parts = content.split(b"\n", edit["site"] - 1)
    start = parts[-1]
    if (
        not start.partition(b"\n")[0].count(u.partition("\n")[0].encode()) == 1
        or u.encode() not in start
    ):
        raise ValueError("ambiguous mutation")
    parts[-1] = start.replace(u.encode(), v.encode(), 1)
    fault = b"\n".join(parts)
    compile(fault, edit["target"], "exec", dont_inherit=True)
    return old, new, fault


def invoke(files, cfg, timeout):
    with tempfile.TemporaryDirectory(prefix="direct-") as tmp:
        root = Path(tmp) / "project"
        root.mkdir()
        for name, data in files.items():
            path = root / name
            if not path.resolve().is_relative_to(root.resolve()):
                raise ValueError("invalid Git path")
            path.parent.mkdir(exist_ok=True, parents=True)
            with path.open("xb") as f:
                f.write(data)
        outfile = Path(tmp) / "observations.json"
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in {
                "PATH",
                "SYSTEMROOT",
                "WINDIR",
                "SYSTEMDRIVE",
                "COMSPEC",
                "PATHEXT",
                "LANG",
                "LC_ALL",
                "TZ",
            }
        }
        env.update(
            dict.fromkeys(
                (
                    "TEMP",
                    "TMP",
                    "TMPDIR",
                    "HOME",
                    "APPDATA",
                    "LOCALAPPDATA",
                    "USERPROFILE",
                    "XDG_CACHE_HOME",
                ),
                tmp,
            )
        )
        env.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", NO_COLOR="1")
        p = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", str(HERE / "direct_child.py")],
            cwd=root,
            env=env,
            input=json.dumps(dict(cfg, result=str(outfile))).encode(),
            capture_output=True,
            timeout=timeout,
        )
        if p.returncode or not outfile.exists():
            raise RuntimeError(p.stderr.decode("utf8", "replace")[-560:])
        obs = read(outfile)
        if obs["source"] != digest(files[cfg["target"]]):
            raise ValueError("source changed")
        return obs


def check(result):
    for k, pair in result["runs"].items():
        control, bad = pair
        if not (
            control["valid"]
            and bad["valid"]
            and control["rc"] == 0
            and control["source"] != bad["source"]
            and control["inventory"] == bad["inventory"]
            and control["skip_digest"] == bad["skip_digest"]
        ):
            return "INCONCLUSIVE"
        if k == "witness":
            if control["passed"] != 1 or bad["failed"] != [result["witness"]]:
                return "DIFFERENT"
        elif k == "old":
            if (
                digest(
                    json.dumps(bad["failed"], sort_keys=True, separators=(",", ":")).encode()
                )
                != result["expected_old_digest"]
            ):
                return "DIFFERENT"
        elif bad["failed"]:
            return "DIFFERENT"
    return "MATCH"


def runone(repo, x, row):
    old, new, fault = source_views(repo, x)
    case = row["name"]
    target = row["target"]
    result = {
        "case": case,
        "base": x["base"],
        "head": x["head"],
        "verdict": row["verdict"],
        "python": sys.version.split()[0],
        "runs": {},
    }
    if row["verdict"] == "compensated":
        v = row["evidence"]
        result["witness"] = v["witness"]
        tests = [v["module"] + "::" + v["witness"].split("::", 1)[1]]
        sides = [("witness", new)]
    else:
        tests = row["evidence"]["selector"] if "evidence" in row else x["tests"]
        record = read(HERE / "results" / (case + ".local.json"))
        (loss,) = [entry for entry in record["results"] if entry["outcome"] == "loss"]
        result["expected_old_digest"] = loss["old_witness_digest"]
        sides = [("old", old), ("new", new)]
    result["tests"] = tests
    for k, clean in sides:
        cfg = {"target": target, "plugins": x.get("plugins", []), "tests": tests}
        result["runs"][k] = [
            invoke(files, cfg, x.get("timeout", 240))
            for files in (clean, {**clean, target: fault})
        ]
    result["status"] = check(result)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repos", type=Path, nargs="+")
    p.add_argument("--case", required=True)
    p.add_argument("--trust", action="store_true")
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    if not a.trust:
        p.error("review the sources, tests, selectors, edits and dependencies before --trust")
    row = next(
        v for v in read(HERE.parents[1] / "docs/evidence/v7/cases.json") if v["name"] == a.case
    )
    x = next(
        val
        for part in ("legacy", "cases", "additional")
        for val in read(HERE / (part + ".json"))
        if val["name"] == a.case
    )
    if not a.case.replace("-", "").isalnum() or row["head"] != x["head"]:
        raise ValueError("wrong case")
    repo = next(d / x["project"] for d in a.repos if (d / x["project"] / ".git").is_dir())
    a.out.mkdir(parents=True, exist_ok=True)
    dest = a.out / (a.case + ".json")
    if dest.exists():
        raise FileExistsError(dest)
    r = runone(repo, x, row)
    with dest.open("x", encoding="utf8") as f:
        json.dump(r, f, indent=2)
    print(a.case, r["status"], flush=True)


if __name__ == "__main__":
    main()
