"""One ephemeral pytest instance. Start with -I -B and only a reviewed test tree."""

import hashlib
import json
import os
import sys
from pathlib import Path


def run():
    cfg = json.loads(sys.stdin.read())
    root = Path.cwd().resolve()
    target = (root / cfg["file"]).resolve()
    expected = os.path.normcase(str(target))
    needle = cfg["line"]
    rows = {}
    ids = []
    active = None
    hit = set()
    loaded = False

    class Plugin:
        def pytest_collection_finish(self, session):
            ids.extend(item.nodeid for item in session.items)

        def pytest_runtest_logstart(self, nodeid):
            nonlocal active
            active = nodeid

        def pytest_runtest_logfinish(self, nodeid):
            nonlocal active
            active = None

        def pytest_runtest_logreport(self, report):
            rows.setdefault(report.nodeid, []).append((report.when, report.outcome))

        def pytest_collectreport(self, report):
            if report.failed:
                rows["<collection>"] = [("collect", "failed")]

    def trace(frame, event, arg):
        nonlocal loaded
        if event == "call" and os.path.normcase(frame.f_code.co_filename) != expected:
            return None
        loaded = True
        if event == "line" and frame.f_lineno == needle:
            hit.add(active or "<outside>")
        return trace

    sys.path[:0] = [str(root / "src"), str(root)]
    sys.settrace(trace)
    import pytest

    try:
        rc = pytest.main(
            [
                "-q",
                "--tb=short",
                "-p",
                "no:cacheprovider",
                *[v for k in cfg.get("plugins", []) for v in ("-p", k)],
                *cfg["tests"],
            ],
            plugins=[Plugin()],
        )
    finally:
        sys.settrace(None)
    status = {"pass": [], "fail": [], "skip": [], "invalid": []}
    for k, v in rows.items():
        ph = dict(v)
        label = "invalid"
        if (
            ph.get("setup") == "passed"
            and ph.get("teardown") == "passed"
            and len(ph) == len(v) == 3
        ):
            label = {"passed": "pass", "failed": "fail", "skipped": "skip"}.get(
                ph["call"], "invalid"
            )
        elif ph.get("setup") == "skipped" and ph.get("teardown") == "passed":
            label = "skip"
        status[label].append(k)
    valid = (
        bool(ids)
        and len(set(ids)) == len(ids)
        and set(ids) == set(rows)
        and not status["invalid"]
        and rc in (0, 1)
        and bool(rc) == bool(status["fail"])
    )
    digest = hashlib.sha256(json.dumps(ids).encode()).hexdigest()
    record = {
        "rc": int(rc),
        "valid": valid,
        "passed": len(status["pass"]),
        "skipped": sorted(status["skip"]),
        "failed": sorted(status["fail"]),
        "invalid": sorted(status["invalid"]),
        "inventory": digest,
        "executed_at": sorted(hit),
        "loaded": loaded,
        "source_hash": hashlib.sha256(target.read_bytes()).hexdigest(),
        "pytest": pytest.__version__,
    }
    Path(cfg["out"]).write_text(json.dumps(record), encoding="utf8")


if __name__ == "__main__":
    run()
