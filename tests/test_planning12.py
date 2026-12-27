from __future__ import annotations

import json
import shutil

import pytest

from scopeaudit.__main__ import main
from scopeaudit.auto_report import lines
from scopeaudit.automatic import Options, auto_prove, guard_prove
from scopeaudit.gitdiff import compare_contents
from scopeaudit.gitio import InputError
from scopeaudit.guard import session
from scopeaudit.planner import Planner
from scopeaudit.prove import ReplayPair

from .test_auto import LIB, pair
from .test_git_review import git

requires_git = pytest.mark.skipif(not shutil.which("git"), reason="Git required")

PRODUCT = """class Base:
    def check(self):
        return 1
class Client(Base):
    pass

def build() -> Client:
    return Client()
"""
CONF = """import pytest
from app import build
@pytest.fixture(name="backend")
def make():
    yield build()

@pytest.fixture
def client(backend):
    return backend
"""
CALL = """def test_total(client):
    result=client.check()
    actual=result
    assert actual == 1
"""


def selection(files, old, new, *, path="tests/test_a.py", depth=2):
    pair = {k: v.encode() for k, v in files.items()}
    x = {path: old.encode()}
    y = {path: new.encode()}
    d = compare_contents(x, y, "base", "head")
    planner = Planner(
        ReplayPair("base", "head", {**pair, **x}, {**pair, **y}, 1, set()), (), "default", depth
    )
    return [c.summary() for c in planner.select(d["signals"], 4)]


def test_fixture_data_flow_and_inheritance():
    items = selection(
        {"app.py": PRODUCT, "tests/conftest.py": CONF}, CALL, CALL.replace("== 1", "!= 0")
    )
    first = items[0]
    assert first["function"] == "Base.check" and first["return_values"] == [1, 2]
    assert set(first["reasons"]) >= {"fixture", "slice", "inherited", "integer_contrast"}
    assert first["chain"] == ["tests/test_a.py::test_total", "app.py::Base.check"]


def test_local_override_cycle_and_shadow():
    invalid = "import pytest\n@pytest.fixture\ndef client(client): return client\n"
    assert not selection(
        {"app.py": PRODUCT, "tests/conftest.py": CONF},
        invalid + CALL,
        invalid + CALL.replace("== 1", "!= 0"),
    )
    test = "from app import build\ndef test_x(build): assert build().check()==1\n"
    assert not selection({"app.py": PRODUCT}, test, test.replace("==1", "!=0"))


@pytest.mark.parametrize(
    "expr,prefix,reason",
    [
        ("api.check()", "from app import Client\ndef test_it(api: Client):", "annotation"),
        ("build().check()", "from app import build\ndef test_it():", "factory"),
        (
            "self.api.check()",
            "from app import Client\nclass TestData:\n def setUp(self): self.api=Client()\n def test_it(self):",
            "instance_attribute",
        ),
        (
            "self.api.check()",
            "from app import Client\nclass TestData:\n def setup_method(self): self.api=Client()\n def test_it(self):",
            "instance_attribute",
        ),
    ],
)
def test_producer(expr, prefix, reason):
    test = f"{prefix} assert {expr}==1"
    top = selection({"app.py": PRODUCT}, test, test.replace("==1", "!=0"))[0]
    assert reason in top["reasons"] and top["function"] == "Base.check"


def test_reexport_explicit_and_property():
    code = "class Cart:\n    @property\n    def price(self):return 1"
    head = "from shop import Cart\ndef test_sale():assert Cart().price==1"
    top = selection(
        {"src/shop/__init__.py": "from .cart import Cart", "src/shop/cart.py": code},
        head,
        head.replace("==1", "!=0"),
    )[0]
    assert top["function"] == "Cart.price" and "property" in top["reasons"]


def test_extra_hops_reach_source():
    code = "def a():return b()\ndef b():return c()\ndef c():return d()\ndef d():return 3+1"
    old = "from app import a\ndef test_x():assert a()"
    new = old.replace("assert a()", "assert a() is not None")
    assert not selection({"app.py": code}, old, new, depth=2)
    assert selection({"app.py": code}, old, new, depth=3)[0]["depth"] == 3


@requires_git
def test_sizes_block_execution_but_not_preview(tmp_path):
    p = pair(
        tmp_path,
        more={"unrelated.bin": "a" * (12 * 1024 * 1024 + 1), "large.py": "#" + ("a" * 4096)},
    )
    d = auto_prove(p, "HEAD^")
    assert (
        d["status"] == "PLANNED"
        and d["runs"] == 0
        and "size_limit" in d["auto"]["replay_blockers"]
    )
    assert d["auto"]["planner_bytes_read"] < 1024
    assert any("blocked" in z for z in lines(d))
    narrow = auto_prove(p, "HEAD^", options=Options(python_only=True))
    assert not narrow["auto"]["replay_blockers"] and not narrow["runs"]
    with pytest.raises(InputError, match="size limit"):
        auto_prove(p, "HEAD^", trust=True)
    result = auto_prove(
        p, "HEAD^", trust=True, options=Options(python_only=True, limit=1, timeout=160)
    )
    assert (
        result["status"] == "LOSS"
        and result["auto"]["source_scope"] == "python_and_selected_data"
    )


@requires_git
def test_config_change_is_not_a_trusted_bypass(tmp_path):
    p = pair(tmp_path)
    (p / "pytest.ini").write_text("[pytest]\n")
    git(p, "add", ".")
    git(p, "commit", "-qm", "config")
    d = auto_prove(p, "HEAD~2")
    assert "configuration_changed" in d["auto"]["replay_blockers"]
    with pytest.raises(InputError, match="configuration changed"):
        auto_prove(p, "HEAD~2", trust=True, options=Options(python_only=True))


@requires_git
def test_non_python_data_used_only_on_request(tmp_path, capsys):
    git(tmp_path, "init", "-q")
    (tmp_path / "grade.py").write_text(LIB)
    root = tmp_path / "tests/data"
    root.mkdir(parents=True)
    value = root / "value.json"
    value.write_text("60")
    (root / ".private.json").write_text("private")
    test = tmp_path / "tests/test_read.py"
    start = "from grade import passed\nimport json\ndef test_bound():\n    with open('tests/data/value.json')as f: val=json.load(f)\n    assert passed(val)"
    test.write_text(start)
    argv = ["guard", "start", "--fixture-root", "tests/data", "--repo", str(tmp_path), "--json"]
    assert main(argv) == 0
    assert json.loads(capsys.readouterr().out)["fixture_roots"] == ["tests/data"]
    test.write_text(start.replace("passed(val)", "passed(val+1)"))
    opts = Options(limit=4, stop_on_loss=True, timeout=160)
    d = guard_prove(tmp_path, "default", options=opts)
    assert d["guard"]["fixture_count"] == 1 and "private" not in str(d)
    value.write_text("65")
    with pytest.raises(InputError, match="plan changed"):
        guard_prove(
            tmp_path, "default", options=opts, trust=True, expect_plan=d["guard"]["plan_id"]
        )
    value.write_text("60")
    result = guard_prove(
        tmp_path, "default", options=opts, trust=True, expect_plan=d["guard"]["plan_id"]
    )
    assert result["status"] == "LOSS"


@requires_git
@pytest.mark.parametrize(
    "root", ["../data", ".git", "private", "tests/.hidden", "tests/missing"]
)
def test_invalid_or_missing_data_dirs(tmp_path, root):
    pair(tmp_path)
    with pytest.raises(InputError):
        session(tmp_path, "start", fixtures=(root,))


@requires_git
def test_unchanged_producer_injected_end_to_end(tmp_path):
    root = pair(
        tmp_path,
        CALL,
        CALL.replace("== 1", "!= 0"),
        more={"app.py": PRODUCT, "conftest.py": CONF},
    )
    d = auto_prove(root, "HEAD^", trust=True, options=Options(limit=1, timeout=160))
    assert d["status"] == "LOSS" and d["tested"] == 1
    assert d["groups"][0]["results"][0]["confirmed"]


@pytest.mark.parametrize(
    "before,after,body,op",
    [
        ("quote()=='paid'", "quote().startswith('pa')", "return 'paid'", "text-padding"),
        ("quote()==[3,4]", "set(quote())=={3,4}", "return [3,4]", "duplicate-item"),
        ("len(quote())==3", "len(quote())>=1", "return [1,2,3]", "truncate-sequence"),
        (
            "quote()==pytest.approx(10,abs=0.01)",
            "quote()==pytest.approx(10,abs=0.1)",
            "return 10.0",
            "numeric-drift",
        ),
        ("quote() is True", "quote()", "return True", "truthy-return"),
    ],
)
def test_contrasts(before, after, body, op):
    test = "import pytest\nfrom store import quote\ndef test_cart():assert "
    top = selection({"store.py": "def quote():" + body}, test + before, test + after)[0]
    assert top["operator"] == op
    assert "paid" not in str(top)


def test_exception_kinds():
    old = "import pytest\nfrom shop import fail\ndef test_invalid():\n    with pytest.raises(ValueError): fail()"
    top = selection(
        {"shop.py": "def fail(): raise ValueError('bad')"},
        old,
        old.replace("ValueError", "Exception"),
    )[0]
    assert top["operator"] == "exception-kind"


@requires_git
def test_scoped_preview_reports_only_selected_data(tmp_path):
    root = pair(tmp_path, more={"tests/data/table.csv": "item\n", "tests/more/new.txt": "a"})
    (root / "tests/data/table.csv").write_text("items\n")
    (root / "tests/more/new.txt").write_text("b")
    git(root, "add", ".")
    git(root, "commit", "-qm", "data updated")
    for opts, expected in [
        (Options(), 2),
        (Options(python_only=True), 0),
        (Options(python_only=True, fixtures=("tests/data",)), 1),
    ]:
        d = auto_prove(root, "HEAD~2", options=opts)
        assert d["auto"]["test_data_changes"] == expected and d["runs"] == 0
        assert any("Test data files" in z for z in lines(d)) == bool(expected)
    with pytest.raises(InputError, match="No supported"):
        auto_prove(
            root, "HEAD~2", options=Options(python_only=True, fixtures=("tests/absent",))
        )
