"""Rebuild a temporary six-file Git fixture and time two installed VSIX engines.

Trusted packages only. The upstream test files are read as data. The benchmark
never imports them, invokes pytest, or changes the source repositories.
"""

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
import zipfile
from pathlib import Path

from file_study import checked_sources, project

ROOT = Path(__file__).resolve().parents[1]


def sha(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repos", type=Path, nargs="+")
    p.add_argument("--python09", type=Path, required=True)
    p.add_argument("--python_rc", type=Path, required=True)
    p.add_argument("--vsix09", type=Path, required=True)
    p.add_argument("--vsix_rc", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--rounds", type=int, default=7)
    args = p.parse_args()
    if args.out.exists() or not 3 <= args.rounds <= 30:
        p.error("Use an unused destination and 3..30 rounds")
    records = json.loads((ROOT / "docs/evidence/v8/unseen.json").read_bytes())
    rows = [records[i] for i in [32, 180, 283, 333, 344, 349]]
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("PYTHON", "GIT_", "PYTEST_", "NODE_OPTIONS"))
    }
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        PYTHONUTF8="1",
        PYTHONDONTWRITEBYTECODE="1",
    )
    with tempfile.TemporaryDirectory(prefix="scope-speed-") as d:
        root = Path(d).resolve()
        work = root / "worktree"
        changed = root / "saved"
        work.mkdir()
        meta = {
            "rounds": args.rounds,
            "paths": [r["path"] for r in rows],
            "ids": [r["id"] for r in rows],
            "baseline_bytes": 0,
            "new_bytes": 0,
            "vsix": [sha(args.vsix09), sha(args.vsix_rc)],
        }
        for r in rows:
            _, old, new = next(checked_sources(project(args.repos, r["project"]), [r]))
            for target, content in ((work, old), (changed, new)):
                path = target / r["path"]
                if not path.resolve().is_relative_to(target) or path.exists():
                    raise ValueError("invalid source path")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
            meta["baseline_bytes"] += len(old)
            meta["new_bytes"] += len(new)
        for cmd in (("init", "-q"), ("add", "."), ("commit", "-qm", "test-only fixture")):
            subprocess.run(
                [
                    "git",
                    "-c",
                    "user.name=ScopeAudit",
                    "-c",
                    "user.email=fixture@example.invalid",
                    "-c",
                    "core.autocrlf=false",
                    "-c",
                    "core.hooksPath=" + os.devnull,
                    *cmd,
                ],
                cwd=work,
                env=env,
                check=True,
            )
        for num, vsix in ((9, args.vsix09), (10, args.vsix_rc)):
            dst = root / str(num)
            with zipfile.ZipFile(vsix) as z:
                for fn in z.namelist():
                    if fn.startswith("extension/") and (dst / fn).resolve().is_relative_to(dst):
                        z.extract(fn, dst)
        meta["python"] = []
        for i, py in enumerate((args.python09, args.python_rc), 9):
            s = subprocess.check_output(
                [
                    str(py.resolve()),
                    "-I",
                    "-B",
                    "-c",
                    "import sys,scopeaudit;print(sys.version.split()[0],scopeaudit.__version__)",
                ],
                env=env,
                text=True,
            )
            ver, app = s.split()
            if app != ("0.9.0" if i == 9 else "1.0.0rc1"):
                raise ValueError("wrong version")
            meta["python"].append(ver)
        if meta["python"][0] != meta["python"][1]:
            raise ValueError("different Python versions")
        task = {
            "rounds": args.rounds,
            "paths": meta["paths"],
            "python": [str(args.python09.resolve()), str(args.python_rc.resolve())],
        }
        result = subprocess.run(
            ["node", str(ROOT / "benchmarks/rc_speed.js")],
            cwd=root,
            env=env,
            capture_output=True,
            input=json.dumps(task).encode(),
            timeout=1200,
        )
        if result.returncode:
            raise RuntimeError(result.stderr.decode("utf8", "replace")[-800:])
        meta["records"] = json.loads(result.stdout)
    with args.out.open("x", encoding="utf8", newline="\n") as fp:
        json.dump(meta, fp, indent=2)


if __name__ == "__main__":
    main()
