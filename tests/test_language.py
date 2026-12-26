"""Language selection must never change the policy, examples or accepted IDs."""

import json
import re
import shutil

import pytest

from scopeaudit.__main__ import main
from scopeaudit.catalog import EN, language
from scopeaudit.ci import emit_annotations, prepare_review, report_files, scan
from scopeaudit.file_review import FileCache
from scopeaudit.gitio import InputError
from scopeaudit.project import settings
from scopeaudit.static import RULES_ZH, rule_text

from .test_git_review import git


@pytest.fixture
def repo(tmp_path):
    if not shutil.which("git"):
        pytest.skip("Git required")
    path = tmp_path / "local repo"
    path.mkdir()
    git(path, "init", "-q")
    return path


def checked(repo):
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "fixture")


def test_catalog():
    assert set(EN) == set(RULES_ZH) | {"wider_predicate"}
    for key in EN:
        level, en, hint = rule_text(key, "en")
        other, zh, _ = rule_text(key, "zh")
        assert level == other and zh != en
        assert en and hint and re.search("[一-龥]", zh)
        assert not re.search("[一-龥]", en + hint)


@pytest.mark.parametrize("bad", ["", "EN", "es", "cn", "auto", 5, False, None])
def test_invalid_languages(bad):
    with pytest.raises(InputError):
        language(bad)


def test_rules_are_queryable_without_git(capsys):
    assert main(["rules", "--json"]) == 0
    assert {r["rule"] for r in json.loads(capsys.readouterr().out)["rules"]} == set(EN)
    assert main(["--lang", "zh", "rules", "generator_assert"]) == 0
    assert "生成器" in capsys.readouterr().out
    assert main(["--lang", "zh", "rules", "generator_assert", "--lang", "en"]) == 0
    assert "generator object" in capsys.readouterr().out
    with pytest.raises(InputError):
        settings({"scopeaudit.toml": b'lang = "automatic"'})


def test_cache_and_baseline_do_not_leak_language(repo, capsys):
    cfg = repo / "scopeaudit.toml"
    cfg.write_text('lang = "zh"\n')
    (repo / "test_x.py").write_text("def test_x(): assert (x for x in [])\n")
    checked(repo)
    cache = FileCache()
    zh = scan(repo, "HEAD", None, snapshot=True, cache=cache)
    en = scan(repo, "HEAD", None, snapshot=True, cache=cache, lang="en")
    assert en["cache"]["hits"] == 1
    assert zh["signals"][0]["id"] == en["signals"][0]["id"]
    assert "生成器" in zh["signals"][0]["message"]
    assert "generator" in en["signals"][0]["message"]
    assert main(["baseline", "create", "--repo", str(repo)]) == 0
    cfg.write_text('lang="en"\n')
    after = scan(repo, "HEAD", None, snapshot=True, cache=cache)
    assert after["baseline"]["known"] == 1
    assert not after["signals"] and "generator" in after["known"][0]["message"]


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_committed_review_is_reproducible(repo, lang, tmp_path, capsys):
    cfg = repo / "scopeaudit.toml"
    py = repo / "test_price.py"
    cfg.write_text('lang = "zh"\nfail_on = "directional"\n')
    py.write_text(
        "def accepts(n): return n <= 80\ndef test_x(amount): assert accepts(amount)\n"
    )
    checked(repo)
    git(repo, "tag", "base")
    py.write_text(py.read_text().replace("80", "120"))
    cfg.write_text('lang = "en"\nexclude=["**"]\nfail_on="never"\n')
    checked(repo)
    py.write_text("def broken(:")
    url = "owner/project"
    d = prepare_review(repo, "base", "HEAD", lang=lang, repository=url, in_actions=True)
    assert d["gate"] == {"policy": "directional", "code": 1}
    assert d["policy_files_changed"] == ["scopeaudit.toml"]
    assert prepare_review(repo, "base", "HEAD")["lang"] == "zh"
    out = tmp_path / "report"
    argv = [
        "pr",
        "--repo",
        str(repo),
        "--base",
        "base",
        "--out",
        str(out),
        "--lang",
        lang,
        "--repository",
        url,
        "--json",
    ]
    assert main(argv) == 1
    q = json.loads(capsys.readouterr().out)
    assert q["signals"] == d["signals"] and q["gate"] == d["gate"]
    files = report_files(d)
    assert set(files) == {"html", "json", "md", "sarif"}
    for ext in files:
        assert (out / ("review." + ext)).is_file()
    assert "81" in files["md"] and "81" in emit_annotations(d, "directional")[0]
    if lang == "en":
        assert "Reachability is unverified" in files["md"]
        assert not re.search("[一-龥]", files["html"] + files["md"])
    else:
        assert "取值为 81" in files["html"] and "旧检查拒绝" in files["md"]
    assert "https://github.com/owner/project/blob/" in files["md"]
    assert main(argv) == 2
    assert json.loads((out / "review.json").read_bytes()) == q


def test_demo_can_run_outside_a_project(repo, tmp_path, capsys):
    folder = tmp_path / "demo"
    assert main(["demo", "--lang", "zh", "--out", str(folder), "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["demo"] and d["gate"]["code"] == 1
    assert [d["baseline"][x] for x in ("new", "known", "ignored")] == [2, 1, 1]
    assert not list(repo.glob("*.py"))
    assert "复核" in (folder / "review.html").read_text(encoding="utf8")


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_inventory_report_localizes_without_editing_ids(tmp_path, lang):
    from .runner import Project
    from .scenarios import common

    p = Project(tmp_path)
    p.source(common + "def test_example(): assert True\n")
    r = p.save("--scope-html", "--scope-lang", lang)
    html = (p.reports / (r["run_id"] + ".html")).read_text(encoding="utf8")
    assert r["lang"] == lang
    assert json.loads(html.split('id="source">')[1].split("</script>")[0])["report"] == r
    if lang == "en":
        assert not re.search("[一-龥]", html)
        assert "Execution details" in html and "Required" in p.output
    else:
        assert "执行明细" in html and "必查" in p.output


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_evaluation_report_language(lang, tmp_path, capsys):
    assert main(["evaluate", "--lang", lang, "--out", str(tmp_path)]) == 0
    html = next(tmp_path.glob("*.html")).read_text(encoding="utf8")
    assert ("Test weakening evaluation" if lang == "en" else "测试弱化检测评测") in html
    assert "ScopeAudit" in capsys.readouterr().out


def test_dynamic_report_language_and_html_escaping():
    from scopeaudit.review_report import html_report, terminal

    d = {
        "command": "prove",
        "plugin_version": "1.0.0",
        "status": "LOSS",
        "lang": "en",
        "base": "old",
        "head": "new",
        "counts": {"loss": 1},
        "tested": 1,
        "available": 1,
        "runs": 4,
        "case_reports": 4,
        "elapsed_s": 1.1,
        "strategy": {"incremental": False, "impact": False, "fallback_runs": 0},
        "selector": ["test_one.py"],
        "target": "mod.py",
        "reason": "repeatable_counterexample",
        "created_at": "t",
        "results": [
            {
                "line": 1,
                "column": 2,
                "outcome": "loss",
                "change": "<script>bad</script>",
                "confirmed": True,
            }
        ],
    }
    assert "Reproducible loss" in terminal(d)
    page = html_report(d)
    assert "<script>bad" not in page
    assert "Confirmed" in page and not re.search("[一-龥]", page)
    d["lang"] = "zh"
    assert "可复现" in html_report(d) and "可复现" in terminal(d)
