"""Re-run pinned local product edits. Both tests and the replacement must be trusted."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))


def main():
    from scopeaudit.prove import Plan, prove

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repos", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--trust", action="store_true")
    p.add_argument("--case", action="append")
    p.add_argument("--mode", default="adaptive", choices=["full", "adaptive"])
    a = p.parse_args()
    if not a.trust:
        p.error("review the fault and both Git revisions before --trust")
    a.out.mkdir(exist_ok=True, parents=True)
    import pytest

    import scopeaudit

    for row in json.loads(Path(__file__).with_name("cases.json").read_bytes()):
        if a.case and row["name"] not in a.case:
            continue
        r = prove(
            a.repos / row["project"],
            row["base"],
            row["head"],
            Plan(
                row["target"],
                operator=row["operator"],
                sites=(row["site"],),
                edit=row,
                tests=tuple(row["tests"]),
                timeout=140,
            ),
            trust=True,
            impact=False if a.mode == "full" else a.mode,
            audit=a.mode == "adaptive",
        )
        r.update(
            project=row["project"],
            case=row["name"],
            version=scopeaudit.__version__,
            pytest=pytest.__version__,
            python=sys.version.split()[0],
        )
        with (a.out / (row["name"] + ".json")).open("x", encoding="utf8") as f:
            json.dump(r, f, indent=2)
        print(
            row["name"],
            r["status"],
            r["counts"],
            r.get("clean"),
            r["results"][0].get("old_witnesses", []) if r["results"] else [],
            flush=True,
        )


if __name__ == "__main__":
    main()
