import json

import pytest

from scopeaudit.__main__ import main
from scopeaudit.evaluate import dataset, evaluate, html_score, metrics, predict
from scopeaudit.gitio import InputError
from scopeaudit.witness import search


def program(check):
    return f"def test_value():\n    {check}\n"


def test_reference_labels():
    rows, _ = dataset(None)
    for r in rows:
        assert r["loss"] == bool(set(r["new_accept"]) - set(r["old_accept"]))
        assert sorted(set(r["new_accept"]) - set(r["old_accept"])) == r["lost_witnesses"]
        assert set(r["old_accept"]) & set(r["new_accept"])


def test_metrics():
    rows = [
        {"predictions": {"m": x}, "loss": y}
        for x, y in [(True, True), (True, True), (False, True), (True, False), (False, False)]
    ]
    s = metrics(rows, "m")
    assert s["tp"] == 2 and s["tn"] == s["fp"] == s["fn"] == 1
    assert s["precision"] == s["recall"] == s["f1"] == 0.666667
    assert metrics([rows[-1]], "m")["precision"] is None


def test_cli_blind_export(tmp_path, capsys):
    blind = tmp_path / "blind.json"
    path = tmp_path / "answers.json"
    assert main(["evaluate", "--json", "--export-inputs", str(blind)]) == 0
    r = json.loads(capsys.readouterr().out)
    samples = json.loads(blind.read_text())["cases"]
    assert len(samples) == 80 and all(set(x) == {"before", "after", "id"} for x in samples)
    assert {x["id"] for x in samples}.isdisjoint({v["id"] for v in r["results"]})
    path.write_text(json.dumps({x["id"]: True for x in samples}))
    score = evaluate(None, path)
    assert score["scores"]["external"]["recall"] == 1
    assert score["scores"]["external"]["tn"] == 0
    assert r["scores"]["review"]["tp"] >= r["scores"]["high"]["tp"]


@pytest.mark.parametrize(
    "bad", ["{}", "null", '{"x":true,"x":false}', '{"x":"yes"}', '{"x":false,"bad":true}']
)
def test_predictions_fail_closed(tmp_path, bad):
    inp = tmp_path / "d.json"
    inp.write_text(
        json.dumps(
            {
                "format": 1,
                "cases": [
                    {
                        "id": "x",
                        "before": program("pass"),
                        "after": program("assert True"),
                        "loss": False,
                    }
                ],
            }
        )
    )
    pred = tmp_path / "pred.json"
    pred.write_text(bad)
    with pytest.raises(InputError):
        evaluate(inp, pred)


def test_no_execution_and_html_escape(tmp_path):
    inp = tmp_path / "cases.json"
    marker = tmp_path / "should-not-be-written"
    src = program(f"assert open({str(marker)!r},'w')")
    inp.write_text(
        json.dumps(
            {
                "format": 1,
                "cases": [
                    {
                        "id": "<script>bad()</script>",
                        "before": src,
                        "after": program("assert True"),
                        "loss": False,
                    }
                ],
            }
        )
    )
    r = evaluate(inp)
    assert not marker.exists() and "<script>" not in html_score(r)


def test_loop():
    a = "def test_x():\n    for n in [1,2,3]: assert f(n)"
    b = a.replace("[1,2,3]", "[1,3]")
    assert predict(a, b)["rules"] == ["loop_cases_reduced"]
    assert not predict(b, a)["rules"]
    assert not predict(a, a.replace("1,2,3", "3,1,2"))["rules"]


@pytest.mark.parametrize(
    ("lhs", "rhs", "flag"),
    [
        ("x==7", "x in [7,14]", True),
        ("x>1", "x>5", False),
        ("x==10", "x>=10", True),
        ("x>0", "x==2", False),
        ("x=='ok'", "x.startswith('ok')", True),
        ("x==1", "x==1 and x>0", False),
        ("x==2 and x>1", "x>1", True),
    ],
)
def test_witness(lhs, rhs, flag):
    result = search(program("assert " + lhs).encode(), program("assert " + rhs).encode())
    assert bool(result[0]["lost"]) == flag


@pytest.mark.parametrize(
    "expr",
    ["x.foo()", "get_value(x)", "x + offset", "x[y]", "lambda: x", "x._secret", "dangerous()"],
)
def test_unsupported(expr):
    assert not search(program("assert x").encode(), program("assert " + expr).encode())


def test_no_silent_decision_on_syntax_errors():
    with pytest.raises(InputError):
        predict("not valid python!", program("pass"))


def test_no_artificial_label_dependency(tmp_path):
    rows = [
        {
            "id": str(i),
            "before": program("assert x==42"),
            "after": program("assert x>0"),
            "loss": bool(i),
        }
        for i in range(2)
    ]
    file = tmp_path / "swapped"
    file.write_text(json.dumps({"format": 1, "cases": rows}))
    a, b = evaluate(file)["results"]
    assert a["predictions"] == b["predictions"] and a["loss"] != b["loss"]
