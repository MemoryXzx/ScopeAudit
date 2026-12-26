"""Select supplemental collection and helper edits by syntax, never by a detector verdict."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from mine_changes import mine, parse, run
from sample_changes import verify

PANEL = Path(__file__).resolve().parents[1] / "docs/evidence/rc1"
SEQ = re.compile(
    r"\b(?:set|frozenset|sorted|assertCountEqual|assertSequenceEqual|assertItemsEqual|assertSetEqual)\("
)
EQ = {"Eq", "assertEqual", "assertListEqual", "assertTupleEqual", "assertEquals"}


def read(p):
    return json.loads(p.read_bytes())


def kind(row):
    x, y = row["before"], row["after"]
    if not y:
        return ""
    if SEQ.search(x) or SEQ.search(y):
        return "collections"
    old, new = parse(x)[0], parse(y)[0]
    if {old, new} & EQ and {old, new} & {"In", "assertIn"}:
        return "membership"
    if (
        old in {"assertTrue", "assertFalse"}
        and new in EQ | {"truth", "Is"}
        or new in {"assertTrue", "assertFalse"}
        and old in EQ | {"truth", "Is"}
    ):
        return "unary"
    return ""


def key(row):
    return hashlib.sha256(("scopeaudit-extra-rc1-" + row["id"]).encode()).hexdigest()


def select(repo, tip, excluded):
    raw = mine(repo, tip, 1400)
    seen = set()
    counts = Counter()
    for r in sorted(raw["pairs"], key=key):
        if r["head"] in seen | excluded:
            continue
        group = kind(r)
        if not group or counts[group] >= 3:
            continue
        try:
            a, b = [
                run(repo, "cat-file", "blob", r[side] + ":" + r["path"])
                for side in ("base", "head")
            ]
            verified = verify(r, a, b)
        except (ValueError, IndexError, SyntaxError, RecursionError, LookupError):
            continue
        if verified is None:
            continue
        test, isolated = verified
        seen.add(r["head"])
        counts[group] += 1
        yield dict(r, project=repo.name, test=test, isolated=isolated, bucket=group)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repos", type=Path)
    p.add_argument(
        "--out", type=Path, required=True, help="new private folder, contains assertion texts"
    )
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    seen = {x["head"] for x in read(PANEL / "unseen.json")}
    projects = read(PANEL / "projects.json")

    def group(name):
        return list(select(args.repos / name, projects[name]["tip"], seen))

    with ThreadPoolExecutor(3) as pool:
        chosen = sorted([x for sub in pool.map(group, sorted(projects)) for x in sub], key=key)
    sample = []
    pairs = []
    for r in chosen:
        a, b = r["before"], r["after"]
        pairs.append([a, b])
        sample.append(
            {
                **{
                    k: r[k]
                    for k in (
                        "id",
                        "project",
                        "test",
                        "base",
                        "head",
                        "old",
                        "new",
                        "path",
                        "bucket",
                        "isolated",
                    )
                },
                "input_hash": hashlib.sha256(json.dumps([a, b]).encode()).hexdigest(),
            }
        )
    for k, rows in (("sample", sample), ("pairs", pairs)):
        (args.out / (k + ".json")).write_text(
            json.dumps(rows, indent=2) + "\n", encoding="utf8", newline="\n"
        )
    print(len(sample), Counter(r["bucket"] for r in sample))


if __name__ == "__main__":
    main()
