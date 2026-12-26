"""Static adapters shared by CI and the editor. No pytest imports or child test runs."""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
import unicodedata
import warnings
from pathlib import Path
from uuid import uuid4

from . import __version__
from .facts import Fact
from .file_review import FileCache
from .gitdiff import review
from .gitio import InputError, relative, root_path
from .model import timestamp
from .review_report import html_report


def clean(value: str, limit: int = 400) -> str:
    return "".join(
        ch if ch.isprintable() and unicodedata.category(ch) != "Cf" else " " for ch in value
    )[:limit]


def escape_command(text: str, *, property_value: bool = False) -> str:
    text = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return text.replace(":", "%3A").replace(",", "%2C") if property_value else text


def md(value: str) -> str:
    # Keep file names and user-defined test IDs inside a literal markdown span.
    return (
        "\x60"
        + clean(value, 180)
        .replace("\x60", "ˋ")
        .replace("|", "￨")
        .replace("<", "‹")
        .replace(">", "›")
        + "\x60"
    )


def explain(row: Fact) -> str:
    names = {
        "offset": "动态数值边界",
        "duration": "时长上限或下限",
        "sequence_order": "序列顺序",
        "whitespace": "空白归一化",
        "text_affix": "固定文本片段",
        "exception": "异常类型",
        "message": "异常消息",
        "identity": "对象身份",
        "text": "文本约束",
        "scalar": "标量约束",
        "order": "大小关系",
        "membership": "成员范围",
        "tolerance": "误差范围",
    }
    return "（" + names.get(str(row["family"]), str(row["family"])) + "）"


def signals(d: Fact) -> list[Fact]:
    notes = []
    deleted = {x["path"] for x in d["files"] if x["change"] == "deleted"}
    wider = {
        (x["path"], x["test"], x["line"]): x
        for x in d.get("predicate_changes", [])
        if x["relation"] == "wider"
    }
    for f in d["findings"]:
        key = f["path"], f["test"], f.get("line")
        matched = wider.pop(key, None)
        suffix = (" · 可能放宽" + explain(matched)) if matched else ""
        notes.append(
            {
                "path": f["path"],
                "line": f.get("line"),
                "old_line": f.get("previous_line"),
                "test": f["test"],
                "rule": f["rule"],
                "severity": f["severity"],
                "priority": bool(matched or f["severity"] in {"unknown", "high"}),
                "direction": matched["family"] if matched else None,
                "message": clean(f["title"] + suffix + "。" + f["advice"]),
                "deleted": f["path"] in deleted,
            }
        )
    for (file, name, line), row in wider.items():
        notes.append(
            {
                "path": file,
                "test": name,
                "line": line,
                "old_line": row["previous_line"],
                "severity": "review",
                "rule": "wider_predicate",
                "priority": True,
                "direction": row["family"],
                "message": "局部断言可能接受更多取值" + explain(row) + "，请确认是否符合预期。",
                "deleted": False,
            }
        )
    return sorted(
        notes,
        key=lambda x: (
            ["unknown", "high", "review", "info"].index(x["severity"]),
            not x.get("priority"),
            x["path"],
            x.get("line") or 0,
        ),
    )


def scan(
    repo: Path,
    base: str,
    head: str | None,
    *,
    staged: bool = False,
    merge_base: bool = False,
    extra: tuple[str, ...] = (),
    snapshot: bool = False,
    focus: str | None = None,
    cache: FileCache | None = None,
) -> Fact:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        d = review(
            repo,
            base,
            head,
            staged=staged,
            witness=not snapshot,
            extra=extra,
            merge_base=merge_base,
            snapshot=snapshot,
            focus=focus,
            cache=cache,
        )
    d.update(
        command="diff",
        run_id=uuid4().hex,
        created_at=timestamp(),
        schema_version=1,
        plugin_version=__version__,
    )
    d["signals"] = signals(d)
    return d


def gate(d: Fact, policy: str) -> int:
    if policy not in ("never", "high", "directional", "review"):
        raise InputError("Unsupported fail-on value")
    if d["status"] == "PARTIAL":
        return 2
    return int(
        {
            "never": False,
            "high": bool(d["counts"]["high"]),
            "directional": bool(d.get("directional_priority")),
            "review": d["status"] == "REVIEW",
        }[policy]
    )


def emit_annotations(d: Fact, policy: str, limit: int = 30) -> list[str]:
    lines = []
    for x in d["signals"][:limit]:
        kind = {
            "info": "notice",
            "review": "warning",
            "unknown": "error",
            "high": "error" if policy in ("review", "high") else "warning",
        }[x["severity"]]
        props = ["title=" + escape_command("ScopeAudit · " + x["rule"], property_value=True)]
        if not x["deleted"] and len(x["path"]) <= 512:
            props.append("file=" + escape_command(x["path"], property_value=True))
            if x.get("line"):
                props.append(f"line={int(x['line'])}")
        pos = ("旧行 " + str(x["old_line"])) if x["old_line"] and not x.get("line") else ""
        message = " ".join(
            s
            for s in (
                clean(x["path"]) if x["deleted"] else "",
                pos,
                clean(x["test"]),
                x["message"],
            )
            if s
        )
        lines.append("::" + kind + " " + ",".join(props) + "::" + escape_command(message))
    return lines


def summary(d: Fact, policy: str) -> str:
    rows = [
        "## ScopeAudit · " + d["status"],
        "",
        f"比较 {md(d['base'][:12])} → {md(d['head'][:12])}。共 {len(d['files'])} 个相关文件、{len(d['signals'])} 条提示，策略 {md(policy)}。",
        "",
        "仅做静态检查。未运行拉取请求中的测试，未确认实际保护损失。",
    ]
    if d["signals"]:
        rows += ["", "| 优先级 | 规则 | 文件与行 | 测试 |", "|---|---|---|---|"]
        for s in d["signals"][:60]:
            pos = str(s["line"]) if s["line"] else "旧 " + str(s["old_line"] or "—")
            rows.append(
                "| "
                + " | ".join(
                    [
                        s["severity"],
                        md(s["rule"]),
                        md(s["path"] + " " + pos),
                        md(s["test"] or "—"),
                    ]
                )
                + " |"
            )
        if len(d["signals"]) > 60:
            rows.append("\n列表已截断，完整记录见任务附件。")
    return "\n".join(rows) + "\n"


def workflow() -> int:
    env = os.environ
    workspace = Path(env["GITHUB_WORKSPACE"]).resolve(strict=True)
    repo = (workspace / env.get("SA_PATH", ".")).resolve(strict=True)
    if not repo.is_relative_to(workspace) or root_path(repo) != repo:
        raise InputError("Expected a Git root inside the workspace")
    policy = env.get("SA_FAIL_ON", "never")
    limit = int(env.get("SA_LIMIT", "30"))
    if not 0 <= limit <= 100:
        raise InputError("Set max-annotations in 0..100")
    extra = tuple(
        relative(x.strip().rstrip("/"))
        for x in env.get("SA_TEST_ROOTS", "").splitlines()
        if x.strip()
    )
    if env.get("SA_MERGE_BASE", "true") not in ("true", "false"):
        raise InputError("Invalid merge-base")
    result = scan(
        repo,
        env["SA_BASE"],
        env["SA_HEAD"],
        merge_base=env.get("SA_MERGE_BASE", "true") == "true",
        extra=extra,
    )
    rc = gate(result, policy)
    folder = Path(
        tempfile.mkdtemp(
            prefix="scopeaudit-", dir=Path(env["RUNNER_TEMP"]).resolve(strict=True)
        )
    )
    (folder / "review.json").write_text(
        json.dumps(result, ensure_ascii=True, indent=2), encoding="utf8"
    )
    (folder / "review.html").write_text(html_report(result), encoding="utf8")
    with Path(env["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf8") as f:
        f.write(summary(result, policy))
    outputs = {
        "status": result["status"],
        "high": result["counts"]["high"],
        "findings": len(result["signals"]),
        "report-path": folder.as_posix(),
        "priority": str(result.get("directional_priority", False)).lower(),
        "gate": rc,
    }
    with Path(env["GITHUB_OUTPUT"]).open("a", encoding="utf8") as f:
        for name, v in outputs.items():
            if re.search(r"[\r\n]", str(v)):
                raise InputError("Invalid output")
            f.write(f"{name}={v}\n")
    for line in emit_annotations(result, policy, limit):
        print(line)
    print("ScopeAudit", result["status"], "findings", len(result["signals"]), "gate", rc)
    return rc


def main(argv: list[str] | None = None, *, cache: FileCache | None = None) -> int:
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--workflow", action="store_true")
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--base", default="HEAD")
    parser.add_argument("--head")
    parser.add_argument("--staged", action="store_true")
    parser.add_argument("--snapshot", action="store_true")
    parser.add_argument("--file")
    parser.add_argument("--merge-base", action="store_true")
    parser.add_argument("--test-root", action="append", default=[])
    args = parser.parse_args(argv)
    try:
        if args.workflow:
            return workflow()
        result = scan(
            args.repo,
            args.base,
            args.head,
            staged=args.staged,
            snapshot=args.snapshot,
            focus=args.file,
            cache=cache,
            merge_base=args.merge_base,
            extra=tuple(relative(x.rstrip("/")) for x in args.test_root),
        )
        print(json.dumps(result, ensure_ascii=True))
        return gate(result, "never")
    except (InputError, OSError, ValueError, KeyError, RecursionError, OverflowError) as exc:
        if args.workflow:
            print("::error title=ScopeAudit::" + escape_command(clean(str(exc))))
        else:
            print(json.dumps({"status": "ERROR", "error": str(exc)}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
