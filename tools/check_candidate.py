"""Validate the offline guide, standalone Action and optional VSIX against this tree."""

from __future__ import annotations

import argparse
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import build_site  # noqa: E402
import package_action  # noqa: E402
from check_release import check, safe, source_metadata  # noqa: E402


def site(folder: Path) -> None:
    for loc, page in (("zh", "index.html"), ("en", "en.html")):
        expected = build_site.page(loc)
        check(
            (folder / page).read_bytes() == expected.encode("utf8"),
            "Stale documentation " + page,
        )
    for asset in ("app.js", "style.css", "mark.svg"):
        check(
            (folder / asset).read_bytes() == (ROOT / "site" / asset).read_bytes(),
            "Wrong asset " + asset,
        )
    check((folder / ".nojekyll").is_file(), "Missing Pages marker")


def action(file: Path) -> None:
    expected = {n: ROOT / n for n in ("action.yml", "tools/ci_review.py", "LICENSE")}
    expected["README.md"] = ROOT / "distribution/action.md"
    for module in package_action.closure():
        key = "src/scopeaudit/" + module + ".py"
        expected[key] = ROOT / key
    with zipfile.ZipFile(file) as z:
        safe(z.namelist())
        check(set(z.namelist()) == set(expected), "Unexpected standalone Action payload")
        for key, path in expected.items():
            check(z.read(key) == path.read_bytes(), "Wrong action file " + key)


def editor(file: Path, engine: str, publisher: str | None) -> None:
    expected = json.loads((ROOT / "vscode/package.json").read_bytes())
    if publisher:
        expected["publisher"] = publisher
        expected.pop("private", None)
    with zipfile.ZipFile(file) as z:
        safe(z.namelist())
        manifest = json.loads(z.read("extension/package.json"))
        check(
            manifest == expected and manifest["scopeauditEngine"] == engine,
            "Unexpected VSIX identity",
        )
        check(
            ("rc" in engine)
            == (b"Microsoft.VisualStudio.Code.PreRelease" in z.read("extension.vsixmanifest")),
            "VSIX preview flag mismatch",
        )
        for path in (ROOT / "src/scopeaudit").glob("*.py"):
            check(
                z.read("extension/engine/src/scopeaudit/" + path.name) == path.read_bytes(),
                "Wrong editor engine file " + path.name,
            )
        for key in (
            "extension.js",
            "core.js",
            "locale.js",
            "icon.png",
            "package.nls.json",
            "package.nls.zh-cn.json",
        ):
            check(
                z.read("extension/" + key) == (ROOT / "vscode" / key).read_bytes(),
                "Wrong editor asset " + key,
            )


def main() -> None:
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--site", required=True, type=Path)
    args.add_argument("--action", required=True, type=Path)
    args.add_argument("--vsix", type=Path)
    args.add_argument(
        "--publisher", help="Expected staged publisher ID (local manifest by default)"
    )
    options = args.parse_args()
    version = source_metadata()["version"]
    site(options.site)
    action(options.action)
    if options.vsix:
        editor(options.vsix, version, options.publisher)
    elif options.publisher:
        args.error("--publisher requires --vsix")
    print(
        f"Verified local {version} documentation, standalone Action"
        + (" and VSIX" if options.vsix else "")
        + "."
    )


if __name__ == "__main__":
    main()
