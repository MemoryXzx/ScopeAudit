import json
import shutil

import pytest

from scopeaudit.__main__ import main
from scopeaudit.automatic import Options, auto_prove

from .test_auto import pair

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="Git required")


def test_dynamic_only_target_requires_trust(tmp_path):
    code = "def charge(): return 1\n"
    test = "import grade\ndef test_it():\n    dispatch={'price':grade.charge}\n    assert dispatch['price']()==1"
    repo = pair(tmp_path, test, test.replace("==1", "!=0"), code=code)
    opts = Options(limit=1, trace=True, parallel=True, timeout=160)
    p = auto_prove(repo, "HEAD^", options=opts)
    assert p["runs"] == 0 and p["auto"]["trace"]["state"] == "requires_trust"
    d = auto_prove(repo, "HEAD^", options=opts, trust=True)
    assert d["status"] == "LOSS" and d["runs"] == 10 and d["auto"]["trace"]["observed"] == 1
    assert d["groups"][0]["results"][0]["confirmed"]
    assert "line_reached" in d["auto"]["selected"][0]["reasons"]
    assert "grade.charge" not in json.dumps(d)


def test_trace_does_not_attribute_neighbour_call(tmp_path):
    test = "import grade\ndef test_it():\n    grade.work()\n    value=1\n    assert value==1"
    root = pair(tmp_path, test, test.replace("==1", "!=0"), code="def work():return 3+1")
    d = auto_prove(root, "HEAD^", options=Options(trace=True, timeout=160), trust=True)
    assert not any("line_reached" in q["reasons"] for q in d["auto"]["selected"])


def test_cli_zero_execution(tmp_path, capsys):
    pair(tmp_path)
    assert (
        main(
            [
                "prove",
                "--auto",
                "--repo",
                str(tmp_path),
                "--base",
                "HEAD^",
                "--parallel",
                "--trace",
                "--json",
            ]
        )
        == 0
    )
    plan = json.loads(capsys.readouterr().out)
    assert plan["runs"] == 0 and plan["auto"]["parallel"]


def test_batch_preserves_separate_confirmations_and_control_count(tmp_path):
    test = "from grade import fee\ndef test_it():assert fee(4)==1"
    root = pair(
        tmp_path,
        test,
        test.replace("==1", "!=0"),
        code="def fee(v):\n    if v==4:return 1\n    return 1\n",
    )
    d = auto_prove(
        root, "HEAD^", options=Options(limit=2, parallel=True, timeout=160), trust=True
    )
    assert d["auto"]["group_count"] == 1 and d["status"] == "LOSS"
    assert d["tested"] == 2 and d["runs"] == 10
    assert d["counts"] == {"loss": 1, "inconclusive": 1}
    assert d["groups"][0]["strategy"]["parallel"]


def test_trace_filters_only_observed_function_lines(tmp_path):
    code = "def choose(flag):\n    if flag:\n        return 1\n    return 1\n"
    test = "from grade import choose\ndef test_condition():assert choose(True)==1"
    root = pair(tmp_path, test, test.replace("==1", "!=0"), code=code)
    d = auto_prove(
        root,
        "HEAD^",
        options=Options(limit=1, trace=True, parallel=True, timeout=160),
        trust=True,
    )
    assert d["status"] == "LOSS" and d["runs"] == 10
    assert d["auto"]["trace"]["filtered_pairs"] >= 1
    assert d["auto"]["selected"][0]["line"] == 3


@pytest.mark.parametrize("chain", [False, True])
def test_trace_targets_checked_output_not_receiver(tmp_path, chain):
    code = """class Cart:
    def price(self):
        if self:
            return 1
        return 1

def create():
    return Cart()
"""
    expression = "create().price()" if chain else "basket.price()"
    setup = "" if chain else "    basket=create()\n"
    test = "from grade import create\ndef test_it():\n" + setup + f"    assert {expression}==1"
    repo = pair(tmp_path, test, test.replace("==1", "!=0"), code=code)
    d = auto_prove(
        repo,
        "HEAD^",
        trust=True,
        options=Options(limit=1, trace=True, parallel=True, timeout=160),
    )
    c = d["auto"]["selected"][0]
    assert c["function"] == "Cart.price" and c["line"] == 4
    assert d["status"] == "LOSS"
    assert d["auto"]["trace"]["producers"] == 1
    assert d["auto"]["trace"]["observed"] == 2
    assert "observed_output" in c["reasons"]
