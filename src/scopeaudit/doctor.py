"""Read-only environment diagnostics. Never start pytest or import application code."""

from __future__ import annotations

import contextlib
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from . import __version__, issues, project
from .facts import Fact
from .gitio import InputError, git, root_path


def diagnose(repo: Path, lang: str | None = None) -> tuple[Fact, int]:
    result: Fact = {
        "version": __version__,
        "python": sys.version.split()[0],
        "lang": lang or "en",
        "status": "READY",
        "git": None,
        "pytest": None,
        "shallow": None,
        "head": None,
    }
    with contextlib.suppress(PackageNotFoundError):
        result["pytest"] = version("pytest")
    try:
        result["git"] = git(repo, "--version").decode().strip()
        root = root_path(repo)
        result["shallow"] = git(root, "rev-parse", "--is-shallow-repository").strip() == b"true"
        try:
            result["head"] = git(root, "rev-parse", "--verify", "HEAD").decode().strip()
        except InputError:
            result["head"] = None
        files = project.read_policy(root)
        cfg = project.settings(files)
        result["lang"] = lang or cfg.lang
        result["policy"] = cfg.detail()
        raw = files.get(project.BASELINE)
        result["baseline"] = None
        if cfg.baseline != "off":
            if raw is not None:
                result["baseline"] = issues.decode(raw)["mode"]
            elif cfg.baseline == "required":
                raise InputError("Required issue baseline is missing")
    except (InputError, OSError, ValueError) as e:
        result.update(status="ERROR", error=str(e))
        return result, 2
    if not result["head"] or result["shallow"]:
        result["status"] = "LIMITED"
    return result, 0


def render(d: Fact) -> str:
    zh = d["lang"] == "zh"
    lines = [
        f"ScopeAudit {d['version']} · {d['status']}",
        f"Python {d['python']} · {d['git'] or 'Git unavailable'}",
    ]
    if "error" in d:
        lines.append(str(d["error"]))
    else:
        lines.append(
            ("项目配置 " if zh else "Policy ")
            + d["policy"]["source"]
            + " · "
            + d["policy"]["fail_on"]
        )
        lines.append(("静态基线 " if zh else "Issue baseline ") + (d["baseline"] or "—"))
        if d["shallow"]:
            lines.append(
                "浅克隆，比较分支前请获取完整历史。"
                if zh
                else "Shallow clone. Fetch enough history to find the merge base."
            )
        if not d["head"]:
            lines.append(
                "尚无 HEAD，可使用 guard 保护已保存的测试。"
                if zh
                else "No HEAD. Use guard on saved tests before the first commit."
            )
    lines.append(
        "pytest "
        + (
            d["pytest"]
            or (
                "未安装，静态审查无需 pytest。"
                if zh
                else "not installed (optional for static review)."
            )
        )
    )
    return "\n".join(lines)
