"""Private subprocess for two external selection baselines, trusted code only."""

import json
import os
import sys
from pathlib import Path


class Contexts:
    def __init__(self, cov):
        self.cov = cov

    def pytest_runtest_logstart(self, nodeid):
        self.cov.switch_context(nodeid)

    def pytest_runtest_logfinish(self, nodeid):
        self.cov.switch_context("")


def main():
    cfg = json.loads(sys.stdin.read())
    sys.path.insert(0, cfg["source"])
    import pytest

    from scopeaudit._probe import Recorder

    root = Path.cwd()
    target = root / cfg["target"]
    args = ["-p", "no:cacheprovider", "-q", "--no-header", "--tb=no", "--capture=fd"]
    recorder = Recorder(target, cfg["line"], [], cfg["subset"])
    plugins = [recorder]
    cov = None
    if cfg["method"] == "testmon":
        args.extend(
            [
                "-p",
                "testmon.pytest_testmon",
                "--testmon",
                "--testmon-forceselect",
                "--testmon-singleprocess",
            ]
        )
    elif not cfg["line"]:
        import coverage

        cov = coverage.Coverage(data_file=None, config_file=False, include=[str(target)])
        # The sysmon default can drop repeated hits across manual contexts.
        cov.set_option("run:core", "ctrace")
        plugins.append(Contexts(cov))
        cov.start()
        if dict(cov.sys_info()).get("core") != "CTracer":
            raise RuntimeError("Coverage dynamic contexts require the C tracer")
    args.extend(cfg["tests"])
    sys.path[:0] = [str(root / "src"), str(root)]
    recorder.begin()
    try:
        rc = pytest.main(args, plugins=plugins)
    finally:
        recorder.end()
        if cov:
            cov.stop()
    result = recorder.finish(int(rc))
    if cov:
        data = cov.get_data()
        hits = {}
        for f in data.measured_files():
            if os.path.normcase(os.path.realpath(f)) == os.path.normcase(
                os.path.realpath(target)
            ):
                hits = data.contexts_by_lineno(f)
        result["contexts"] = {str(line): sorted(hits.get(line, [])) for line in cfg["sites"]}
    Path(cfg["output"]).write_text(json.dumps(result), encoding="utf8")


if __name__ == "__main__":
    main()
