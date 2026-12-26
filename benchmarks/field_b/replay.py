"""Replay audited historical test-only commits at fixed product source."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
CASES = json.loads((HERE / "cases.json").read_bytes())
TEST_DIRS = {"tests", "test", "testing"}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def git(repo, *args, payload=None):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1")
    return subprocess.check_output(
        ["git", "-c", "core.fsmonitor=false", *args],
        cwd=repo,
        input=payload,
        env=env,
        timeout=60,
    )


def tree(repo, rev):
    paths = {}
    for row in git(repo, "ls-tree", "-r", "-z", rev).split(b"\0"):
        if not row:
            continue
        meta, f = row.split(b"\t", 1)
        mode, kind, oid = meta.split()
        key = f.decode()
        p = PurePosixPath(key)
        if (
            p.is_absolute()
            or key != p.as_posix()
            or ".." in p.parts
            or "\\" in key
            or ":" in key
            or any(k.casefold() == ".git" for k in p.parts)
            or kind != b"blob"
            or mode not in (b"100644", b"100755")
        ):
            raise ValueError("unexpected source type")
        paths[key] = oid
    return paths


def load(repo, revision, base):
    import io

    old, new = tree(repo, base), tree(repo, revision)
    changes = [f for f in old.keys() | new.keys() if old.get(f) != new.get(f)]
    if not changes or not all(PurePosixPath(f).parts[0] in TEST_DIRS for f in changes):
        raise ValueError("not a test-only edit")
    ids = sorted(set(old.values()) | set(new.values()))
    stream = io.BytesIO(git(repo, "cat-file", "--batch", payload=b"\n".join(ids) + b"\n"))
    data = {}
    for oid in ids:
        k, t, n = stream.readline().split()
        if k != oid or t != b"blob":
            raise ValueError("missing source")
        data[k] = stream.read(int(n))
        if stream.read(1) != b"\n":
            raise ValueError("truncated source")
    return [{k: data[v] for k, v in rows.items()} for rows in [old, new]], sorted(changes)


def run(files, cfg, trace=False):
    with tempfile.TemporaryDirectory(prefix="historical-") as tmp:
        parent = Path(tmp)
        root = parent / "project"
        root.mkdir()
        for f, data in files.items():
            p = root / f
            p.parent.mkdir(exist_ok=True, parents=True)
            with p.open("xb") as h:
                h.write(data)
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in {
                "PATH",
                "SYSTEMROOT",
                "WINDIR",
                "COMSPEC",
                "SYSTEMDRIVE",
                "PATHEXT",
                "LANG",
                "LC_ALL",
            }
        }
        env.update(
            {
                k: str(parent)
                for k in (
                    "HOME",
                    "TMP",
                    "TEMP",
                    "TMPDIR",
                    "APPDATA",
                    "LOCALAPPDATA",
                    "USERPROFILE",
                )
            }
        )
        env.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", NO_COLOR="1")
        out = parent / "result.json"
        p = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", str(HERE / "child.py")],
            input=json.dumps({**cfg, "out": str(out)}).encode(),
            cwd=root,
            capture_output=True,
            check=False,
            timeout=120,
            env=env,
        )
        if trace or p.returncode:
            print((p.stdout + p.stderr).decode("utf8", "replace")[-1700:])
        if p.returncode or not out.exists():
            raise RuntimeError("probe failed")
        result = json.loads(out.read_bytes())
        if result["source_hash"] != digest(files[cfg["file"]]):
            raise ValueError("unexpected source change")
        return result


def replay(repo, name, case, pilot):
    head = case["head"]
    if not re.fullmatch("[0-9a-f]{40}", head):
        raise ValueError("invalid hash")
    base = git(repo, "rev-parse", head + "^").decode().strip()
    (old, new), changed = load(repo, head, base)
    if name == "dateutil":
        import importlib.metadata

        dep = importlib.metadata.distribution("python-dateutil")
        archive = "dateutil/zoneinfo/dateutil-zoneinfo.tar.gz"
        data = dep.locate_file(archive).read_bytes()
        case = {
            **case,
            "extra_data": {
                "file": "src/" + archive,
                "sha256": digest(data),
                "from": "python-dateutil==" + dep.version,
            },
        }
        old["src/" + archive] = new["src/" + archive] = data
    target = case["file"]
    src = old[target]
    a, b = case["before"].encode(), case["after"].encode()
    if src != new[target] or src.count(a) != 1:
        raise ValueError("edit anchor")
    line = src[: src.index(a)].count(b"\n") + 1
    mutated = src.replace(a, b)
    compile(mutated, target, "exec", dont_inherit=True)
    manifest = {
        **case,
        "project": name,
        "base": base,
        "line": line,
        "changed": changed,
        "platform": sys.platform,
        "python": sys.version.split()[0],
        "identity": digest(src),
        "mutated": digest(mutated),
    }
    records = []
    for n in range(1 if pilot else 2):
        row = {}
        for label, files in [("old", old), ("new", new)]:
            for tag, image in [("normal", src), ("mutant", mutated)]:
                item = run({**files, target: image}, manifest, False)
                row[label + "_" + tag] = item
                print(
                    name,
                    n,
                    label,
                    tag,
                    item["passed"],
                    len(item["skipped"]),
                    item["failed"][:3],
                    item["invalid"][:2],
                    len(item["executed_at"]),
                    flush=True,
                )
                if tag == "normal" and (not item["valid"] or item["rc"]):
                    if pilot:
                        run(files, manifest, True)
                    raise ValueError("clean failure")
        records.append(row)
    if pilot:
        return {**manifest, "records": records}
    verdict = classify(records)
    return {**manifest, "records": records, "verdict": verdict}


def classify(records):
    if len(records) != 2 or records[0] != records[1]:
        return "UNSTABLE"
    x = records[0]
    for side in ("old", "new"):
        clean = x[side + "_normal"]
        edited = x[side + "_mutant"]
        if (
            not clean["valid"]
            or clean["rc"]
            or clean["passed"] == 0
            or not edited["valid"]
            or not clean["loaded"]
            or not edited["loaded"]
            or clean["inventory"] != edited["inventory"]
            or clean["skipped"] != edited["skipped"]
        ):
            return "INVALID"
    if any(not r["executed_at"] for r in x.values()):
        return "UNCOVERED"
    fail_old = x["old_mutant"]["failed"]
    fail_new = x["new_mutant"]["failed"]
    if fail_old and not fail_new:
        return "LOSS"
    if not fail_old and fail_new:
        return "GAIN"
    if fail_old:
        return "BOTH_KILLED"
    return "BOTH_SURVIVED"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repos", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--case", action="append", choices=list(CASES))
    p.add_argument("--trust", action="store_true")
    p.add_argument("--pilot", action="store_true")
    args = p.parse_args()
    if not args.trust:
        p.error("Review the upstream code before --trust")
    args.out.mkdir(exist_ok=True, parents=True)
    for n in args.case or CASES:
        try:
            r = replay(args.repos / CASES[n].get("repo", n), n, CASES[n], args.pilot)
        except Exception as e:
            if not args.pilot:
                raise
            print(n, "failed", e)
            continue
        with (args.out / (n + ".json")).open("x", encoding="utf8") as f:
            json.dump(r, f, indent=2)


if __name__ == "__main__":
    main()
