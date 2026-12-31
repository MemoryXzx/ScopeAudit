"""Adversarial edits and independent selection controls."""

import json
import os
import py_compile
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path

import pytest

from scopeaudit.agent import configuration, hook
from scopeaudit.evidence import impact

from .runner import Project


def project(root):
    app = Project(root)
    (root / "price.py").write_text("def fee(): return 4\n")
    (root / "cart.py").write_text("from price import fee\ndef total(): return fee()\n")
    app.source("from cart import total\ndef test_cost(): assert total()==4\n")
    (root / "test_other.py").write_text("def test_other():pass\n")
    return app


def cli(root, action, *opts, code):
    proc = subprocess.run(
        [sys.executable, "-m", "scopeaudit", "selection", action, "--json", *opts],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=80,
    )
    assert proc.returncode == code, (proc.stdout, proc.stderr)
    return json.loads(proc.stdout)


@pytest.mark.integration
def test_stale_and_current(tmp_path):
    app = project(tmp_path)
    app.save()
    (tmp_path / "grade.py").write_text("unused=42")
    check = app.check("--scope-trace", "--scope-html")
    assert check["evidence"]["status"] == "CURRENT"
    assert "price.py" in check["evidence"]["cases"]["test_grade.py::test_cost"]
    assert cli(tmp_path, "audit", code=0)["status"] == "CURRENT"
    path = tmp_path / "price.py"
    old = path.stat()
    path.write_text("def fee(): return 5\n")
    os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
    data = cli(tmp_path, "audit", code=1)
    assert data["status"] == "STALE" and data["stale"] == ["price.py"]
    assert set(data["affected"]) == {"test_grade.py::test_cost"}


@pytest.mark.integration
def test_independent_rerun(tmp_path):
    app = project(tmp_path)
    app.save()
    (tmp_path / "price.py").write_text("def fee():return 999\n")
    selection = app.check("-k", "test_other")
    node = "test_grade.py::test_cost"
    assert selection["selection"]["chains"][node] == ["test_grade.py", "cart.py", "price.py"]
    plan = cli(tmp_path, "verify", code=1)
    assert plan["executed"] == 0 and plan["planned"] == [node]
    proof = cli(tmp_path, "verify", "--trust", code=1)
    assert proof["confirmed"] == [node] and proof["status"] == "REPRODUCED"
    assert len(proof["observations"]) == 2
    assert app.check(code=1)["assessment"]["verdict"] == "FAILED"


@pytest.mark.integration
@pytest.mark.parametrize("phase", ["save", "check"])
@pytest.mark.parametrize("when", ["collect", "call"])
def test_unusable_drift(tmp_path, phase, when):
    app = project(tmp_path)
    if phase == "check":
        app.save()
    edit = "from pathlib import Path;Path('price.py').write_text('def fee():return 128')"
    lines = [
        "from cart import total",
        edit if when == "collect" else "",
        "def test_cost():",
        "    assert total()==4",
        "    " + edit if when == "call" else "",
    ]
    app.source("\n".join(lines))
    info = app.run(f"--scope-{phase}=unit")
    assert info["evidence"]["status"] == "DRIFT"
    assert info["evidence"]["changed"] == ["price.py"]
    assert info["assessment"]["verdict"] == ("NOT_SAVED" if phase == "save" else "INCOMPLETE")
    assert app.baseline.exists() == (phase == "check")


@pytest.mark.integration
def test_fixture_data_and_missing_input(tmp_path):
    app = project(tmp_path)
    (tmp_path / "amount.txt").write_text("4")
    (tmp_path / "conftest.py").write_text(
        "import pytest\nfrom pathlib import Path\n@pytest.fixture\ndef fee():return Path('amount.txt').read_text()\n"
    )
    app.source(
        "from pathlib import Path\ndef test_value(fee):\n    assert fee=='4'\n    Path('amount.txt').unlink()"
    )
    assert app.run("--scope-save=unit")["evidence"]["changed"] == ["amount.txt"]
    (tmp_path / "amount.txt").write_text("4")
    assert (
        app.run("--scope-save=unit", "--scope-data", "missing.csv")["assessment"]["verdict"]
        == "NOT_SAVED"
    )


@pytest.mark.integration
@pytest.mark.skipif(not find_spec("xdist"), reason="optional xdist")
def test_xdist_opt_in(tmp_path):
    app = project(tmp_path)
    app.save("-p", "xdist.plugin", "-n", "2", "--scope-xdist")
    r = app.check("-p", "xdist.plugin", "-n", "2", "--scope-xdist")
    assert r["assessment"]["verdict"] == "VERIFIED" and r["evidence"]["workers"] == 2
    assert len(list(app.reports.glob("*.json"))) == 2
    app.source("def test_cost(): assert False")
    assert (
        app.check("-p", "xdist.plugin", "-n", "2", "--scope-xdist", code=1)["assessment"][
            "verdict"
        ]
        == "FAILED"
    )


@pytest.mark.integration
def test_agent_stop_and_recover(tmp_path):
    app = project(tmp_path)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    event = {"session_id": "example"}

    def notify(action):
        return hook(tmp_path, "codex", action, event, "directional", "strict", "unit")

    notify("start")
    app.save()
    assert notify("stop") == {}
    (tmp_path / "price.py").write_text("def fee():return 5\n")
    block = notify("stop")
    assert "STALE" in block["reason"] and block["decision"] == "block"
    assert notify("stop") == {}
    (tmp_path / "price.py").write_text("def fee():return 4\n")
    app.check()
    assert notify("stop") == {}
    assert "--evidence strict" in str(configuration("claude", "directional", "strict", "unit"))


def test_shortest_path_and_cycle():
    graph = {
        "imports": {"a": ["b", "c"], "b": ["c", "a"], "c": ["d"]},
        "cases": {"t": ["a"], "t2": ["u"]},
    }
    assert impact(graph, {"d"}) == {"t": ["a", "c", "d"]}


def test_return_slice_alias_and_star():
    from .test_planning12 import selection

    old = "from app import get\ndef test_x():\n    call=get\n    actual=call()\n    assert actual == 1\n"
    new = old.replace("== 1", ">= 1")
    files = {
        "app/__init__.py": "from .shared import *\n",
        "app/shared.py": "from other import make\ndef get():\n    x = make()\n    return x\n",
        "other.py": "def make():return 1\n",
    }
    choices = selection(files, old, new)
    assert {row["target"] for row in choices} == {"other.py", "app/shared.py"}
    assert all("callable_alias" in row["reasons"] for row in choices)
    assert any("return_flow" in row["reasons"] for row in choices)
    files["app/shared.py"] = "__all__=[]\n" + files["app/shared.py"]
    assert not selection(files, old, new)


@pytest.mark.integration
def test_saved_data_mcp_and_checksum(tmp_path):
    from scopeaudit.mcp import invoke

    app = project(tmp_path)
    data = tmp_path / "fixtures.bin"
    data.write_bytes(b"opaque input")
    app.save("--scope-data", "fixtures.bin")
    check = app.check()
    assert "fixtures.bin" in check["evidence"]["files"]
    assert "opaque input" not in json.dumps(check)
    assert invoke(tmp_path, "scopeaudit_selection", {})["status"] == "CURRENT"
    data.write_bytes(b"changed")
    assert invoke(tmp_path, "scopeaudit_selection", {})["status"] == "STALE"
    saved = app.reports / (check["run_id"] + ".json")
    saved.write_text("{}")
    assert cli(tmp_path, "audit", "--run-id", check["run_id"], code=2)["status"] == "UNKNOWN"


@pytest.mark.integration
def test_project_opt_in_and_no_bad_target(tmp_path):
    app = project(tmp_path)
    (tmp_path / "pytest.ini").write_text("[pytest]\nscopeaudit_baseline=unit\n")
    app.save()
    assert app.run()["assessment"]["verdict"] == "VERIFIED"
    assert (
        cli(tmp_path, "verify", "--trust", "--test", "../outside.py", code=2)["status"]
        == "UNKNOWN"
    )


@pytest.mark.integration
def test_setup_error_never_proves_loss(tmp_path):
    app = project(tmp_path)
    app.save()
    (tmp_path / "price.py").write_text("def fee():return 8")
    app.source(
        "import pytest\nfrom cart import total\n@pytest.fixture\ndef setup(): assert 0\ndef test_cost(setup):assert total()==4\n"
    )
    app.check("-k", "test_other")
    d = cli(tmp_path, "verify", "--trust", code=2)
    assert d["status"] == "INCONCLUSIVE" and not d["confirmed"]


def test_conflicting_workers(tmp_path):
    from types import SimpleNamespace

    from scopeaudit.execution import Execution
    from scopeaudit.model import Context, Run

    cfg = SimpleNamespace(
        rootpath=tmp_path,
        option=SimpleNamespace(scope_data=[], scope_trace=False, scope_xdist=True),
    )
    ex = Execution(cfg, Run(Context("p", "x", "3", "9", "test", (".",))), {})
    for i in ("a", "b"):
        node = SimpleNamespace(
            gateway=SimpleNamespace(id=i, spec=SimpleNamespace(popen=True)), workerinput={}
        )
        ex.pytest_configure_node(node)
        ex.pytest_xdist_node_collection_finished(node, ["test.py::test_v"])
        node.workeroutput = {
            "scope_inputs": {
                "complete": True,
                "selected": ["test.py::test_v"],
                "deselected": [],
                "project": "p",
                "sources": {"format": 1},
                "problems": [],
                "errors": [],
                "skipped": [],
                "inputs": {
                    "files": {"test.py": i},
                    "imports": {},
                    "cases": {},
                    "changed": [],
                    "issues": [],
                },
            }
        }
        ex.pytest_testnodedown(node, None)
    assert "worker_versions_disagree" in ex.finish()["issues"]
    ex.pending.add("crashed")
    assert "incomplete_workers" in ex.finish()["issues"]


@pytest.mark.integration
@pytest.mark.parametrize("shared_cache", [False, True])
def test_verify_ignores_stale_bytecode(tmp_path, monkeypatch, shared_cache):
    """The file digest changes even when a timestamp-based cache entry looks valid."""
    app = project(tmp_path)
    source = tmp_path / "price.py"
    prefix = str(tmp_path / "inherited") if shared_cache else None
    monkeypatch.setattr(sys, "pycache_prefix", prefix)
    if prefix:
        monkeypatch.setenv("PYTHONPYCACHEPREFIX", prefix)
    else:
        monkeypatch.delenv("PYTHONPYCACHEPREFIX", raising=False)
    app.save()
    path = Path(
        py_compile.compile(
            str(source),
            doraise=True,
            invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP,
        )
    )
    cached = path.read_bytes()
    old = source.stat()
    source.write_bytes(source.read_bytes().replace(b"return 4", b"return 5"))
    os.utime(source, ns=(old.st_atime_ns, old.st_mtime_ns))
    assert source.stat().st_size == old.st_size
    app.check("-k", "test_other")
    node = "test_grade.py::test_cost"
    assert cli(tmp_path, "verify", code=1)["planned"] == [node]
    proof = cli(tmp_path, "verify", "--trust", code=1)
    assert proof["status"] == "REPRODUCED" and proof["confirmed"] == [node]
    assert proof["observations"] == [{node: "failed"}] * 2
    assert path.read_bytes() == cached


def test_static_install_does_not_break_legacy_pytest(monkeypatch):
    import importlib.util
    from types import ModuleType

    from scopeaudit import runtime

    old = ModuleType("pytest")
    old.__file__ = "legacy/pytest/__init__.py"
    old.main = lambda: None
    old.version_tuple = (7, 4, 4)
    old.hookimpl = lambda: lambda fn: fn
    monkeypatch.setitem(sys.modules, "pytest", old)
    path = Path(runtime.__file__).with_name("plugin.py")
    spec = importlib.util.spec_from_file_location("scopeaudit._legacy_test", path)
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    plugin.pytest_addoption(None)
    plugin.pytest_configure(None)
    with pytest.raises(runtime.MissingPytest):
        runtime.pytest_root()
    monkeypatch.setitem(sys.modules, "pytest", ModuleType("pytest"))
    with pytest.raises(runtime.MissingPytest):
        runtime.pytest_root()
