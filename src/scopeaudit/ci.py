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

from . import __version__, issues, triage
from .facts import Fact
from .file_review import FileCache
from .gitdiff import review
from .gitio import InputError, git, pinned_reads, relative, resolve, root_path
from .model import timestamp
from .notices import clean
from .notices import signals as signals
from .project import BASELINE, FILES, read_policy, settings
from .review_report import html_report
from .static import ORDER


def escape_command(text: str, *, property_value: bool = False) -> str:
    text = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return text.replace(":", "%3A").replace(",", "%2C") if property_value else text


def md(value: str, limit: int = 180) -> str:
    # Keep file names and user-defined test IDs inside a literal markdown span.
    return (
        "\x60"
        + clean(value, limit)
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
    planning: bool = False,
    witness: bool = True,
    no_config: bool = False,
    no_baseline: bool = False,
    lang: str | None = None,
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
            planning=planning,
            no_config=no_config,
            no_baseline=no_baseline,
            lang=lang,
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
    for x in triage.queue(d, policy)[:limit]:
        kind = "error" if x["blocks"] else ("notice" if x["severity"] == "info" else "warning")
        props = ["title=" + escape_command("ScopeAudit · " + x["rule"], property_value=True)]
        if not x["deleted"] and len(x["path"]) <= 512:
            props.append("file=" + escape_command(x["path"], property_value=True))
            if x.get("line"):
                props.append(f"line={int(x['line'])}")
        pos = (
            (("旧行 " if d.get("lang") == "zh" else "Old line ") + str(x["old_line"]))
            if x["old_line"] and not x.get("line")
            else ""
        )
        message = " ".join(
            s
            for s in (
                clean(x["path"]) if x["deleted"] else "",
                pos,
                clean(x["test"]),
                triage.contrast(x, d.get("lang", "en")),
                x["message"],
            )
            if s
        )
        lines.append("::" + kind + " " + ",".join(props) + "::" + escape_command(message))
    return lines


def summary(d: Fact, policy: str, server: str = "", repo: str = "") -> str:
    state = d["baseline"]
    zh = d.get("lang") == "zh"

    def t(en: str, cn: str) -> str:
        return cn if zh else en

    start = d["base"] if d.get("guard") else d["base"][:12]
    title = (
        t("Policy passed", "通过当前策略"),
        t("Review required", "需要复核"),
        t("Incomplete scan", "扫描不完整"),
    )[gate(d, policy)]
    rows = [
        f"## ScopeAudit · {d['status']} · {title}",
        "",
        f"**{t('New', '新增')} {state['new']}** · {t('Known', '已知')} {state['known']} · {t('Ignored', '忽略')} {state['ignored']} · {t('Files', '涉及文件')} {len(d['files'])}",
        "",
        f"{md(start)} → {md(d['head'][:12])} · {t('Policy', '策略')} {md(policy)} · {t('Baseline', '问题基线')} {md(state['state'])}",
        "",
        t(
            "Static review. No project tests were executed. A warning does not confirm lost protection.",
            "只做静态审查。未运行项目代码，实际保护损失仍需复验。",
        ),
    ]
    guide = triage.guide(d, policy)
    if d["signals"]:
        rows += [
            "",
            t(
                f"**{guide['blocking']} blocking** · {guide['directional']} priority · Numeric examples {guide['examples']}",
                f"**触发门禁 {guide['blocking']} 条** · 优先复核 {guide['directional']} 条 · 数值示例 {guide['examples']} 个",
            ),
        ]
    if g := d.get("guard"):
        rows += [
            "",
            t("Protected workspace", "本地工作区保护")
            + " · "
            + md(g["name"])
            + " · "
            + t(
                f"{len(g['changed_products'])} product files changed",
                f"产品代码变更 {len(g['changed_products'])} 个文件",
            ),
        ]
    if inventory := d.get("inventory"):
        n = inventory["files"]
        rows += [
            "",
            t(
                f"Also checked {n} snapshot files. Known snapshot issues cannot waive new diff findings.",
                f"额外比对快照 {n} 个文件。已知记录仅抵扣快照中的同项，差异审查保持独立。",
            ),
        ]
    if (notes := d.get("annotations")) and len(d["signals"]) > notes["emitted"]:
        n = notes["emitted"]
        rows += [
            "",
            t(
                f"Showing up to {n} inline annotations. See the artifacts for all results.",
                f"行内提示已限制为 {n} 条，完整结果见报告附件。",
            ),
        ]
    if d.get("policy_files_changed"):
        rows += [
            "",
            (
                t(
                    "**Policy files changed.** The saved guard policy remains active. ",
                    "**策略文件发生更改**　仍使用任务开始时的策略。 ",
                )
                if d.get("guard")
                else t(
                    "**Policy files changed.** This review keeps the target branch settings. ",
                    "**本次包含策略文件变化**　本轮仍使用目标分支版本。 ",
                )
            )
            + ", ".join(md(f) for f in d["policy_files_changed"]),
        ]
    if state["state"] == "different_mode":
        rows += [
            "",
            t(
                "Baseline mode differs. No issues were suppressed.",
                "基线与本次审查模式不同，未隐藏任何已知问题。",
            ),
        ]
    if state["unmatched"]:
        n = state["unmatched"]
        rows += [
            "",
            t(
                f"{n} unmatched baseline entries. Check the review scope before pruning.",
                f"未匹配的基线记录 {n} 条，确认扫描范围相同后再清理。",
            ),
        ]
    remote = server + "/" + repo

    def link(path: str, ref: str, line: int | None, label: str) -> str:
        anchor = md(label + (f" L{line}" if line else ""))
        url = triage.location(remote, d[ref], path, line)
        return f"[{anchor}]({url})" if url else anchor

    if d["signals"]:
        rows += [
            "",
            t(
                "| Decision | Location | Test and rule | What to check |",
                "| 处理顺序 | 位置 | 用例及规则 | 审查建议 |",
            ),
            "|---|---|---|---|",
        ]
        for s in triage.queue(d, policy)[:50]:
            loc = []
            if s["old_line"]:
                loc.append(link(s["path"], "base", s["old_line"], t("Before", "旧")))
            if not s["deleted"] and (s["line"] or not s["old_line"]):
                loc.append(link(s["path"], "head", s["line"], t("After", "新")))
            if s.get("call_line"):
                caller = s.get("call_path") or s["path"]
                loc.append(link(caller, "head", s["call_line"], t("Caller", "调用点")))
            caption = md(s["path"]) + "<br>" + " → ".join(loc)
            note = triage.contrast(s, d.get("lang", "en"))
            message = (
                md(
                    note.replace("<=", "≤")
                    .replace(">=", "≥")
                    .replace("<", "＜")
                    .replace(">", "＞")
                )
                + "<br>"
                if note
                else ""
            ) + md(s["message"], 400)
            if tip := s.get("repair"):
                message += "<br>" + md(tip["advice"], 220)
            decision = triage.badge(s, d.get("lang", "en")) + " · " + s["severity"]
            if s.get("origin_view"):
                decision += " · " + t("Snapshot", "快照")
            rows.append(
                "| "
                + " | ".join(
                    [decision, caption, md(s["test"] or "—") + "<br>" + md(s["rule"]), message]
                )
                + " |"
            )
        if len(d["signals"]) > 50:
            rows += [
                "",
                t(
                    "Only the first 50 items are listed. The full report contains the rest.",
                    "只列前 50 条。其余提示请查看报告附件。",
                ),
            ]
    if guide.get("extra_roots_required"):
        rows += [
            "",
            t(
                "Pass the same extra test directories with --test-root when planning locally.",
                "本地复验时请通过 --test-root 传入相同的附加测试目录。",
            ),
        ]
    if plan := guide["plan"]:
        rows += [
            "",
            t(
                "**Inspect the verification plan locally.** Fetch both commits first. The plan does not run tests.",
                "**本地查看复验计划**　请先获取两个提交。以下命令不会执行项目测试。",
            ),
            "",
            "```sh",
            plan,
            "```",
            "",
        ]
    decisions = [s for s in d.get("known", []) if s.get("acceptance")]
    if decisions:
        rows.extend(["", t("#### Accepted changes", "#### 已接受的变更")])
        for item in decisions[:10]:
            decision = item["acceptance"]
            rows.append(
                "- "
                + md(item["rule"])
                + " · "
                + md(decision["reason"])
                + " · "
                + t("through ", "有效期至 ")
                + md(decision["expires"])
            )
    if d.get("acceptances", {}).get("expired"):
        rows.extend(
            ["", t("Expired approvals require a fresh review.", "例外已过期，需要重新复核。")]
        )
    if state["known"] or state["ignored"]:
        rows += [
            "",
            t(
                "Known and ignored findings are listed separately and do not block this review.",
                "已知和忽略的提示单列在附件中，不参与门禁。",
            ),
        ]
    rows += [
        "",
        t(
            "Reports are available in HTML, JSON, Markdown and SARIF.",
            "报告附件提供 HTML、JSON、Markdown 和 SARIF。",
        ),
    ]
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
        if path := s.get("call_path"):
            item["relatedLocations"] = [
                {
                    "id": 1,
                    "physicalLocation": {
                        "artifactLocation": {"uri": quote(path, safe="/")},
                        "region": {"startLine": s["call_line"]},
                    },
                }
            ]
        hits.append(item)
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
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
    repo: Path,
    base: str,
    head: str,
    *,
    merge_base: bool,
    planning: bool = False,
    extra: tuple[str, ...] = (),
    lang: str | None = None,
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
        planning=planning,
        lang=lang,
    )
    if inventory:
        other = scan(
            repo, "HEAD", head, snapshot=True, extra=extra, policy_revision=base, lang=lang
        )
        combine_inventory(d, other)
    return d


@pinned_reads
def prepare_review(
    repo: Path,
    base: str,
    head: str,
    *,
    mode: str = "pr",
    merge: bool = True,
    extra: tuple[str, ...] = (),
    lang: str | None = None,
    policy_override: str | None = None,
    limit_override: int | None = None,
    repository: str = "",
    server: str = "https://github.com",
    in_actions: bool = False,
    planning: bool = False,
) -> Fact:
    """Run the same committed review locally and under the composite action."""
    repo = root_path(repo)
    base, head = resolve(repo, base), resolve(repo, head)
    if mode not in ("pr", "diff", "snapshot"):
        raise InputError("Unknown review mode")
    if mode == "pr":
        result = review_pr(
            repo, base, head, merge_base=merge, extra=extra, lang=lang, planning=planning
        )
    else:
        result = scan(
            repo,
            "HEAD" if mode == "snapshot" else base,
            head,
            merge_base=mode == "diff" and merge,
            extra=extra,
            policy_revision=base,
            snapshot=mode == "snapshot",
            lang=lang,
        )
    policy = policy_override or result["policy"]["fail_on"]
    limit = (
        int(limit_override)
        if limit_override is not None
        else result["policy"]["max_annotations"]
    )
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
    result.update(review_mode=mode, merge_requested=merge, extra_roots=list(extra))
    result["triage"] = triage.guide(result, policy)
    if in_actions:
        result["annotations"] = {"limit": limit, "emitted": min(limit, len(result["signals"]))}
    if re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]+)?", server) and re.fullmatch(
        r"[\w.-]+/[\w.-]+", repository
    ):
        result["repository"] = server + "/" + repository

    return result


def report_files(result: Fact) -> dict[str, str]:
    """Keep JSON, SARIF, Markdown, and HTML consistent across front ends."""
    remote = result.get("repository", "")
    server, repository = (
        (remote.rsplit("/", 2)[0], "/".join(remote.rsplit("/", 2)[1:])) if remote else ("", "")
    )
    return {
        "json": json.dumps(result, ensure_ascii=True, indent=2) + "\n",
        "md": summary(result, result["gate"]["policy"], server, repository),
        "html": html_report(result),
        "sarif": json.dumps(sarif(result), indent=2) + "\n",
    }


@pinned_reads
def workflow() -> int:
    env = os.environ
    workspace = Path(env["GITHUB_WORKSPACE"]).resolve(strict=True)
    repo = (workspace / env.get("SA_PATH", ".")).resolve(strict=True)
    if not repo.is_relative_to(workspace) or root_path(repo) != repo:
        raise InputError("Expected a Git root inside the workspace")
    base = env["SA_BASE"]
    head = env["SA_HEAD"]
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
    lang = env.get("SA_LANG") or None
    result = prepare_review(
        repo,
        base,
        head,
        mode=mode,
        merge=merge,
        extra=extra,
        lang=lang,
        policy_override=env.get("SA_FAIL_ON") or None,
        limit_override=int(env["SA_LIMIT"]) if env.get("SA_LIMIT") else None,
        repository=env.get("GITHUB_REPOSITORY", ""),
        server=env.get("GITHUB_SERVER_URL", "https://github.com"),
        in_actions=True,
    )
    policy = result["gate"]["policy"]
    rc: int = result["gate"]["code"]
    limit = result["annotations"]["limit"]
    artifacts = report_files(result)
    folder = Path(
        tempfile.mkdtemp(
            prefix="scopeaudit-", dir=Path(env["RUNNER_TEMP"]).resolve(strict=True)
        )
    )
    for ext, data in artifacts.items():
        (folder / ("review." + ext)).write_text(data, encoding="utf8")
    with Path(env["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf8") as f:
        f.write(artifacts["md"])
    outputs = {
        "status": result["status"],
        "new": result["baseline"]["new"],
        "known": result["baseline"]["known"],
        "ignored": result["baseline"]["ignored"],
        "high": result["counts"]["high"],
        "findings": len(result["signals"]),
        "report-path": folder.as_posix(),
        "blocking": result["triage"]["blocking"],
        "directional": result["triage"]["directional"],
        "omitted": len(result["signals"]) - result["annotations"]["emitted"],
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
    parser.add_argument("--lang", choices=("en", "zh"))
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
            lang=args.lang,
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
