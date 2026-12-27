"""Readable evidence for a plan or trusted replay without embedding source code."""

from __future__ import annotations

import json
from html import escape

from .facts import Fact
from .locale_text import translator
from .pr_html import STYLE

WHY = {
    "integer_contrast": ("integer accepted only by the edited check", "仅新断言接受的整数"),
    "direct_call": ("direct call", "直接调用"),
    "transitive_call": ("transitive call", "间接调用"),
    "changed_assertion": ("call in the edited check", "调用位于变更断言中"),
    "changed_module": ("implementation file changed", "产品文件有修改"),
    "input_at_boundary": ("test literal matches a comparison boundary", "用例常量命中比较边界"),
    "matching_operator": ("operator matches the alert", "算子与警告相关"),
    "no_supported_target": ("no supported mutation was resolved", "没有找到可复验的代码位置"),
    "no_shared_test_file": ("no shared test file", "两侧没有相同的测试文件"),
    "unreadable_test": ("could not parse test", "无法解析测试"),
}


def lines(d: Fact) -> list[str]:
    t = translator(d["lang"])
    a = d["auto"]
    plan = d["mode"] == "plan"
    result = [f"ScopeAudit prove --auto · {d['status']} · {d['base'][:12]} → {d['head'][:12]}"]
    if g := d.get("guard"):
        result.append(
            t(
                f"Guard {g['name']} · Python files and root test configuration only. Fixture data is omitted.",
                f"任务 {g['name']} · 仅含 Python 文件和根目录测试配置，未复制数据文件。",
            )
        )
        result.append("--expect-plan " + g["plan_id"])
    if plan:
        result.append(
            t(
                "Static plan only. No repository code was executed.",
                "仅静态规划，未执行仓库代码。",
            )
        )
        if a["selected"]:
            result.append(
                t(
                    "Review both test snapshots and dependencies in isolation before using --trust.",
                    "在隔离环境检查两侧测试、实现及依赖后，才可使用 --trust。",
                )
            )
    else:
        result.append(
            t(
                f"{d['tested']} mutations · {d['runs']} processes · {d['compensated']} compensated",
                f"{d['tested']} 个故障 · {d['runs']} 个进程 · {d['compensated']} 条有补偿",
            )
        )
    result.append(
        t(
            f"Selected {len(a['selected'])}/{a['candidate_count']} · {a['group_count']} paired groups · {a['order']}",
            f"选中 {len(a['selected'])}/{a['candidate_count']} · {a['group_count']} 组配对复验 · {a['order']}",
        )
    )
    if a.get("stop_on_loss"):
        omitted = d.get("skipped_after_loss", 0)
        result.append(
            t("Stop at the first repeatable local loss.", "首个可重复的局部损失确认后停止。")
        )
        if omitted:
            result.append(
                t(
                    f"Skipped {omitted} planned faults. The list below is the plan, not execution coverage.",
                    f"尚有 {omitted} 个计划内故障未执行。下方列出的是规划清单。",
                )
            )
    for i, row in enumerate(a["selected"], 1):
        reasons = ", ".join(t(*WHY[k]) for k in row["reasons"])
        if vals := row.get("return_values"):
            reasons += f" · {vals[0]} → {vals[1]}"
        result.extend(
            [
                f"{i}. {row['target']}:{row['line']}:{row['column']} · {row['function']} · {row['change']}",
                "  " + reasons,
                "  " + ", ".join(row["selectors"]),
            ]
        )
    if a["unplanned"] or a["truncated"] or a["unreadable"]:
        result.append(
            t(
                f"{len(a['unplanned'])} unplanned findings · {len(a['unreadable'])} unreadable files · truncated: {a['truncated']}",
                f"未选 {len(a['unplanned'])} 条 · 不可读 {len(a['unreadable'])} 个文件 · 达到上限 {a['truncated']}",
            )
        )
    if not a["selected"]:
        result.append(
            t(
                "No eligible target. This is not a passing verification. Inspect the diff or specify --target manually.",
                "未找到可验证目标，无法判定。请检查差异或手动指定 --target。",
            )
        )
    for item in a["unresolved"][:8]:
        result.append(f"{item['path']} · {item['test']} · " + t(*WHY[item["reason"]]))
    for group in d["groups"]:
        result.append(f"{group['target']} · {group['status']} · {group['reason']}")
        for key, z in group.get("clean", {}).items():
            result.append(
                f"  {key} · "
                + t(
                    f"{z['passed']} clean passes, {z['failed']} failures",
                    f"干净对照 {z['passed']} 通过，{z['failed']} 失败",
                )
            )
        for m in group["results"]:
            result.append(
                f"  L{m['line']} · {m['change']} · {m.get('old', '?')} → {m.get('new', '?')} · {m['outcome']}"
            )
            for test in m.get("old_witnesses", [])[:3]:
                result.append("    " + t("Old failure: ", "旧测试失败　") + test)
            if comp := m.get("compensation"):
                result.append("    " + comp["status"] + " · " + str(comp.get("witness") or "—"))
        if group.get("audit"):
            result.append("  " + t("Full audit", "全量复核") + " · " + group["audit"]["state"])
    result.append(
        t(
            "Only selected scopes and faults are covered. A compensating test does not erase a local loss.",
            "仅覆盖所选测试和故障。找到补偿用例仍保留局部保护损失结论。",
        )
    )
    return result


def render(d: Fact) -> str:
    t = translator(d["lang"])
    content = lines(d)
    title = escape(content[0])
    body = "".join("<p>" + escape(s) + "</p>" for s in content[1:])
    return f"""<!doctype html><html lang="{t("en", "zh-CN")}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
<title>{title}</title><style>{STYLE}article p{{white-space:pre-wrap}}</style></head>
<body><header><div class="bar"><b>ScopeAudit</b>{t("Verification plan", "自动复验")} · {escape(d["plugin_version"])}</div></header>
<main><h1>{escape(d["status"])}</h1><code>{title}</code><article>{body}</article>
<details><summary>{t("Evidence and rankings (JSON)", "原始证据和排序依据 (JSON)")}</summary><pre>{escape(json.dumps(d, indent=2, ensure_ascii=False))}</pre></details></main></body></html>"""
