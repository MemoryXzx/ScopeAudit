"""Stage a standalone VS Code package with exactly the release's Python sources."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--vsce",
        type=Path,
        help="path to the VSCE CLI JavaScript file, e.g. node_modules/@vscode/vsce/vsce",
    )
    p.add_argument("--out", type=Path, required=True)
    p.add_argument(
        "--publisher",
        help="Stage a verified Marketplace publisher ID without editing local settings or uploading",
    )
    args = p.parse_args()
    dest = args.out.resolve()
    dest.parent.mkdir(exist_ok=True, parents=True)
    editor = ROOT / "vscode"
    manifest = json.loads((editor / "package.json").read_bytes())
    version = manifest.get("scopeauditEngine", manifest["version"])
    if "rc" not in version and manifest["version"] != version:
        raise ValueError("extension version must match the stable engine")
    if (
        "rc" in version
        and manifest["version"]
        != version.rsplit(".", 1)[0] + ".90" + version.rsplit("rc", 1)[1]
    ):
        raise ValueError("unexpected editor preview version")
    if f'__version__ = "{version}"' not in (ROOT / "src/scopeaudit/__init__.py").read_text(
        encoding="utf8"
    ):
        raise ValueError("editor and engine version mismatch")
    with tempfile.TemporaryDirectory(prefix="sa-editor-") as tmp:
        folder = Path(tmp)
        shutil.copyfile(ROOT / "LICENSE", folder / "LICENSE")
        for f in (
            "extension.js",
            "core.js",
            "engine.py",
            "README.md",
            "icon.png",
            "package.json",
            "locale.js",
            "package.nls.json",
            "package.nls.zh-cn.json",
        ):
            shutil.copyfile(editor / f, folder / f)
        shutil.copyfile(editor / "CHANGELOG.md", folder / "CHANGELOG.md")
        if args.publisher:
            if (
                not re.fullmatch("[A-Za-z0-9][A-Za-z0-9-]{0,49}", args.publisher)
                or args.publisher == "scopeaudit-local"
            ):
                raise ValueError("Supply your registered publisher ID")
            manifest["publisher"] = args.publisher
            manifest.pop("private", None)
            (folder / "package.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf8"
            )
        lib = folder / "engine/src/scopeaudit"
        lib.mkdir(parents=True)
        for path in (ROOT / "src/scopeaudit").glob("*.py"):
            shutil.copyfile(path, lib / path.name)
        cmd = ["node", str(args.vsce.resolve())] if args.vsce else ["vsce"]
        subprocess.run(
            [
                *cmd,
                "package",
                *(["--pre-release"] if "rc" in version else []),
                "--no-dependencies",
                "--out",
                str(dest),
            ],
            cwd=folder,
            check=True,
        )
        with zipfile.ZipFile(dest) as z:
            if z.testzip() is not None:
                raise ValueError("VSIX archive")
            for f in folder.rglob("*"):
                if (
                    f.is_file()
                    and f.name != ".vsixmanifest"
                    and z.read(
                        "extension/"
                        + (
                            {
                                "README.md": "readme.md",
                                "CHANGELOG.md": "changelog.md",
                                "LICENSE": "LICENSE.txt",
                            }.get(f.name, f.relative_to(folder).as_posix())
                        )
                    )
                    != f.read_bytes()
                ):
                    raise ValueError(f.name)
    print(dest.name, hashlib.sha256(dest.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
