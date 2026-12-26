"""Record bare pytest outcomes. No ScopeAudit plugin, tracing or graph code."""

import hashlib
import json
import os
import sys
from pathlib import Path


def main():
    cfg = json.loads(sys.stdin.read())
    root = Path.cwd()
    sys.path[:0] = [str(root / "src"), str(root)]
    import pytest

    seen = []
    passed, skipped, failed, invalid = set(), set(), set(), set()
    subfails = set()

    class Observe:
        def pytest_collection_finish(self, session):
            seen.extend(t.nodeid for t in session.items)

        def pytest_runtest_logreport(self, report):
            node = report.nodeid
            if type(report).__name__.lower() == "subtestreport":
                if report.failed:
                    subfails.add(node)
                return
            if report.skipped:
                skipped.add(node)
            elif report.when == "call":
                (failed if report.failed else passed).add(node)
            elif report.failed:
                invalid.add(node)

        def pytest_collectreport(self, report):
            if report.failed:
                invalid.add("<collection>")

    rc = pytest.main(
        [
            "-q",
            "--tb=no",
            "-p",
            "no:cacheprovider",
            *[v for name in cfg["plugins"] for v in ("-p", name)],
            *cfg["tests"],
        ],
        plugins=[Observe()],
    )
    passed.difference_update(subfails)
    failed.update(subfails)
    target = (root / cfg["target"]).resolve()
    path = os.path.normcase(str(target))
    loaded = any(
        os.path.normcase(os.path.realpath(f)) == path
        for mod in list(sys.modules.values())
        if isinstance((f := getattr(mod, "__file__", None)), str)
    )
    valid = (
        loaded
        and seen
        and len(seen) == len(set(seen)) == len(passed) + len(skipped) + len(failed)
        and set(seen) == passed | skipped | failed
        and rc == int(bool(failed))
        and not invalid
    )
    result = {
        "rc": int(rc),
        "valid": bool(valid),
        "target_loaded": loaded,
        "pytest": pytest.__version__,
        "inventory": hashlib.sha256(json.dumps(seen).encode()).hexdigest(),
        "count": len(seen),
        "passed": len(passed),
        "failed": sorted(failed),
        "skipped": len(skipped),
        "skip_digest": hashlib.sha256(json.dumps(sorted(skipped)).encode()).hexdigest(),
        "invalid": len(invalid),
        "source": hashlib.sha256(target.read_bytes()).hexdigest(),
    }
    Path(cfg["result"]).write_text(json.dumps(result), encoding="utf8")


if __name__ == "__main__":
    main()
