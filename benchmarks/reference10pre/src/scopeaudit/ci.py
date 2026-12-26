"""Static adapters shared by CI and the editor. No pytest imports or child test runs."""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
import warnings
from collections import Counter
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from . import __version__, issues
from .facts import Fact
from .file_review import FileCache
from .gitdiff import review
from .gitio import InputError, git, relative, resolve, root_path
from .model import timestamp
from .notices import clean
from .notices import signals as signals
from .project import BASELINE, FILES, read_policy, settings
from .review_report import html_report
from .static import ORDER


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
    policy_revision: str | None = None,
    witness: bool = True,
    no_config: bool = False,
    no_baseline: bool = False,
) -> Fact:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        d = review(
            repo,
            base,
            head,
            staged=staged,
            witness=witness and not snapshot,
            policy_revision=policy_revision,
            no_config=no_config,
            no_baseline=no_baseline,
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
            "directional": bool(d["counts"]["high"])
            if d.get("snapshot")
            else bool(d.get("directional_priority")),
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
        if policy == "directional" and (
            x.get("direction") or (x["severity"] == "high" and gate(d, policy) == 1)
        ):
            kind = "error"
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


def summary(d: Fact, policy: str, server: str = "", repo: str = "") -> str:
    state = d["baseline"]
    title = {0: "通过当前策略", 1: "需要复核", 2: "扫描不完整"}[gate(d, policy)]
    rows = [
        f"## ScopeAudit · {d['status']} · {title}",
        "",
        f"**新增 {state['new']}**　已知 {state['known']}　忽略 {state['ignored']}　涉及文件 {len(d['files'])}",
        "",
        f"{md(d['base'][:12])} → {md(d['head'][:12])}　策略 {md(policy)}　问题基线 {md(state['state'])}",
        "",
        "只做静态审查。未运行 PR 中的代码，实际保护损失仍需复验。",
    ]
    if inventory := d.get("inventory"):
        rows += [
            "",
            f"额外比对快照 {inventory['files']} 个文件。已知记录仅抵扣快照中的同项，差异审查保持独立。",
        ]
    if (notes := d.get("annotations")) and len(d["signals"]) > notes["emitted"]:
        rows += ["", f"行内提示已限制为 {notes['emitted']} 条，完整结果见报告附件。"]
    if d.get("policy_files_changed"):
        rows += [
            "",
            "**本次包含策略文件变化**　"
            + "、".join(md(f) for f in d["policy_files_changed"])
            + "。本轮仍使用目标分支版本。",
        ]
    if state["state"] == "different_mode":
        rows += ["", "基线与本次审查模式不同，未隐藏任何已知问题。"]
    valid_link = re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]+)?", server) and re.fullmatch(
        r"[\w.-]+/[\w.-]+", repo
    )
    if d["signals"]:
        rows += ["", "| 级别 | 位置 | 用例及规则 | 审查建议 |", "|---|---|---|---|"]
        for s in d["signals"][:50]:
            old = bool(s["deleted"] or (not s["line"] and s["old_line"]))
            rev = d["base"] if old else d["head"]
            line = s["old_line"] if old else s["line"]
            caption = md(("旧 " if old else "") + s["path"] + " " + str(line or "—"))
            if valid_link and re.fullmatch("[0-9a-f]{40,64}", rev):
                location = (
                    server + "/" + repo + "/blob/" + rev + "/" + quote(s["path"], safe="/")
                )
                if line:
                    location += "#L" + str(int(line))
                caption = "[" + caption + "](" + location + ")"
            rows.append(
                "| "
                + " | ".join(
                    [
                        s["severity"],
                        caption,
                        md(s["test"] or "—") + " " + md(s["rule"]),
                        md(s["message"]),
                    ]
                )
                + " |"
            )
        if len(d["signals"]) > 50:
            rows += ["", "只列前 50 条。其余提示请查看报告附件。"]
    if state["known"] or state["ignored"]:
        rows += ["", "已知和忽略的提示单列在附件中，不参与门禁。"]
    rows += ["", "报告附件提供 HTML、JSON、Markdown 和 SARIF。"]
    return "\n".join(rows) + "\n"


def sarif(d: Fact) -> Fact:
    """Offline SARIF 2.1.0. Never attach a deleted line to a different head line."""
    rules = {}
    hits = []
    for s in d["signals"]:
        k = s["rule"]
        rules[k] = {"id": k, "shortDescription": {"text": k.replace("_", " ")}}
        item: Fact = {
            "ruleId": k,
            "level": {
                "unknown": "error",
                "high": "warning",
                "review": "warning",
                "info": "note",
            }[s["severity"]],
            "message": {"text": s["message"] + " " + s["test"]},
            "partialFingerprints": {"scopeaudit/v1": s["id"]},
        }
        if s["deleted"]:
            item["message"]["text"] += " (deleted: " + s["path"] + ")"
        else:
            loc: Fact = {"artifactLocation": {"uri": quote(s["path"], safe="/")}}
            if s["line"]:
                loc["region"] = {"startLine": s["line"]}
            item["locations"] = [{"physicalLocation": loc}]
        if s["old_line"]:
            item["properties"] = {"baseLine": s["old_line"]}
        hits.append(item)
    return {
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "ScopeAudit",
                        "version": __version__,
                        "rules": list(rules.values()),
                    }
                },
                "results": hits,
            }
        ],
    }


def combine_inventory(diff: Fact, snapshot: Fact) -> None:
    """Attach a head inventory without allowing it to waive a diff finding."""

    def add_unique(field: str) -> None:
        def key(item: Fact) -> tuple[str, str, int | None, str]:
            return (item["path"], item["test"], item["line"], item["rule"])

        have = Counter(key(s) for s in diff[field])
        for s in snapshot[field]:
            if have[key(s)]:
                have[key(s)] -= 1
            else:
                diff[field].append({**s, "origin_view": "snapshot"})

    for field in ("signals", "findings", "ignored", "known"):
        add_unique(field)
    diff["inventory"] = {
        "files": len(snapshot["files"]),
        "status": snapshot["status"],
        "mode": "snapshot",
        "baseline": snapshot["baseline"],
    }
    diff["baseline"] = {
        **snapshot["baseline"],
        "scope": "pr",
        "new": sum(s["severity"] in ("high", "review") for s in diff["signals"]),
        "ignored": len(diff["ignored"]),
        "known": len(diff["known"]),
    }
    diff["counts"] = {
        level: sum(f["severity"] == level for f in diff["findings"]) for level in ORDER
    }
    diff["signals"].sort(
        key=lambda s: (s["severity"] != "unknown", ORDER[s["severity"]], not s.get("priority"))
    )
    diff["directional_priority"] = bool(
        diff["directional_priority"] or snapshot["counts"]["high"]
    )
    if snapshot["status"] == "PARTIAL":
        diff["status"] = "PARTIAL"
    elif diff["status"] != "PARTIAL" and snapshot["status"] == "REVIEW":
        diff["status"] = "REVIEW"


def review_pr(
    repo: Path, base: str, head: str, *, merge_base: bool, extra: tuple[str, ...] = ()
) -> Fact:
    """Apply the trusted baseline only in the view in which it was created."""
    files = read_policy(repo, base)
    cfg = settings(files, base)
    raw = files.get(BASELINE)
    inventory = (
        cfg.baseline != "off" and raw is not None and issues.decode(raw)["mode"] == "snapshot"
    )
    d = scan(
        repo,
        base,
        head,
        merge_base=merge_base,
        extra=extra,
        policy_revision=base,
        no_baseline=inventory,
    )
    if inventory:
        other = scan(repo, "HEAD", head, snapshot=True, extra=extra, policy_revision=base)
        combine_inventory(d, other)
    return d


def workflow() -> int:
    env = os.environ
    workspace = Path(env["GITHUB_WORKSPACE"]).resolve(strict=True)
    repo = (workspace / env.get("SA_PATH", ".")).resolve(strict=True)
    if not repo.is_relative_to(workspace) or root_path(repo) != repo:
        raise InputError("Expected a Git root inside the workspace")
    base = resolve(repo, env["SA_BASE"])
    head = resolve(repo, env["SA_HEAD"])
    mode = env.get("SA_MODE", "diff")
    if mode not in ("snapshot", "diff", "pr"):
        raise InputError("Unknown review mode")
    extra = tuple(
        relative(x.strip().rstrip("/"))
        for x in env.get("SA_TEST_ROOTS", "").splitlines()
        if x.strip()
    )
    if env.get("SA_MERGE_BASE", "true") not in ("true", "false"):
        raise InputError("Invalid merge-base")
    merge = env.get("SA_MERGE_BASE", "true") == "true"
    if mode == "pr":
        result = review_pr(repo, base, head, merge_base=merge, extra=extra)
    else:
        result = scan(
            repo,
            "HEAD" if mode == "snapshot" else base,
            head,
            merge_base=mode == "diff" and merge,
            extra=extra,
            policy_revision=base,
            snapshot=mode == "snapshot",
        )
    policy = env.get("SA_FAIL_ON") or result["policy"]["fail_on"]
    limit = int(env.get("SA_LIMIT") or result["policy"]["max_annotations"])
    if not 0 <= limit <= 100:
        raise InputError("Set max-annotations in 0..100")
    rc = gate(result, policy)
    result["gate"] = {"policy": policy, "code": rc}
    result["policy_files_changed"] = [
        p.decode("ascii")
        for p in git(
            repo,
            "diff-tree",
            "--name-only",
            "-r",
            "-z",
            "--no-renames",
            "--no-ext-diff",
            base,
            head,
            "--",
            *FILES,
        ).split(b"\0")
        if p
    ]
    result["annotations"] = {"limit": limit, "emitted": min(limit, len(result["signals"]))}
    server = env.get("GITHUB_SERVER_URL", "https://github.com")
    repository = env.get("GITHUB_REPOSITORY", "")
    if re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]+)?", server) and re.fullmatch(
        r"[\w.-]+/[\w.-]+", repository
    ):
        result["repository"] = server + "/" + repository
    brief = summary(
        result,
        policy,
        env.get("GITHUB_SERVER_URL", "https://github.com"),
        env.get("GITHUB_REPOSITORY", ""),
    )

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
        f.write(brief)
    (folder / "review.md").write_text(brief, encoding="utf8")
    (folder / "review.sarif").write_text(json.dumps(sarif(result), indent=2), encoding="utf8")
    outputs = {
        "status": result["status"],
        "new": result["baseline"]["new"],
        "known": result["baseline"]["known"],
        "ignored": result["baseline"]["ignored"],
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
