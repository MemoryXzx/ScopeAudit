"""Build the standalone, static-only Marketplace review tree. No network operations."""

from __future__ import annotations

import argparse
import ast
import hashlib
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "src/scopeaudit"


def closure() -> list[str]:
    pending = ["__init__", "ci"]
    included: set[str] = set()
    while pending:
        n = pending.pop()
        if n in included:
            continue
        included.add(n)
        path = LIB / (n + ".py")
        tree = ast.parse(path.read_bytes())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 1:
                extra = (
                    [node.module.split(".")[0]]
                    if node.module
                    else [a.name for a in node.names if (LIB / (a.name + ".py")).is_file()]
                )
                pending.extend(extra)
    return sorted(included)


def build(folder: Path) -> None:
    modules = closure()
    forbidden = {
        "plugin",
        "_probe",
        "prove",
        "automatic",
        "mcp",
        "agent",
        "discovery",
        "collector",
    }
    if forbidden.intersection(modules):
        raise ValueError("Unexpected dynamic dependency in static action")
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "src/scopeaudit").mkdir(parents=True)
    (folder / "tools").mkdir()
    for name in (
        "action.yml",
        "LICENSE",
        "tools/ci_review.py",
        *("src/scopeaudit/" + n + ".py" for n in modules),
    ):
        shutil.copyfile(ROOT / name, folder / name)
    shutil.copyfile(ROOT / "distribution/action.md", folder / "README.md")
    if len([p for p in folder.rglob("*") if p.name in ("action.yml", "action.yaml")]) != 1:
        raise ValueError("Expected exactly one Action")
    dest = folder.with_name(folder.name + ".zip")
    with zipfile.ZipFile(dest, "x", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(folder).as_posix())
    print(
        dest.name, len(modules), "Python modules", hashlib.sha256(dest.read_bytes()).hexdigest()
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    build(parser.parse_args().out.resolve())
