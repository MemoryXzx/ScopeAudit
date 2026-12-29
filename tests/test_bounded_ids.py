"""Storage and selection behavior for large pytest node identifiers."""

import json

import pytest

from scopeaudit.gitio import InputError
from scopeaudit.identities import fingerprint, safe_id
from scopeaudit.selection import check_targets, review
from scopeaudit.store import StoreError, load

from .runner import Project


def test_identifier_limit_retains_tail_differences_and_reserves_namespace():
    ordinary = "test_fees.py::test_total[" + "x" * 998 + "]"
    assert len(ordinary) == 1024
    assert safe_id(ordinary) == ordinary
    larger = ordinary + "1"
    alias = safe_id(larger)
    assert alias.startswith("test_fees.py::case[redacted-long-v1-")
    assert alias != safe_id(ordinary + "2")
    assert alias == safe_id(larger)
    assert len(alias) < 120
    # A literal pytest ID cannot impersonate a generated identity.
    assert safe_id(alias) != alias
    for name in ("unusual" * 1000, "/tmp/private.py::" + larger, "x\0" + larger):
        assert "unusual" not in safe_id(name) and "private" not in safe_id(name)
        assert safe_id(name).isprintable() and len(safe_id(name)) < 128


def make_app(tmp_path, n=6000):
    p = Project(tmp_path)
    (tmp_path / "charge.py").write_text("def fee(x):\n    return x + 1\n")
    p.source(f"""import pytest
from charge import fee

@pytest.mark.parametrize("x", [1, 2], ids=["long" * {n} + c for c in "ab"])
def test_cost(x):
    assert fee(x) == x+1

def test_control():
    assert True
""")
    return p


@pytest.mark.integration
@pytest.mark.parametrize("save_opts", [(), ("--scope-trace",), ("--scope-no-case-index",)])
def test_long_ids_round_trip_and_omissions_stay_manual(tmp_path, save_opts):
    app = make_app(tmp_path)
    rec = app.save(*save_opts)
    names = [name for name in rec["run"]["selected"] if "[redacted-long-" in name]
    assert len(set(names)) == 2 and all(len(x) < 128 for x in names)
    assert app.baseline.stat().st_size < 20000
    assert app.check()["assessment"]["verdict"] == "VERIFIED"
    assert review(tmp_path, "unit")["status"] == "CURRENT"
    (tmp_path / "charge.py").write_text("def fee(x):\n    return x + 2\n")
    partial = app.check("-k", "test_control")
    assert partial["assessment"]["verdict"] == "PARTIAL"
    out = review(tmp_path, "unit")
    assert set(out["candidates"]) == set(names)
    with pytest.raises(InputError, match="manual full run"):
        check_targets(tmp_path, out["candidates"])
    for file in [app.baseline, *app.reports.glob("*.json")]:
        assert "long" * 300 not in file.read_text(encoding="utf8")


@pytest.mark.integration
def test_legacy_long_ids_are_read_only_and_keep_their_line_hits(tmp_path):
    app = make_app(tmp_path)
    saved = app.save()
    original = json.loads(app.baseline.read_bytes())
    raw = ["test_grade.py::test_cost[" + "long" * 6000 + c + "]" for c in "ab"]
    names = list(map(safe_id, raw))
    assert set(names).issubset(saved["run"]["selected"]) and names != raw
    original["structure"].pop("bounded_ids_v1")
    original.pop("checksum")
    text = json.dumps(original)
    for short, long in zip(names, raw, strict=True):
        text = text.replace(short, long)
    legacy = json.loads(text)
    legacy["checksum"] = fingerprint(legacy)
    app.baseline.write_text(json.dumps(legacy))
    previous = app.baseline.read_bytes()
    assert app.check()["assessment"]["verdict"] == "VERIFIED"
    assert app.baseline.read_bytes() == previous
    base = load(tmp_path, "unit")
    assert set(names) <= base.required
    index = base.structure["case_lines_v1"]
    assert set(names) <= set(index["observed"])
    assert set(index["visits"]["charge.py"]) == set(names)
    (tmp_path / "charge.py").write_text("def fee(x):\n    return x + 2\n")
    checked = app.check("-k", "test_control")
    assert set(checked["selection"]["candidates"]) == set(names)
    legacy["outcomes"][raw[0]] = "expected_failure"
    app.baseline.write_text(json.dumps(legacy))
    with pytest.raises(StoreError, match="baseline_invalid"):
        load(tmp_path, "unit")


def test_compact_ids_handle_both_large_parameter_ids_and_method_names():
    value = "test_length.py::test_" + "字" * 100_000
    assert len(safe_id(value)) < 128 and safe_id(value) != safe_id(value + "_")
    assert "字" not in safe_id(value)
    assert len(safe_id("x" * 1010 + "[/tmp/name]")) <= 1024
    assert "/tmp" not in safe_id("x" * 1010 + "[/tmp/name]")


@pytest.mark.integration
def test_old_alias_cannot_pass_for_a_new_literal_case(tmp_path):
    app = make_app(tmp_path)
    (tmp_path / "pytest.ini").write_text("[pytest]\npython_functions = test_* case\n")
    saved = app.save()
    long_id = next(s for s in saved["outcomes"] if "redacted-long" in s)
    literal = long_id.split("[", 1)[1].removesuffix("]")
    app.source(f"""import pytest

def test_control(): pass

@pytest.mark.parametrize("x", [1], ids=[{literal!r}])
def case(x): pass
""")
    rec = app.check()
    assert rec["assessment"]["verdict"] != "VERIFIED"
    assert safe_id(long_id) in rec["outcomes"] and long_id not in rec["outcomes"]


@pytest.mark.integration
def test_two_workers_agree_on_large_case_ids(tmp_path):
    pytest.importorskip("xdist")
    app = make_app(tmp_path)
    workers = ("-p", "xdist.plugin", "-n", "2", "--scope-xdist")
    saved = app.save(*workers)
    checked = app.check(*workers)
    assert checked["assessment"]["verdict"] == "VERIFIED"
    assert len(saved["outcomes"]) == 3
    assert (
        set(checked["outcomes"])
        == set(saved["outcomes"])
        == set(load(tmp_path, "unit").required)
    )
    assert len([k for k in saved["outcomes"] if "[redacted-long-v1-" in k]) == 2
