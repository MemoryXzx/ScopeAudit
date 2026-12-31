"""Offline release checks. This command never creates a tag or publishes a file."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import tarfile
import tomllib
from email.parser import BytesParser
from pathlib import Path, PurePosixPath
from urllib.parse import unquote
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def check(ok, message):
    if not ok:
        raise ValueError(message)


def safe(names):
    seen = set()
    for name in names:
        path = PurePosixPath(name)
        check(
            not path.is_absolute()
            and ".." not in path.parts
            and "\\" not in name
            and ":" not in name,
            "Unsafe archive member",
        )
        check(name.casefold() not in seen, "Duplicate file " + name)
        seen.add(name.casefold())
        check(
            not {
                "__pycache__",
                ".git",
                "wheelhouse",
                "benchmarks",
                "node_modules",
                ".env",
            }.intersection(path.parts),
            "Unexpected file " + name,
        )
        check(
            not name.endswith((".pyc", ".pyd", ".exe", ".vsix", ".whl", ".log")),
            "Unexpected binary or log " + name,
        )


def verify_docs():
    for p in [*ROOT.glob("*.md"), *(ROOT / "docs").rglob("*.md"), ROOT / "vscode/README.md"]:
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf8")
        for ref in re.findall(r"\[[^\]]+\]\(([^)]+)\)", text):
            if ref.startswith(("https://", "#", "mailto:")):
                continue
            f = (p.parent / unquote(ref.split("#")[0])).resolve()
            check(f.is_relative_to(ROOT) and f.is_file(), f"Broken link in {p.name}: {ref}")
    for f in (
        "README.md",
        "README.zh-CN.md",
        "LICENSE",
        "action.yml",
        "tools/ci_review.py",
        "tools/try_pr.py",
        ".pre-commit-hooks.yaml",
        "tools/pr_comment.py",
        "tools/package_action.py",
        "site/template.html",
        "distribution/action.md",
    ):
        check((ROOT / f).is_file(), f"Missing {f}")


def source_metadata():
    metadata = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf8"))["project"]
    version = metadata["version"]
    init = ast.parse((ROOT / "src/scopeaudit/__init__.py").read_bytes())
    versions = [
        ast.literal_eval(n.value)
        for n in init.body
        if isinstance(n, ast.Assign)
        and any(isinstance(x, ast.Name) and x.id == "__version__" for x in n.targets)
    ]
    check(versions == [version], "Inconsistent engine version")
    check(
        metadata["license"] == "MIT"
        and (ROOT / "LICENSE").read_text(encoding="utf8").startswith("MIT License"),
        "Check the license",
    )
    editor = json.loads((ROOT / "vscode/package.json").read_bytes())
    check(
        editor["scopeauditEngine"] == version
        and editor["version"]
        == (
            version.rsplit(".", 1)[0] + ".90" + version.rsplit("rc", 1)[1]
            if "rc" in version
            else version
        ),
        "Inconsistent VS Code version",
    )
    check(editor["license"] == metadata["license"], "Check the editor license")
    for name in ("package.nls.json", "package.nls.zh-cn.json"):
        messages = json.loads((ROOT / "vscode" / name).read_bytes())
        for key in re.findall(r"%([\w.-]+)%", json.dumps(editor)):
            check(messages.get(key), "Missing command localization " + key)
    for file in (ROOT / ".github/workflows").glob("*.yml"):
        for ref in re.findall(r"\buses:\s*([^\s#]+)", file.read_text(encoding="utf8")):
            check(
                ref.startswith("./") or re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", ref),
                f"Unpinned action in {file.name}: {ref}",
            )
    verify_docs()
    return metadata


def verify_distribution(folder, metadata):
    version = metadata["version"]
    base = metadata["name"].replace("-", "_") + "-" + version
    whl = folder / (base + "-py3-none-any.whl")
    sdist = folder / (base + ".tar.gz")
    with ZipFile(whl) as z:
        check(z.testzip() is None, "Corrupt wheel")
        safe(z.namelist())
        info = base + ".dist-info/"
        parsed = BytesParser().parsebytes(z.read(info + "METADATA"))
        check(
            parsed["Version"] == version and parsed["Name"] == metadata["name"],
            "Wrong wheel version",
        )
        check(parsed["License-Expression"] == metadata["license"], "Wrong license expression")
        check(
            z.read(info + "licenses/LICENSE") == (ROOT / "LICENSE").read_bytes(),
            "License mismatch",
        )
        entry = z.read(info + "entry_points.txt").decode()
        check(
            "scopeaudit.__main__:main" in entry and "scopeaudit.plugin" in entry,
            "Entry point missing",
        )
        for p in (ROOT / "src/scopeaudit").iterdir():
            if p.is_file() and p.suffix in (".py", ".html", ".json"):
                check(
                    z.read("scopeaudit/" + p.name) == p.read_bytes(), "Wheel mismatch " + p.name
                )
    with tarfile.open(sdist, "r:gz") as z:
        safe(z.getnames())
        for f in (
            "LICENSE",
            "README.md",
            "README.zh-CN.md",
            "action.yml",
            "tools/try_pr.py",
            "src/scopeaudit/report.html",
            "tests/test_language.py",
            "vscode/package.nls.json",
            "vscode/icon.png",
            ".pre-commit-hooks.yaml",
            "tools/build_site.py",
            "tools/package_action.py",
            "tools/pr_comment.py",
            "distribution/action.md",
            "site/style.css",
            "site/app.js",
            "site/mark.svg",
            "site/template.html",
            "examples/agents/codex-hooks.json",
            "examples/scopeaudit-comment.yml",
            "docs/review-en.png",
            "docs/review-zh.png",
        ):
            file = z.extractfile(base + "/" + f)
            check(file and file.read() == (ROOT / f).read_bytes(), "Sdist mismatch " + f)
    for p in (whl, sdist):
        print(hashlib.sha256(p.read_bytes()).hexdigest(), p.name)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dist", type=Path, help="verify both wheel and source distribution")
    p.add_argument("--tag", help="optional planned release tag")
    args = p.parse_args()
    meta = source_metadata()
    if args.tag:
        check(args.tag == "v" + meta["version"], "Tag does not match the distribution version")
    if args.dist:
        verify_distribution(args.dist, meta)
    print(f"Preflight passed for {meta['name']} {meta['version']}. Nothing was published.")


if __name__ == "__main__":
    main()
