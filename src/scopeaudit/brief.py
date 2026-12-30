"""Compact English review notes. Only renderer text is translated."""

from __future__ import annotations

from . import triage
from .catalog import family
from .facts import Fact


def notes(d: Fact) -> list[str]:
    out = []
    policy = d.get("policy")
    if policy:
        out.append(f"Policy from {policy['source']} at {policy['revision'][:12]}.")
    if d.get("focus"):
        out.append(f"Only {d['focus']} was checked. Cross-file moves are outside this scope.")
    if d.get("snapshot"):
        out.append("One committed snapshot was inspected. No historical comparison was made.")
        return out
    rows = [r for r in d.get("predicate_changes", []) if r["relation"] != "no_difference_found"]
    rows.sort(key=lambda r: r["relation"] != "wider")
    for row in rows[:30]:
        what = family(row["family"], "en")
        if row["family"] == "offset" and "old_bound" in row:
            what = f"Upper bound on difference: {row['old_bound']} → {row['new_bound']}"
        if row.get("helper"):
            what += f" in {row['helper']} (call site L{row['call_line']})"
        if row.get("origin") == "local_assignment":
            what += " via local assignments"
        out.append(f"{row['path']}:{row['line']} {row['test']} · {row['relation']} · {what}")
    for item in d.get("local_checks", []) + d.get("witnesses", []):
        if item.get("lost"):
            out.append(
                f"{item['path']}:{item['line']} {item['test']} · {item['example']!r} fails the old condition but passes the new one."
            )
    out.append(
        "The comparison assumes the same observation and ordinary built-in values. The examples are conditional. They have not been executed."
    )
    return out


def terminal(d: Fact) -> str:
    zh = d.get("lang") == "zh"
    b = d["baseline"]
    g = d.get("gate", {})
    start = d["base"] if d.get("guard") else d["base"][:12]
    lines = [
        f"ScopeAudit {d['status']}   {start} → {d['head'][:12]}",
        (
            f"新增 {b['new']} · 已知 {b['known']} · 忽略 {b['ignored']} · 文件 {len(d['files'])}"
            if zh
            else f"New {b['new']} · Known {b['known']} · Ignored {b['ignored']} · Files {len(d['files'])}"
        ),
    ]
    if g:
        lines.append(
            ("策略" if zh else "Policy")
            + f" {g['policy']} · "
            + ("退出码" if zh else "Exit")
            + f" {g['code']}"
        )
    if b["state"] == "different_mode":
        lines.append(
            "基线属于另一种模式，本次未抵扣。"
            if zh
            else "Baseline mode differs. No known issues were suppressed."
        )
    if b.get("unmatched"):
        lines.append(
            f"未匹配的基线记录 {b['unmatched']} 条，确认扫描范围相同后再清理。"
            if zh
            else f"Unmatched baseline entries: {b['unmatched']}. Verify the scan scope before pruning."
        )
    if guard := d.get("guard"):
        lines.append(
            f"Guard {guard['name']} · "
            + (
                f"保护 {guard['protected_files']} 个文件，产品代码变化 {len(guard['changed_products'])} 个"
                if zh
                else f"{guard['protected_files']} protected files · {len(guard['changed_products'])} product files changed"
            )
        )
    if data_delta := d.get("guard", {}).get("changed_fixtures"):
        lines.append(
            ("测试数据变化 " + str(len(data_delta)) + " 个文件")
            if zh
            else f"Test data changed in {len(data_delta)} files"
        )
    if d.get("policy_files_changed") and d.get("guard"):
        lines.append(
            "策略有变化，仍使用任务开始时的设置。"
            if zh
            else "Policy changed. Using settings saved at guard start."
        )
    elif d.get("policy_files_changed"):
        lines.append(
            "本次策略有改动。仍使用目标分支的设置。"
            if zh
            else "Policy files changed. The review uses the base settings."
        )
    if d.get("focus"):
        lines.append(("仅检查 " if zh else "Single file only: ") + d["focus"])
    policy = g.get("policy", "never")
    for x in triage.queue(d, policy)[:12]:
        pos = x["line"] or ("old@" + str(x["old_line"] or "-"))
        lines.extend(
            [
                f"[{x['severity']}] {x['rule']} {x['path']}:{pos} {x['test']}",
                "  "
                + (
                    triage.contrast(x, d.get("lang", "en")) + " · "
                    if triage.contrast(x, d.get("lang", "en"))
                    else ""
                )
                + x["message"],
            ]
        )
        if tip := x.get("repair"):
            lines.append(
                "  " + ("修复建议" if zh else "Suggested review") + " · " + tip["advice"]
            )
    if plan := d.get("triage", {}).get("plan"):
        lines.extend(
            [
                "本地生成复验计划（静态）" if zh else "Local verification plan (static)",
                "  " + plan,
            ]
        )
    if len(d["signals"]) > 12:
        lines.append(
            "使用 --json 查看全部提示。" if zh else "Use --json for the complete review."
        )
    if "witnesses" in d:
        for x in (d.get("local_checks", []) + d["witnesses"])[:12]:
            if x.get("lost"):
                prefix = "局部反例" if zh else "Conditional example"
                lines.append(
                    f"{prefix} · {x['path']}:{x['line']} · {x['test']} · {x['example']!r}"
                )
    lines.append(
        "仅做静态审查，未执行项目测试。"
        if zh
        else "Static review only. No project tests were executed."
    )
    return "\n".join(lines)
