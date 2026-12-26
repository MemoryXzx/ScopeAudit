"""Run the composite's actual shell step locally with GitHub-format command files.

Requires PyYAML and a POSIX shell. Does not push, comment on or open a PR.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--shell", default="sh")
    parser.add_argument("--advisory-only", action="store_true")
    parser.add_argument("--mode", choices=("snapshot", "diff", "pr"), default="pr")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--lang", choices=("en", "zh"), help="override the target branch language"
    )
    parser.add_argument("--repository", default="", help="owner/repository for source links")
    args = parser.parse_args()
    action = yaml.safe_load((ROOT / "action.yml").read_text(encoding="utf8"))
    step = action["runs"]["steps"][0]
    assert step["shell"] == "sh" and action["runs"]["using"] == "composite"
    args.out.mkdir(parents=True, exist_ok=False)
    repo = args.repo.resolve()
    matrix = []
    with tempfile.TemporaryDirectory(prefix="action-") as tmp:
        for policy in (
            ("never",) if args.advisory_only else ("never", "high", "directional", "review")
        ):
            opts = {k: v.get("default", "") for k, v in action["inputs"].items()}
            opts.update(
                {
                    "path": repo.name,
                    "base": args.base,
                    "head": args.head,
                    "fail-on": policy,
                    "mode": args.mode,
                    "lang": args.lang or "",
                }
            )
            folder = Path(tmp) / policy
            folder.mkdir()
            env = {
                k: v
                for k, v in os.environ.items()
                if not k.startswith(("GITHUB_", "SA_", "GIT_", "BASH_ENV", "PYTHON"))
            }
            env.update(
                GITHUB_WORKSPACE=repo.parent.as_posix(),
                GITHUB_REPOSITORY=args.repository,
                GITHUB_ACTION_PATH=ROOT.as_posix(),
                RUNNER_TEMP=folder.as_posix(),
                GITHUB_STEP_SUMMARY=str(folder / "summary.md"),
                GITHUB_OUTPUT=str(folder / "out.txt"),
                PATH=str(Path(sys.executable).parent) + os.pathsep + env["PATH"],
            )
            for key, value in step["env"].items():
                env[key] = opts[value.split("inputs.")[1].removesuffix(" }}")]
            run = subprocess.run(
                [args.shell, "-e", "-c", step["run"]],
                cwd=ROOT,
                env=env,
                capture_output=True,
                timeout=90,
            )
            if not (folder / "out.txt").is_file():
                raise ValueError(
                    (run.stdout + run.stderr).decode("utf8", errors="replace")[:500]
                )
            out = dict(
                x.split("=", 1)
                for x in (folder / "out.txt").read_text(encoding="utf8").splitlines()
            )
            path = Path(out.pop("report-path"))
            if not path.resolve().is_relative_to(folder.resolve()):
                raise ValueError("unexpected report location")
            result = json.loads((path / "review.json").read_bytes())
            if not (
                run.returncode == int(out["gate"])
                and result["status"] == out["status"]
                and "ScopeAudit" in (folder / "summary.md").read_text(encoding="utf8")
                and (path / "review.html").is_file()
            ):
                raise ValueError("command-file mismatch")
            messages = run.stdout.decode("utf8").splitlines()
            if policy == "never":
                for file in (
                    path / "review.json",
                    path / "review.html",
                    path / "review.md",
                    path / "review.sarif",
                    folder / "summary.md",
                ):
                    (args.out / file.name).write_bytes(file.read_bytes())
            matrix.append(
                {
                    "policy": policy,
                    "returncode": run.returncode,
                    "outputs": out,
                    "messages": messages,
                }
            )
            print(policy, result["status"], run.returncode, len(result["signals"]))
    (args.out / "matrix.json").write_text(json.dumps(matrix, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
