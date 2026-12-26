"""Run the actual packaged extension in a fresh VS Code development host."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--code", type=Path, required=True, help="VS Code executable")
    p.add_argument("--vsix", type=Path, required=True, help="trusted locally built VSIX")
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="scope-editor-") as t:
        base = Path(t).resolve()
        repo = base / "demo repo"
        repo.mkdir()

        def git(*args):
            subprocess.run(
                ["git", "-c", "user.name=Demo", "-c", "user.email=demo@example.invalid", *args],
                cwd=repo,
                env=env,
                check=True,
                capture_output=True,
            )

        path = base / "checks.json"
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.upper().startswith(("GIT_", "VSCODE_", "PYTHON", "ELECTRON_"))
        }
        env.update(
            SCOPEAUDIT_TEST_RESULT=str(path),
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
        )
        area = base / "profile" / "User"
        area.mkdir(parents=True)
        (area / "settings.json").write_text(
            json.dumps(
                {
                    "scopeaudit.pythonPath": sys.executable,
                    "telemetry.telemetryLevel": "off",
                    "extensions.autoCheckUpdates": False,
                    "extensions.autoUpdate": False,
                    "update.mode": "none",
                    "workbench.startupEditor": "none",
                }
            ),
            encoding="utf8",
        )
        with zipfile.ZipFile(args.vsix) as z:
            for item in z.namelist():
                if not item.startswith("extension/"):
                    continue
                if not (base / item).resolve().is_relative_to(base / "extension"):
                    raise ValueError(item)
                z.extract(item, base)
        git("init", "-q")
        (repo / "m.py").write_text("def check(x):\n    return x >= 60\n")
        (repo / "test_extra.py").write_text(
            "from m import check\ndef test_extra(): assert check(60)\n"
        )
        for point in [60, 61]:
            (repo / "test_main.py").write_text(
                f"from m import check\ndef test_main(): assert check({point})\n"
            )
            git("add", ".")
            git("commit", "-qm", f"edge {point}")
        git("tag", "base", "HEAD~1")
        git("rm", "-q", "test_extra.py")
        (repo / "test_extra.py").write_text("def test_extra(): assert True\n")
        command = [
            str(args.code.resolve()),
            "--new-window",
            "--disable-extensions",
            "--disable-gpu",
            "--disable-workspace-trust",
            "--disable-updates",
            "--skip-welcome",
            "--skip-release-notes",
            "--disable-telemetry",
            "--disable-keytar",
            "--user-data-dir=" + str(area.parent),
            "--extensions-dir=" + str(base / "extensions"),
            "--extensionDevelopmentPath=" + str(base / "extension"),
            "--extensionTestsPath=" + str(ROOT / "vscode/test/host.js"),
            str(repo),
        ]
        proc = subprocess.run(
            command,
            env=env,
            cwd=base,
            capture_output=True,
            timeout=160,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode or not path.exists():
            raise RuntimeError(
                (proc.stdout + proc.stderr).decode("utf8", errors="replace")[-2600:]
            )
        result = json.loads(path.read_bytes())
        args.out.write_text(json.dumps(result, indent=2), encoding="utf8")
        print(result)


if __name__ == "__main__":
    main()
