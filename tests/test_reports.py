import json

import pytest

from .runner import Project
from .scenarios import common, edge

pytestmark = pytest.mark.integration


def test_html_uses_real_report_and_does_not_interpret_ids(tmp_path):
    p = Project(tmp_path)
    p.source(
        common
        + """@pytest.mark.parametrize("x",[1],ids=["</script><script>alert(0)</script>"])
def test_one(x): pass
"""
    )
    report = p.save("--scope-html")
    html = p.reports / (report["run_id"] + ".html")
    text = html.read_text(encoding="utf-8")
    assert "</script><script>alert(0)" not in text
    raw = text.partition('id="source">')[2].partition("</script>")[0]
    assert json.loads(raw)["report"] == report
    assert "default-src 'none'" in text
    assert "innerHTML" not in text
    assert html.name in p.output
    p.check()
    assert len(list(p.reports.glob("*.html"))) == 1


def test_report_flag_alone_is_usage_error(tmp_path):
    p = Project(tmp_path)
    p.invoke("--scope-html", code=4)
    assert not p.state.exists()


def test_failure_and_teardown_recorded_once(tmp_path):
    p = Project(tmp_path)
    p.save()
    p.source(
        common
        + """@pytest.fixture
def cleanup():
    yield
    raise ValueError()
def test_edge(cleanup): assert False
"""
    )
    r = p.check(code=1)
    assert r["assessment"]["counts"] == {"passed": 1, "teardown_error": 1}
    assert r["observed"]["errors"] == 1
    assert r["assessment"]["findings"][0]["evidence"] == [
        "setup=passed",
        "call=failed",
        "teardown=failed",
    ]


def test_collection_override_and_hidden_filter(tmp_path):
    p = Project(tmp_path)
    p.save()
    result = p.check(env={"PYTEST_ADDOPTS": "-k top"})
    assert result["run"]["context"]["selectors"] == ["-k"]
    assert result["assessment"]["verdict"] == "PARTIAL"
    assert not result["assessment"]["counts"].get("failed")
    result = p.check("-o", "python_functions=test*")
    assert result["assessment"]["reason"] == "context_mismatch"


def test_skip_setup_vs_early_stop_last_failure(tmp_path):
    p = Project(tmp_path)
    p.save()
    p.source(common + edge.replace("is True", "is False"))
    result = p.check("-x", code=1)
    assert result["assessment"]["verdict"] == "FAILED"


@pytest.mark.skipif(
    not hasattr(pytest, "SubtestReport"), reason="requires native subtest reports"
)
def test_unittest_subtests_are_not_retries(tmp_path):
    p = Project(tmp_path)
    src = """import unittest
class TestScore(unittest.TestCase):
    def test_values(self):
        for n in range(2):
            with self.subTest(n=n):
                self.assertLess(n,2)
"""
    p.source(src)
    p.save()
    r = p.check()
    assert r["assessment"]["verdict"] == "VERIFIED"
    assert list(r["run"]["subtests"].values()) == [{"passed": 2}]
    p.source(src.replace("Less(n,2)", "Less(n,1)"))
    bad = p.check(code=1)
    assert bad["assessment"]["verdict"] == "FAILED" and bad["observed"]["errors"] == 1
