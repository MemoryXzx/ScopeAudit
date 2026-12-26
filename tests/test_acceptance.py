"""Replay all 18 original cases against recorded pre-product expectations."""

import json
from pathlib import Path

import pytest

from .runner import Project
from .scenarios import samples

pytestmark = pytest.mark.integration
DATA = Path(__file__).parent / "data"
REFERENCE = {
    x["id"]: x for x in json.loads((DATA / "reference.json").read_text(encoding="utf-8"))
}
GOLD = {
    x["id"]: x["expected"]
    for x in json.loads((DATA / "expected.json").read_text(encoding="utf-8"))
}
assert GOLD.keys() == REFERENCE.keys() == samples.keys() and len(GOLD) == 18


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    p = Project(tmp_path_factory.mktemp("original"))
    p.save("-p", "no:cacheprovider")
    return p


@pytest.mark.parametrize("scenario", list(GOLD))
def test_original(project, scenario):
    source, args = samples[scenario]
    ref = REFERENCE[scenario]
    assert args == ref["args"]
    original = project.baseline.read_bytes()
    project.source(source)
    report = project.check("-p", "no:cacheprovider", *args, code=ref["rc"])
    assert original == project.baseline.read_bytes()
    facts = report["run"]
    a = report["assessment"]
    expected = GOLD[scenario]
    assert facts["selected"] == ref["hooks"]["selected"]
    assert facts["deselected"] == ref["hooks"]["deselected"]
    assert [
        [k, p["when"], p["outcome"]] for k, phases in facts["phases"].items() for p in phases
    ] == ref["log_calls"]
    assert expected in {a["reason"], *[f["category"] for f in a["findings"]]}, project.output
    assert (a["verdict"] == "VERIFIED") == (expected == "verified")
    if a["required_total"] is not None:
        assert a["required_total"] == sum(a["counts"].values()) == 2
    if scenario == "broken":
        assert a["findings"] == [] and facts["collection_errors"]
    if scenario == "collect":
        assert not facts["phases"] and report["observed"]["called"] == 0
    if scenario in ("replace", "rename"):
        assert len(a["new"]) == 1
        assert a["findings"][0]["uncertainty"] == "rename_not_proven"
    if scenario == "early":
        assert a["verdict"] == "INCOMPLETE" and a["counts"]["failed"] == 1
    if scenario == "teardown":
        assert report["observed"]["passed"] == 1 and a["verdict"] == "FAILED"
