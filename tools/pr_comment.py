"""Preview or explicitly update one bot-owned PR comment. Does not execute PR code."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import quote

MARKER = "<!-- scopeaudit:review:v1 -->"
REVISION = re.compile("[0-9a-f]{40}|[0-9a-f]{64}")


def text(value: object) -> str:
    clean = "".join(c if c.isprintable() else " " for c in str(value))[:160]
    return (
        "`"
        + clean.replace("`", "ˋ")
        .replace("|", "￨")
        .replace("<", "‹")
        .replace(">", "›")
        .replace("@", "＠")
        + "`"
    )


def render(review: dict[str, Any], repo: str, head: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_-]*/[a-zA-Z0-9_.-]+", repo) or repo.split("/")[
        -1
    ] in (".", ".."):
        raise ValueError("Invalid repository name")
    if (
        not REVISION.fullmatch(head)
        or head != review.get("head")
        or not REVISION.fullmatch(review.get("base", ""))
    ):
        raise ValueError("Expected pinned revisions and the current PR head")
    if (
        review.get("review_mode") != "pr"
        or review.get("snapshot")
        or review.get("command") != "diff"
    ):
        raise ValueError("A committed static PR review is required")
    url = f"https://github.com/{repo}"
    if review.get("repository", url) != url:
        raise ValueError("Mismatched report repository")
    zh = review["lang"] == "zh"

    def t(en, cn):
        return cn if zh else en

    gate = review["gate"]["code"]
    label = {
        0: t("Policy passed", "策略通过"),
        1: t("Review required", "需要复核"),
        2: t("Incomplete", "检查未完成"),
    }[gate]
    signals = review["signals"]
    if gate == 0 and review.get("status") == "REVIEW":
        label = t("Review suggested · non-blocking", "建议复核 · 不阻断合并")
    first = review["triage"]["review_first"]
    rows = [
        MARKER,
        "### ScopeAudit · " + label,
        "",
        f"[{head[:12]}]({url}/commit/{head}) · "
        + text(review["gate"]["policy"])
        + " · "
        + t("New ", "新增 ")
        + str(int(review["baseline"]["new"]))
        + " · "
        + t("Known ", "已知 ")
        + str(int(review["baseline"]["known"])),
        "",
        t("Static review only. No tests were executed.", "仅静态审查，未执行项目测试。"),
    ]
    order = sorted(
        signals,
        key=lambda s: (
            s["severity"] != "unknown",
            first.index(s["id"]) if s["id"] in first else len(first),
        ),
    )
    ids = []
    for s in order[:8]:
        path = s["path"]
        if (
            not isinstance(path, str)
            or any(c in {"", ".", ".."} for c in path.split("/"))
            or len(path) > 1024
        ):
            continue
        hint = s["message"]
        if s.get("bounds"):
            hint = " → ".join(s["bounds"]) + " · " + hint
        advice = {
            "sequence_member": t(
                "Would an extra or duplicate item be valid?",
                "如果多返回一项或出现重复值，结果仍然合法吗？",
            ),
            "sequence_order": t(
                "Is the return order part of the contract?", "接口是否还保证返回顺序？"
            ),
            "multiplicity": t(
                "Should duplicates fail this test?", "有重复项时测试应当失败吗？"
            ),
            "mapping_subset": t(
                "Which fields must still be present?", "哪些字段仍然必不可少？"
            ),
            "tolerance": t("What justifies the new tolerance?", "容差放宽的依据是什么？"),
        }.get(s.get("direction"))
        if re.fullmatch(r"[0-9a-f]{64}", s.get("id", "")):
            ids.append((s["rule"], s["id"]))
        links = []
        for ref, line, caption, source in (
            (review["base"], s["old_line"], t("Before", "旧"), path),
            (head, s["line"], t("After", "新"), path),
            (head, s.get("call_line"), t("Caller", "调用点"), s.get("call_path") or path),
        ):
            if (
                not line
                or not isinstance(source, str)
                or len(source) > 1024
                or any(x in {"", ".", ".."} for x in source.split("/"))
            ):
                continue
            loc = quote(source, safe="/")
            if len(loc) > 900:
                continue
            links.append(f"[{caption} L{int(line)}]({url}/blob/{ref}/{loc}#L{int(line)})")
        rows.extend(
            [
                "",
                "- " + text(s["rule"]) + " · " + text(path) + " " + " · ".join(links),
                "  " + text(hint),
                *(["", "  " + advice] if advice else []),
            ]
        )
    if len(signals) > 8:
        rows.extend(
            [
                "",
                t(
                    "See the Action artifacts for the complete report.",
                    "其余提示见 Action 的完整报告。",
                ),
            ]
        )
    if review.get("triage", {}).get("plan"):
        # Construct commands from validated object IDs only. Never echo an
        # arbitrary command string from a report into an actionable block.
        rows.extend(
            [
                "",
                t(
                    "Preview candidate faults locally with both commits available.",
                    "在有这两个提交的本地仓库中预览候选故障。",
                ),
                "",
                "```sh",
                f"scopeaudit prove --auto --base {review['base']} --head {head}",
                "```",
            ]
        )
    if ids:
        rows.extend(
            [
                "",
                "<details><summary>" + t("Finding IDs for review", "复核编号") + "</summary>",
                "",
            ]
        )
        rows.extend("- " + text(rule) + " · " + text(ident) for rule, ident in ids)
        rows.extend(
            [
                "",
                t(
                    "Use a reason and an expiry in the base policy for an intentional change.",
                    "若决定接受某项改动，请在目标分支策略中注明理由和截止日期。",
                ),
                "",
                "</details>",
            ]
        )
    return "\n".join(rows)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def api(path: str, method: str = "GET", body: dict | None = None) -> Any:
    token = os.environ.get("SCOPEAUDIT_GITHUB_TOKEN", "")
    if not token:
        raise ValueError("Set SCOPEAUDIT_GITHUB_TOKEN for the explicit publish step")
    if not path.startswith("/repos/") or ".." in path.split("/"):
        raise ValueError("Invalid API path")
    req = urllib.request.Request(
        "https://api.github.com" + path,
        data=json.dumps(body).encode() if body else None,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "User-Agent": "ScopeAudit-PR-review",
        },
    )
    with urllib.request.build_opener(NoRedirect).open(req, timeout=20) as r:
        return json.load(r)


def sync(
    review: dict, repo: str, pr: int, head: str, *, publish: bool = False, request=api
) -> str:
    body = render(review, repo, head)
    if pr < 1:
        raise ValueError("Invalid pull request number")
    if not publish:
        return body
    prefix = f"/repos/{repo}"
    endpoint = f"{prefix}/issues/{pr}/comments"
    own = []
    for page in range(1, 11):
        batch = request(endpoint + f"?per_page=100&page={page}")
        own.extend(
            r
            for r in batch
            if r.get("user", {}).get("type") == "Bot"
            and r["user"].get("login") == "github-actions[bot]"
            and (r.get("body") or "").startswith(MARKER + "\n")
        )
        if len(batch) < 100:
            break
    else:
        raise ValueError("Too many comments to identify an existing review")
    if len(own) > 1:
        raise ValueError("Multiple ScopeAudit comments already present")
    live = request(f"{prefix}/pulls/{pr}")
    if (
        live["state"] != "open"
        or live["head"]["sha"] != head
        or live["base"]["sha"] != review["policy"]["revision"]
    ):
        return "Stale review or closed PR. No comment written."
    if own:
        if own[0]["body"] == body:
            return "Already current"
        request(f"{prefix}/issues/comments/{int(own[0]['id'])}", "PATCH", {"body": body})
        return "Updated"
    request(endpoint, "POST", {"body": body})
    return "Created"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("--review", type=Path, required=True)
    p.add_argument("--repo", required=True)
    p.add_argument("--pr", type=int, required=True)
    p.add_argument("--head", required=True)
    p.add_argument(
        "--publish", action="store_true", help="write one pinned review as github-actions[bot]"
    )
    args = p.parse_args()
    try:
        if args.review.stat().st_size > 32 * 1024 * 1024:
            raise ValueError
        print(
            sync(
                json.loads(args.review.read_bytes()),
                args.repo,
                args.pr,
                args.head,
                publish=args.publish,
            )
        )
        return 0
    except (OSError, ValueError, KeyError, TypeError, RecursionError, OverflowError):
        print(
            "No completion confirmation. Check the report, revisions, bot token and permissions.",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
