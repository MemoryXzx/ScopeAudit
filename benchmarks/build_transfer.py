"""Extension panel: all ordered pairs, obtained from real pytest test outcomes.

This script creates and runs only its own fixed examples. It never reads user
programs, scopeaudit, detector outputs or the first corpus.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from itertools import permutations, product
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

SPECS = {
    "stock": (
        list(range(-4, 36)),
        12,
        [
            "r == 12",
            "10 < r < 14",
            "r <= 14",
            "r in {10,12,15}",
            "r != 0",
            "r > 0 and r <= 12",
            "abs(r-12) < 2",
            "r % 2 == 0",
        ],
    ),
    "line_items": (
        [list(p) for i in range(4) for p in product([0, 1, 2], repeat=i)],
        [1, 2],
        [
            "r == [1,2]",
            "len(r) == 2",
            "sorted(r) == [1,2]",
            "sum(r) == 3",
            "2 in r",
            "r and r[-1] == 2",
            "all(r)",
            "set(r) == {1,2}",
        ],
    ),
    "status": (
        [
            "ok",
            "OK",
            "ok ",
            " OK",
            "OK ",
            " ok ",
            "ok.",
            "ok\\n",
            "",
            "nok",
            "ok!",
            "oK",
            "Ok",
            "okok",
            "ok:0",
            "0",
            "fail",
        ],
        "ok",
        [
            "r == 'ok'",
            "r.strip().lower() == 'ok'",
            "r in {'ok','OK'}",
            "r.lower() == 'ok'",
            "r.endswith('ok')",
            "len(r) == 2",
            "r.strip() == 'ok'",
            "r != 'fail'",
        ],
    ),
    "record": (
        [{"n": a, "valid": b} for a, b in product(range(5), [False, True])],
        {"n": 2, "valid": True},
        [
            "r == {'n': 2, 'valid': True}",
            "r['n']==2",
            "r['valid']",
            "r.get('n',0)>0",
            "r['valid'] and r['n']>0",
            "'n' in r",
            "len(r)==2",
            "r['n'] in (2,4)",
        ],
    ),
    "coordinates": (
        [list(p) for p in product(range(-2, 4), repeat=2)],
        [0, 1],
        [
            "r == [0,1]",
            "sum(r)==1",
            "r[1]>r[0]",
            "min(r)>=0",
            "r[0] == 0",
            "any(r)",
            "1 in r",
            "r[1] == 1 and r[0] >= 0",
        ],
    ),
}


def build():
    # The pytest parametrization gives every test function every observation in its family.
    source = ["import pytest\n"]
    for label, (domain, _, checks) in SPECS.items():
        for i, check in enumerate(checks):
            source.append(
                f"@pytest.mark.parametrize('r',{domain!r},ids={list(map(str, range(len(domain))))!r})\n"
                f"def test_{label}_{i}(r):\n    assert {check}\n"
            )
    with TemporaryDirectory(prefix="scope-transfer-") as folder:
        root = Path(folder)
        (root / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
        (root / "test_matrix.py").write_text("\n".join(source), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
        env.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONUTF8="1")
        p = subprocess.run(
            [sys.executable, "-m", "pytest", "--junitxml=out.xml", "--tb=no", "-q"],
            cwd=root,
            env=env,
            capture_output=True,
            timeout=120,
        )
        if p.returncode != 1:
            raise RuntimeError("Expected rejected inputs")
        facts = {}
        for item in ElementTree.parse(root / "out.xml").iter("testcase"):
            if item.find("error") is not None or item.find("skipped") is not None:
                raise RuntimeError("Invalid observation")
            fail = item.find("failure")
            if fail is not None and not any(
                t in fail.attrib.get("message", "") for t in ("assert ", "AssertionError")
            ):
                raise RuntimeError(fail.attrib)
            key = item.attrib["name"]
            if key in facts:
                raise RuntimeError("Duplicate observation")
            facts[key] = fail is None
    pairs = []
    for label, (domain, normal, checks) in SPECS.items():
        masks = [
            {j for j in range(len(domain)) if facts[f"test_{label}_{i}[{j}]"]}
            for i in range(len(checks))
        ]
        if not all(domain.index(normal) in x for x in masks):
            raise RuntimeError("No common valid implementation")
        for i, j in permutations(range(len(checks)), 2):
            pairs.append(
                {
                    "id": f"{label}-{i}-{j}",
                    "family": label,
                    "split": "transfer",
                    "before": "def test_rule(r):\n    assert " + checks[i] + "\n",
                    "after": "def test_rule(r):\n    assert " + checks[j] + "\n",
                    "loss": bool(masks[j] - masks[i]),
                    "old_accept": sorted(masks[i]),
                    "new_accept": sorted(masks[j]),
                    "lost_witnesses": sorted(masks[j] - masks[i]),
                    "gained_witnesses": sorted(masks[i] - masks[j]),
                }
            )
    return {
        "format": 1,
        "observations": len(facts),
        "domains": {k: v[0] for k, v in SPECS.items()},
        "cases": pairs,
    }


if __name__ == "__main__":
    print(json.dumps(build(), ensure_ascii=False, indent=2))
