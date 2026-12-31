"""Printable, script-free summaries for Git analysis and experiments."""

from __future__ import annotations

import json
from html import escape
from typing import Any

from . import brief
from .facts import Fact
from .locale_text import translator

LABELS = {
    "LOSS": "发现可复现的测试保护差异",
    "NO_LOSS_OBSERVED": "本次样本未发现保护下降",
    "INCONCLUSIVE": "无法得出完整结论",
    "NO_CHANGES": "没有相关文件变化",
    "REVIEW": "建议复核测试变更",
    "NO_SIGNAL": "未命中弱化规则",
    "PARTIAL": "存在无法解析的文件",
}
MUT = {
    "loss": "旧测试抓住，新测试放过",
    "gain": "新测试增加了检查能力",
    "both_killed": "两组都抓住",
    "both_survived": "两组都未发现",
    "invalid": "变体无效",
    "unstable": "复跑不稳定",
    "inconclusive": "证据不足",
}
GRADE = {"high": "高优先级", "review": "待复核", "info": "信息", "unknown": "未知"}
LIMITS = {
    "prove": "只验证列出的人工故障和选定测试。即使发现差异，也可能属于预期的规格调整。两组都放过的故障可能等价，不能直接当作缺陷。",
    "diff": "静态规则按语法结构判断。未运行任何测试，不代表功能正确，也不判断修改者意图。行号以对应版本为准。",
}


OUTCOME_EN = {
    "loss": "Only the old tests caught the fault",
    "gain": "Only the new tests caught the fault",
    "both_killed": "Both caught the fault",
    "both_survived": "Neither caught the fault",
    "invalid": "Invalid mutation",
    "unstable": "Unstable replay",
    "inconclusive": "Insufficient evidence",
}


def labels(d: Fact) -> dict[str, str]:
    if d.get("lang") == "zh":
        return LABELS
    return {
        "LOSS": "Reproducible loss of fault detection",
        "NO_LOSS_OBSERVED": "No loss observed for these faults",
        "INCONCLUSIVE": "Inconclusive replay",
        "NO_CHANGES": "No relevant files changed",
        "NO_SIGNAL": "No weakening signal",
        "REVIEW": "Review test changes",
        "PARTIAL": "Incomplete review",
    }


def limits(d: Fact) -> str:
    if d.get("lang") == "zh":
        return str(LIMITS[d["command"]])
    return (
        "This result covers only the selected tests and injected faults. Some changes are intentional. An undetected mutation can be equivalent."
        if d["command"] == "prove"
        else "Static review does not execute tests or establish correctness."
    )


def evidence(x: Fact) -> str:
    parts = []
    if x.get("before"):
        parts.append(x["before"] + " → " + x.get("after", "∅"))
    if "removed" in x:
        parts.append("减少或替换 " + str(x["removed"]) + " 项")
    if x.get("occurrences"):
        parts.append("定义行 " + ", ".join(map(str, x["occurrences"])))
    if x.get("previous_path"):
        parts.append(f"{x['previous_path']} · {x['previous_test']}")
    return " · ".join(parts)


def describe(change: Fact) -> str:
    if change["family"] == "offset" and "old_bound" in change:
        op = "≤" if change["inclusive"] else "<"
        return f"差值上界 {op} {change['old_bound']} → {op} {change['new_bound']}"
    explanations = {
        "duration": "可接受的时长范围变化",
        "sequence_order": "是否检查元素顺序发生变化",
        "multiplicity": "是否检查重复次数发生变化",
        "sequence_member": "完整序列比较与单项成员检查互换",
        "scalar": "标量的接受范围变化",
        "text": "文本匹配范围变化",
        "whitespace": "把连续空白折叠为单个空格再匹配",
        "text_affix": "完整文本改为局部匹配，或反向变化",
        "key_presence": "同一字段的存在要求反转",
        "boolean": "内置函数只返回布尔值",
        "exception": "可接受的异常类型变化",
        "message": "异常消息约束变化",
    }
    label = explanations.get(str(change["family"]), str(change["family"]))
    if change.get("helper"):
        return f"辅助函数 {change['helper']} · 调用行 {change['call_line']} · {label}"
    if change.get("origin") == "local_assignment":
        return f"追踪局部赋值 · {label}"
    return label


def strategy_text(d: Fact) -> list[str]:
    t = translator(d.get("lang", "en"))
    if d["command"] == "diff":
        lines = []
        if info := d.get("baseline"):
            lines.append(
                t(
                    f"New {info['new']} · Known {info['known']} · Ignored {info['ignored']} · Baseline {info['state']}",
                    f"新增 {info['new']} · 已知 {info['known']} · 忽略 {info['ignored']} · 基线 {info['state']}",
                )
            )
            if info["state"] == "different_mode":
                lines.append(
                    t(
                        "The baseline is for another review mode. Nothing was suppressed.",
                        "当前基线属于另一种扫描模式，本次未隐藏任何记录。",
                    )
                )
        if conf := d.get("policy"):
            lines.append(
                t(
                    f"Configuration {conf['source']} · {conf['revision'][:12]} · Policy {d.get('gate', {}).get('policy', conf['fail_on'])}",
                    f"设置 {conf['source']} · {conf['revision'][:12]} · 策略 {d.get('gate', {}).get('policy', conf['fail_on'])}",
                )
            )
        if inventory := d.get("inventory"):
            lines.append(
                t(
                    f"Additional inventory: {inventory['files']} files. A snapshot never waives diff findings.",
                    f"另对比完整快照 {inventory['files']} 个文件。快照基线不会抵扣新的差异。",
                )
            )
        if d.get("policy_files_changed"):
            lines.append(
                t(
                    "The target branch policy applies to this change.",
                    "待审提交修改了配置或基线，当前按目标分支策略审查。",
                )
            )
        if d.get("focus"):
            lines.append(
                t(
                    f"Only checking {d['focus']}. Cross-file moves are excluded.",
                    f"仅审查 {d['focus']}，不分析跨文件迁移。",
                )
            )
        if d.get("snapshot"):
            return [
                *lines,
                t(
                    "Committed snapshot only. No test execution or comparison to an older revision.",
                    "当前提交的测试快照。没有比较历史版本，也没有运行测试。",
                ),
            ]
        if "witnesses" in d:
            lines.append(
                t(
                    f"Bounded model: {len(d['witnesses'])} checks · Prioritize {'Yes' if d['bounded_priority'] else 'No'}",
                    f"有限取值 · 可建模 {len(d['witnesses'])} 条 · 优先复核 {'是' if d['bounded_priority'] else '否'}",
                )
            )
        for w in d.get("witnesses", []):
            if w["lost"]:
                lines.append(
                    t(
                        f"{w['path']}:{w['line']} {w['test']} · {w['subject']} = {w['example']!r} · rejected before, now accepted",
                        f"{w['path']}:{w['line']} {w['test']} · {w['subject']} = {w['example']!r} · 旧拒绝，新接受",
                    )
                )
        for w in d.get("local_checks", []):
            if w["lost"]:
                lines.append(
                    t(
                        f"Local example · {w['path']}:{w['line']} {w['test']} · value {w['example']!r} is newly accepted. Reachability is unverified.",
                        f"局部反例 · {w['path']}:{w['line']} {w['test']} · 假如被检查值为 {w['example']!r}，原断言拒绝，新断言接受。未验证该值在真实程序中可达。",
                    )
                )
        if "directional_priority" in d:
            lines.append(
                t("Directional priority · ", "局部断言方向 · 优先复核 ")
                + (t("Yes", "是") if d["directional_priority"] else t("No", "否"))
            )
            labels = {
                "wider": t("Potential widening", "放宽候选"),
                "narrower": t("Potential narrowing", "收紧候选"),
                "mixed": t("Mixed change", "双向变化"),
                "no_difference_found": t("No difference in sampled values", "抽样未见差异"),
            }
            changes = [
                r for r in d["predicate_changes"] if r["relation"] != "no_difference_found"
            ]
            changes.sort(key=lambda r: r["relation"] != "wider")
            for change in changes[:30]:
                lines.append(
                    f"{change['path']}:{change['line']} {change['test']} · {labels[change['relation']]} · {describe(change)}"
                )
        lines.append(
            t(
                "Checks are conditional on the same observations. A missing counterexample does not prove equivalence.",
                "按分支与观察对象对齐，方向推断基于内置值模型或相同操作数假设，未验证业务可达性。没有找到差异不等于不存在差异。",
            )
        )
        return lines
    if "strategy" not in d:
        return []
    s = d["strategy"]
    lines = [
        t(
            f"Strategy · {d['runs']} processes · {d['case_reports']} test records · {d['elapsed_s']:.2f} s",
            f"候选策略 · {d['runs']} 进程 · {d['case_reports']} 条用例记录 · {d['elapsed_s']:.2f} 秒",
        )
    ]
    from .runtime import notes as runtime_notes

    lines.extend(runtime_notes(d))
    if (profile := d.get("replay_profile")) and profile["effective"] == "isolated":
        lines.append(
            t("Replay omitted optional reporter flags", "隔离复验忽略的报告选项")
            + " · "
            + ", ".join(profile["removed"])
        )
    if project := d.get("project"):
        lines.append(t("Expanded scope", "扩大范围") + " · " + str(project["counts"]))
        for item in d.get("results", []):
            if detail := item.get("project"):
                lines.append(
                    "  "
                    + item["id"]
                    + " · "
                    + detail["status"]
                    + " · "
                    + detail["attempts"][-1]["reason"]
                )
    if sr := d.get("search"):
        lines.append(
            t(
                f"Compensation search · Tried {sr['attempted']}/{sr['budget']} candidate modules · {sr['runs']} extra processes, {sr['case_reports']} records, {sr['elapsed_s']:.2f} s",
                f"补偿搜索 · 尝试 {sr['attempted']}/{sr['budget']} 个候选 · 额外 {sr['runs']} 个进程，{sr['case_reports']} 条记录，{sr['elapsed_s']:.2f} 秒",
            )
        )
        for change in d["results"]:
            if match := change.get("compensation"):
                lines.append(
                    t(
                        f"L{change['line']} · {match['status']} · {match.get('witness', 'No independent witness confirmed')}",
                        f"L{change['line']} · {match['status']} · {match.get('witness', '未确认独立替代用例')}",
                    )
                )
        lines.append(
            t(
                "The search is bounded. The local outcome and exit status remain unchanged.",
                "搜索范围外仍可能有其他测试。局部结论与退出码保留。",
            )
        )
    if s["incremental"]:
        lines.append(
            t(
                f"Cache hits {s['cache']['hits']} · Reused {s['hits_reused']} · Misses {s['cache']['misses']} · Invalid or expired {s['cache']['expired'] + s['cache']['invalid']} · Write failures {s['cache']['write_errors']}",
                f"历史命中 {s['cache']['hits']} · 实际复用 {s['hits_reused']} · 未命中 {s['cache']['misses']} · 异常或过期 {s['cache']['expired'] + s['cache']['invalid']} · 写入异常 {s['cache']['write_errors']}",
            )
        )
    if s["impact"]:
        lines.append(
            t(
                f"Selected runs {s['subset_runs']}, clean controls {s['subset_controls']}. Subsets serve as an initial screen.",
                f"选测进程 {s['subset_runs']}，其中正常对照 {s['subset_controls']}。缩小范围的结果仅作初筛。",
            )
        )
    if graphs := d.get("graphs"):
        from .graph_report import graph_summary

        lines.append(
            t(
                f"Dependency graph · {s['impact_mode']} · Reused {s['graph_history_reused']} selection records",
                f"依赖图 · {s['impact_mode']} · 已复用 {s['graph_history_reused']} 份选测记录",
            )
        )
        for key, label in (
            ("old", t("Old tests", "旧测试")),
            ("new", t("New tests", "新测试")),
        ):
            lines.append(graph_summary(label, graphs[key], d.get("lang", "en")))
    if s["fallback_runs"]:
        lines.append(
            t(
                f"Full-scope fallbacks: {s['fallback_runs']} runs",
                f"已回退到完整测试范围 {s['fallback_runs']} 次",
            )
        )
    if audit := d.get("audit"):
        lines.extend(
            [
                t(
                    f"Independent full replay · {audit['state']} · {audit['full_runs']} processes · {audit['full_case_reports']} test records · {audit['full_elapsed_s']:.2f} s",
                    f"独立完整复跑 · {audit['state']} · {audit['full_runs']} 进程 · {audit['full_case_reports']} 条用例记录 · {audit['full_elapsed_s']:.2f} 秒",
                ),
                t(
                    f"Combined runs: {audit['combined_runs']} processes. Checks include clean inventories, outcomes and failure IDs.",
                    f"包含完整复核共用 {audit['combined_runs']} 个进程。检查干净清单和变体结论，保护变化还核对失败标识。",
                ),
            ]
        )
        if audit["state"] != "MATCH":
            lines.append(
                t(
                    f"Inspect the original records. Candidate {audit['candidate_status']}, full replay {audit['full_status']}。",
                    f"请复核原始记录。候选 {audit['candidate_status']}，完整复跑 {audit['full_status']}。",
                )
            )
    return lines


def terminal(d: Fact) -> str:
    if d.get("auto"):
        from .auto_report import lines as auto_lines

        return "\n".join(auto_lines(d))
    if d.get("command") == "diff" and "signals" in d:
        return brief.terminal(d)
    lines = [
        f"ScopeAudit {d['command']}  {d['status']}  ·  {labels(d)[d['status']]}",
        d["base"][:12] + " → " + d["head"][:12],
    ]
    if d["command"] == "diff":
        lines.append(f"{len(d['files'])} files · {d['counts']}")
        for x in d["findings"][:12]:
            pos = str(x["line"]) if x["line"] else "old@" + str(x["previous_line"] or "-")
            lines.append(
                f"[{x['severity']}] {x['rule']} {x['path']}:{pos} {x['test']}  {evidence(x)}"
            )
            lines.append(f"  {x['title']} · {x['advice']}")
        if len(d["findings"]) > 12:
            lines.append("Use --json for all findings")
    else:
        lines.append(
            f"{d['target']}  {d['tested']}/{d['available']} mutations · {d['runs']} runs · {d['reason']}"
        )
        for x in d["results"]:
            lines.append(
                f"L{x['line']}:{x['column']} {x['change']}  {x.get('old', '-')} → {x.get('new', '-')}  [{x['outcome']}]"
            )
            for k in ("old", "new"):
                if ids := x.get(k + "_witnesses"):
                    lines.append("  " + k + ": " + ", ".join(ids[:3]))
        if d.get("reason") == "clean_runs_not_comparable":
            lines.append(str(d.get("clean")))
    return "\n".join([*lines, *strategy_text(d), limits(d)])


def _e(x: Any) -> str:
    return escape(str(x))


def blocks(d: Fact) -> tuple[list[tuple[str, Any]], list[str]]:
    t = translator(d.get("lang", "en"))
    rows = []
    stats: list[tuple[str, Any]]
    if d["command"] == "diff":
        stats = [
            (
                t("Files scanned", "扫描文件")
                if d.get("snapshot")
                else t("Changed files", "变动文件"),
                len(d["files"]),
            ),
            (t("High priority", "高优先级"), d["counts"]["high"]),
            (t("Review", "待复核"), d["counts"]["review"]),
            (t("Possible moves", "同体移动候选"), d["matched_moves"]),
        ]
        if info := d.get("baseline"):
            stats = [
                (
                    t("Files scanned", "扫描文件")
                    if d.get("snapshot")
                    else t("Changed files", "变动文件"),
                    len(d["files"]),
                ),
                (t("New", "新增待审"), info["new"]),
                (t("Known", "已知"), info["known"]),
                (t("Ignored", "已忽略"), info["ignored"]),
            ]
        for f in d["findings"]:
            path = _e(f["path"]) + ("::" + _e(f["test"]) if f["test"] else "")
            loc = t(
                f"Before {f['previous_line'] or '—'} → After {f['line'] or '—'}",
                f"旧 {f['previous_line'] or '—'} → 新 {f['line'] or '—'}",
            )
            rows.append(
                f'<article><small class="{f["severity"]}">{GRADE[f["severity"]]}</small> <b>{_e(f["title"])}</b><code>{path}　{loc}</code><p>{_e(evidence(f))}</p><p>{_e(f["advice"])}</p><i>{f["rule"]}</i></article>'
            )
    else:
        stats = [
            (t("Tested / available", "已测 / 可用"), f"{d['tested']} / {d['available']}"),
            (t("Confirmed losses", "确认损失"), d["counts"].get("loss", 0)),
            (t("Both caught it", "两组均抓住"), d["counts"].get("both_killed", 0)),
            (t("Test processes", "测试进程"), d["runs"]),
        ]
        clean = d.get("clean")
        sel = ", ".join(d["selector"]) or t("Default pytest scope", "默认 pytest 入口")
        text = t(
            f"<b>Both sides use the new implementation</b><code>{_e(d['target'])}</code><p>Test scope: {_e(sel)}</p>",
            f"<b>统一使用新版本的产品代码</b><code>{_e(d['target'])}</code><p>测试范围　{_e(sel)}</p>",
        )
        if clean:
            for key, label in (
                ("old", t("Old tests", "旧测试")),
                ("new", t("New tests", "新测试")),
            ):
                x = clean[key]
                text += t(
                    f"<p>{label} · Clean control: {x['passed']} passed, {x['failed']} failed, {x['skipped']} skipped {_e(x['problem'] or '')}</p>",
                    f"<p>{label} · 干净对照　{x['passed']} 通过，{x['failed']} 失败，{x['skipped']} 跳过　{_e(x['problem'] or '')}</p>",
                )
        rows.append("<article>" + text + f"<i>{_e(d['reason'])}</i></article>")
        if graphs := d.get("graphs"):
            from .graph_report import render

            rows.append(render(graphs, d.get("lang", "en")))
        for x in d["results"]:
            kind = x["outcome"]
            tone = (
                "high"
                if kind == "loss"
                else "info"
                if kind in ("gain", "both_killed")
                else "review"
            )
            text = f'<small class="{tone}">{_e((MUT if d.get("lang") == "zh" else OUTCOME_EN)[kind])}</small> <b>L{x["line"]}:{x["column"]}　{_e(x["change"])}</b>'
            for key, label in (
                ("old", t("Old tests", "旧测试")),
                ("new", t("New tests", "新测试")),
            ):
                if key not in x:
                    continue
                r = x[key + "_run"]
                text += t(
                    f"<p>{label} · {_e(x[key])}　{r['passed']} passed, {r['failed']} failed, {r['skipped']} skipped</p>",
                    f"<p>{label} · {_e(x[key])}　{r['passed']} 通过，{r['failed']} 失败，{r['skipped']} 跳过</p>",
                )
                for witness in x.get(key + "_witnesses", []):
                    text += "<code>" + _e(witness) + "</code>"
            if x.get("sources"):
                from .graph_report import SOURCES

                text += (
                    t("<p>Evidence: ", "<p>实际证据　")
                    + " → ".join(
                        _e(SOURCES.get(k, k) if d.get("lang") == "zh" else k.replace("_", " "))
                        for k in x["sources"]
                    )
                    + "</p>"
                )
                for note in x.get("selection_notes", []):
                    label = (t("Old", "旧"), t("New", "新"))[note["side"]]
                    why = {
                        "subset_not_decisive": t(
                            "Subset was inconclusive.", "选测结果不足以下结论"
                        ),
                        "paired_full_required": t(
                            "The other side required a full replay.", "另一侧结果已要求完整核对"
                        ),
                        "batch_backoff": t(
                            "An earlier selection failed. Remaining items used the full scope.",
                            "本组已有一次选测失败，后续使用全量",
                        ),
                    }.get(
                        note["reason"],
                        t(
                            "The clean subset or the projected inventory changed.",
                            "选测正常对照或投影发生变化",
                        ),
                    )
                    text += t(
                        f"<i>{label} fallback · {why}</i>", f"<i>{label}测试回退 · {why}</i>"
                    )
            if item := x.get("compensation"):
                text += t(
                    f"<h3>Compensation search · {_e(item['status'])}</h3>",
                    f"<h3>补偿搜索 · {_e(item['status'])}</h3>",
                )
                if item.get("witness"):
                    text += (
                        t(
                            "<b>A separate test also caught this fault</b><code>",
                            "<b>新增范围有独立用例也能抓住这个错误</b><code>",
                        )
                        + _e(item["witness"])
                        + "</code>"
                    )
                text += t(
                    f"<p>Candidate modules: {item['candidate_count']}, untried: {item['untried']}. The expanded result only covers the tested scope.</p>",
                    f"<p>候选模块 {item['candidate_count']} 个，未尝试 {item['untried']} 个。扩大后的结果只适用于已验证范围。</p>",
                )
                for pick in item["attempts"]:
                    text += f"<details><summary>{_e(pick['path'])} · {_e(pick['result'])}</summary><p>{_e(', '.join(pick['reasons']))}</p>"
                    for rec in pick["trace"]:
                        text += f"<code>{_e(rec['phase'])}　{_e(rec['result'])}　{_e(', '.join(rec.get('failures', [])))}</code>"
                    text += "</details>"
            if x.get("confirmed"):
                text += t(
                    "<b>✓ Confirmed in fresh copies with matching failure IDs</b>",
                    "<b>✓ 在全新副本中再次验证，失败用例一致</b>",
                )
            rows.append("<article>" + text + "</article>")
    for prop, label in (
        ("known", t("Known issues", "已知问题")),
        ("ignored", t("Ignored by policy", "规则已忽略")),
    ):
        if records := d.get(prop):
            listing = "".join(
                "<code>"
                + _e(
                    f"{item['path']} @ {item['line'] or item['old_line'] or '—'}   {item['test']} · {item['rule']}"
                )
                + "</code>"
                for item in records
            )
            rows.append(
                f"<details><summary>{label} · {len(records)}</summary>{listing}</details>"
            )
    extra = strategy_text(d)
    if extra:
        rows.insert(
            0, "<article>" + "".join("<p>" + _e(line) + "</p>" for line in extra) + "</article>"
        )
    return stats, rows


def html_report(d: Fact) -> str:
    if d.get("auto"):
        from .auto_report import render as auto_html

        return auto_html(d)
    if d.get("command") == "diff" and "signals" in d and "baseline" in d:
        from .pr_html import render

        return render(d, strategy_text(d) if d.get("lang") == "zh" else brief.notes(d))
    t = translator(d.get("lang", "en"))
    stats, rows = blocks(d)
    cards = "".join(f"<div>{_e(k)}<strong>{_e(v)}</strong></div>" for k, v in stats)
    body = "".join(rows) or t(
        "<article>No records in this scope.</article>",
        "<article>没有需要列出的记录。</article>",
    )
    return f"""<!doctype html><html lang="{t("en", "zh-CN")}"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<title>ScopeAudit · {_e(d["status"])}</title>
<style>
*{{box-sizing:border-box}}body{{background:#f2f6f5;color:#173036;margin:0;font:15px/1.65 system-ui,'Microsoft YaHei',sans-serif;overflow-wrap:anywhere}}
main{{width:min(930px,93%);margin:auto;padding-bottom:40px}}
header{{background:#102f35;color:white;padding:18px max(3.5%,calc((100% - 930px)/2));font-size:17px}}
h1{{font-size:26px;margin:25px 0 5px}}article,section,details{{border:1px solid #d9e4e1;border-radius:11px;padding:19px 22px;background:white;margin:12px 0}}
section{{display:grid;grid-template-columns:repeat(4,1fr);color:#536a6f;font-size:14px}}strong{{display:block;font-size:25px;color:#146456}}
small{{display:inline-block;border-radius:5px;padding:3px 9px;margin:0 10px 5px 0}}.review,.unknown{{background:#fff1d5;color:#845100}}.high{{color:#9c3024;background:#ffe5e2}}.info{{color:#116858;background:#e0f5ef}}
p{{margin:5px 0}}code,i{{display:block;font:14px/1.6 Consolas,monospace;color:#35635e}}i,footer{{color:#526b71;font-size:13px}}summary{{cursor:pointer}}pre{{white-space:pre-wrap;word-break:break-word}}@media(max-width:600px){{section{{grid-template-columns:1fr 1fr;gap:12px}}h1{{font-size:22px}}article{{padding:14px}}}}
</style>
<header><b>ScopeAudit</b>　 /　{_e(d["command"])}　·　v{_e(d["plugin_version"])}</header>
<main><h1>{labels(d)[d["status"]]}</h1>
<code>{_e(d["status"])}　·　{_e(d["base"][:12])} → {_e(d["head"][:12])}</code>
<section>{cards}</section>
{body}
<footer>{limits(d)}</footer>
<details><summary>{t("Full record", "查看完整记录")} · {_e(d["created_at"])}</summary><pre>{_e(json.dumps(d, indent=2, ensure_ascii=False))}</pre></details>
</main></html>"""
