"""Readable evidence for a plan or trusted replay without embedding source code."""

from __future__ import annotations

import json
from html import escape

from .facts import Fact
from .locale_text import translator
from .pr_html import STYLE

WHY = {
    "contrast_fault": ("paired candidate", "成对故障候选"),
    "profile_effect": (
        "operation would affect earlier observations only",
        "操作预计只改变旧侧观测",
    ),
    "branch_effect": ("guard outcomes differ across suites", "两侧分支走向不同"),
    "structural_edit": ("syntax change at a shared site", "共同执行位置的结构变更"),
    "static_kept": ("reserved preview choice", "保留静态候选"),
    "matched_literal": ("literal from the changed test", "命中变更测试中的常量"),
    "observed_output": ("observed output producer", "实测断言值来源"),
    "traced": ("observed call", "实测调用"),
    "return_flow": ("forwarded return value", "返回值转发"),
    "input_flow": ("argument or output perturbation", "输入或输出扰动"),
    "nested_call": ("nested call path", "嵌套调用路径"),
    "receiver_dispatch": ("concrete receiver", "实际接收对象"),
    "class_attribute": ("class attribute", "类属性"),
    "callable_alias": ("local alias", "局部别名"),
    "option_guard": ("option guard", "参数条件"),
    "controls_option": ("controls an option", "控制选项"),
    "type_guard": ("type guard", "类型条件"),
    "read_back": ("field read by a test", "测试读取的字段"),
    "precondition": ("precondition", "前置条件"),
    "single_side": ("earlier check only", "单侧检查点"),
    "lost_line": ("no later line hit in this scope", "新侧范围内未覆盖该行"),
    "lost_edge": ("earlier transition absent in later run", "执行路径差异"),
    "shared_alternative": ("shared line on a divergent path", "分歧路径中的共同执行行"),
    "paired_probe": ("reserved for paired replay", "为双侧复验预留"),
    "prior_execution": ("covered by earlier check", "旧检查覆盖"),
    "coverage_ranked": ("ranked by execution", "实测排序"),
    "observed_expression": ("observed expression", "实测表达式"),
    "line_reached": ("line reached on both clean sides", "两侧无故障运行均命中此行"),
    "predicate_contrast": ("fault derived from the edited check", "由变更约束推导候选故障"),
    "fixture": ("pytest fixture", "pytest 依赖注入"),
    "annotation": ("type annotation", "类型注解"),
    "factory": ("factory result", "工厂函数返回值"),
    "inherited": ("inherited method", "继承方法"),
    "instance_attribute": ("instance attribute", "实例属性"),
    "property": ("property getter", "属性读取"),
    "callback": ("exception callback", "异常回调"),
    "slice": ("backward data flow", "反向数据流"),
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


def replay_notes(d: Fact) -> list[str]:
    t = translator(d["lang"])
    a = d["auto"]
    result = []
    if (profile := a.get("replay_profile")) and profile["effective"] == "isolated":
        result.append(
            t(
                "Isolated replay omits reporting options only for these trials",
                "仅本次隔离回放忽略报告选项",
            )
            + " · "
            + ", ".join(profile["removed"])
        )
    if trace := a.get("trace"):
        if trace.get("problem"):
            result.append(t("Discovery could not run", "追踪未完成") + " · " + trace["problem"])
        if trace.get("missing"):
            result.append(t("Missing import", "缺少模块") + " · " + ", ".join(trace["missing"]))
    missing = set()
    for group in d["groups"]:
        for control in group.get("clean", {}).values():
            missing.update(control.get("missing", []))
    if missing:
        result.append(
            t("Unavailable imports in clean tests", "干净对照缺少模块")
            + " · "
            + ", ".join(sorted(missing)[:8])
        )
    if project := d.get("project"):
        result.append(
            t("Expansion", "扩大复验")
            + " · "
            + project["order"]
            + f" · {project['attempted']}/{project['limit']}"
        )
        for step in project["steps"]:
            result.append(
                f"  #{step['rank']} {step['operator']} · {step['status']} · {step['runs']} "
                + t("test processes", "个测试进程")
            )
    return result


def lines(d: Fact) -> list[str]:
    t = translator(d["lang"])
    a = d["auto"]
    plan = d["mode"] == "plan"
    command = "guard prove" if d.get("guard") else "prove --auto"
    start = d["base"] if d.get("guard") else d["base"][:12]
    feature = t("Experimental automatic verification", "自动化动态验证（实验性功能）")
    result = [f"ScopeAudit {command} · {d['status']} · {start} → {d['head'][:12]}"]
    result.append(feature)
    result.extend(replay_notes(d))
    if trace := a.get("trace"):
        result.append(
            t("Paired discovery runs ", "成对调用追踪进程 ")
            + str(trace["runs"])
            + " · "
            + trace["state"]
        )
        if trace.get("earlier_paths"):
            result.append(
                t(
                    "Earlier paths only for removed files. No comparable execution.",
                    "已删除文件仅有旧侧路径，没有可比的新侧执行。",
                )
            )
            for item in trace["earlier_paths"][:6]:
                result.append("  " + " → ".join(item["chain"]))
        if trace.get("state") == "observed":
            result.append(
                t(
                    "Earlier-only locations / lost lines / graph edges",
                    "单侧位置 / 覆盖减少行 / 调用边",
                )
                + "  "
                + " / ".join(
                    str(trace.get(k, 0))
                    for k in ("one_sided_locations", "uncovered_lines", "edge_count")
                )
            )
            if trace.get("single_side"):
                result.append(
                    t(
                        "Coverage differences guide the search. They do not establish protection loss.",
                        "覆盖差异仅用于定位，不能据此确认保护损失。",
                    )
                )
    if retention := a.get("static_retention"):
        result.append(
            t("Static slots / eligible / kept", "静态预留 / 可用 / 保留")
            + "  "
            + " / ".join(str(retention[n]) for n in ("requested", "eligible", "kept"))
        )
    if (a.get("trace") or {}).get("effect_limit"):
        result.append(
            t(
                "Operation profiling reached its cap and was discarded.",
                "操作采样触及上限，本轮已弃用。",
            )
        )
    if (a.get("trace") or {}).get("filtered_pairs"):
        n = a["trace"]["filtered_pairs"]
        result.append(
            t(
                f"Excluded {n} pairs outside the observed trace. This narrows the sample.",
                f"追踪时未命中的 {n} 个组合已排除，结论仅覆盖采样范围。",
            )
        )
    if runner := a.get("launcher"):
        result.append(
            t("Launcher", "进程启动方式")
            + " · "
            + runner["mode"]
            + " · "
            + str(runner["forks"])
            + t(" forks", " 个派生进程")
        )
    if a.get("parallel"):
        result.append(t("Old and new tests may run concurrently.", "新旧测试可能并行执行。"))
    if blockers := a.get("replay_blockers"):
        result.append(
            t("Replay scope blocked by ", "所选复验范围受限于 ") + ", ".join(blockers)
        )
        if a.get("source_scope") == "repository" and set(blockers) <= {
            "size_limit",
            "special_entries",
            "file_count",
        }:
            result.append(
                t(
                    "Inspect the data dependencies before previewing --python-only with optional --fixture-root.",
                    "请先检查数据依赖，再用 --python-only 和可选的 --fixture-root 预览较小范围。",
                )
            )
    if ndata := a.get("test_data_changes"):
        result.append(
            t(
                f"Test data files also changed ({ndata}). Results may reflect those changes.",
                f"另有 {ndata} 个测试数据文件发生变化，复验结果可能受其影响。",
            )
        )
    if a.get("source_scope") == "python_and_selected_data":
        result.append(
            t(
                "Restricted Python snapshot with declared test data only.",
                "受限快照仅含 Python、测试配置与声明的数据。",
            )
        )
    if g := d.get("guard"):
        if g.get("fixture_roots"):
            result.append(
                t("Selected data files ", "已选择数据文件 ") + str(g["fixture_count"])
            )
        else:
            result.append(
                t(
                    f"Guard {g['name']} · Python files and root test configuration only. Fixture data is omitted.",
                    f"任务 {g['name']} · 仅含 Python 文件和根目录测试配置，未复制数据文件。",
                )
            )
        if g.get("changed_fixtures"):
            result.append(
                t(
                    "The two suites also differ in their fixture data.",
                    "两组测试使用的数据文件也有变化。",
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
        reasons = ", ".join(t(*WHY.get(k, (k, k))) for k in row["reasons"])
        if row.get("preview_rank"):
            reasons += t(" · preview #", " · 静态第 ") + str(row["preview_rank"])
        if chain := row.get("chain"):
            reasons += " · " + " → ".join(chain)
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
            if expansion := m.get("project"):
                result.append(
                    "    "
                    + t("Expanded scope", "扩大范围")
                    + " · "
                    + expansion["status"]
                    + " · "
                    + expansion["attempts"][-1]["reason"]
                )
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
    a = d["auto"]
    plan = d["mode"] == "plan"
    content = lines(d)
    state = d["status"]
    title = escape(content[0])
    heading = {
        "PLANNED": t("Verification plan ready", "复验计划已生成"),
        "LOSS": t("A local loss was reproduced", "已复现局部保护损失"),
        "NO_LOSS_OBSERVED": t("No loss observed in this sample", "本次抽样未观察到损失"),
        "INCONCLUSIVE": t("More evidence is needed", "证据不足，尚不能判定"),
    }[state]
    subtitle = (
        t(
            "This plan has not executed any tests. Review both suites and dependencies before trusted replay.",
            "仅静态规划，未执行任何测试。请先检查两组测试、实现和依赖。",
        )
        if plan
        else t(
            "Old and new tests face the same implementation and the same injected fault.",
            "新旧测试面对相同实现和同一个注入故障。",
        )
    )
    tone = "bad" if state == "LOSS" else "warn" if state == "INCONCLUSIVE" else ""
    stats = (
        [
            (t("Planned", "计划复验"), len(a["selected"])),
            (t("Possible pairs", "候选组合"), a["candidate_count"]),
            (t("Processes", "测试进程"), d["runs"]),
            (t("Unplanned findings", "未纳入提示"), len(a["unplanned"])),
        ]
        if plan
        else [
            (t("Local losses", "局部损失"), d["counts"].get("loss", 0)),
            (t("Compensated", "已找到补偿"), d["compensated"]),
            (t("Attempted pairs", "已试验组合"), d["tested"]),
            (t("Processes", "测试进程"), d["runs"]),
        ]
    )
    boxes = "".join(f"<div>{k}<strong>{v}</strong></div>" for k, v in stats)

    outcomes = {
        "killed": t("caught", "拦截"),
        "survived": t("passed", "放过"),
        "not_exercised": t("not reached", "未执行到"),
    }

    def label(s: str) -> str:
        return escape(outcomes.get(s, s))

    pieces = []
    for g in d["groups"]:
        status = escape(g["status"])
        titlebar = "high" if status == "LOSS" else "review" if status == "INCONCLUSIVE" else ""
        selector = escape(", ".join(g["selector"]))
        section = [
            f'<article class="{titlebar}"><div class="top"><b>{status}</b><span>{escape(g["target"])}</span></div><h3>{selector}</h3>'
        ]
        if clean := g.get("clean"):
            passed = f"{clean['old']['passed']} / {clean['new']['passed']}"
            section.append(
                "<p class='meta'>"
                + t("Clean passes · old / new ", "无故障对照通过 · 旧 / 新 ")
                + passed
                + "</p>"
            )
        for m in g["results"]:
            where = "L" + str(m["line"])
            witness = escape(", ".join(m.get("old_witnesses", [])[:2]))
            change = escape(m["change"])
            for candidate in a["selected"]:
                if (
                    candidate["target"] == g["target"]
                    and candidate["line"] == m["line"]
                    and candidate["selectors"] == g["selector"]
                    and candidate.get("return_values")
                    and m["operator"] == "integer-return"
                ):
                    change += " · " + " → ".join(str(v) for v in candidate["return_values"])
                    break
            section.append(
                f'<p class="idea"><strong>{where}　{change}</strong>　{t("Old", "旧测试")} {label(m.get("old", "unavailable"))} → {t("New", "新测试")} {label(m.get("new", "unavailable"))}</p>'
            )
            if m.get("confirmed") and m["outcome"] == "loss":
                section.append(
                    "<p>"
                    + t("Confirmed twice. Old failure ", "两次均复现。旧测试失败位置 ")
                    + "<code>"
                    + witness
                    + "</code></p>"
                )
            if expansion := m.get("project"):
                section.append(
                    "<p>"
                    + t("Expanded scope", "扩大范围")
                    + " · "
                    + escape(expansion["status"])
                    + " · "
                    + escape(expansion["attempts"][-1]["reason"])
                    + "</p>"
                )
            if c := m.get("compensation"):
                section.append(
                    "<p><b>"
                    + escape(c["status"])
                    + "</b> · "
                    + escape(
                        c.get("witness")
                        or t("No separate witness confirmed.", "尚未确认其他测试拦截。")
                    )
                    + "</p>"
                )
        section.append("<p class='meta'>" + escape(g["reason"]) + "</p></article>")
        pieces.append("".join(section))
    cards = []
    for rank, row in enumerate(a["selected"], 1):
        target = escape(row["target"]) + ":" + str(row["line"])
        edit = escape(row["change"])
        if pair := row.get("return_values"):
            edit += " · " + " → ".join(map(str, pair))
        reasons = escape(" · ".join(t(*WHY.get(k, (k, k))) for k in row["reasons"]))
        if row.get("preview_rank"):
            reasons += t(" · preview #", " · 静态第 ") + escape(str(row["preview_rank"]))
        if chain := row.get("chain"):
            reasons += " · " + escape(" → ".join(chain))
        cards.append(
            f'<article><div class="top"><b>#{rank}　{edit}</b><span>{target}</span></div><h3>{escape(row["function"])}</h3><code>{escape(", ".join(row["selectors"]))}</code><p class="idea">{reasons}</p></article>'
        )
    warnings = [escape(note) for note in replay_notes(d)]
    if blockers := a.get("replay_blockers"):
        warnings.append(t("Full replay blocked by ", "完整复验受限于 ") + ", ".join(blockers))
    if a.get("source_scope") == "python_and_selected_data" or d.get("guard", {}).get(
        "fixture_roots"
    ):
        warnings.append(
            t("Restricted snapshot with selected data only.", "受限快照只含所选数据。")
        )
    elif d.get("guard"):
        warnings.append(
            t(
                "Workspace replay uses Python files and root test settings only. Data fixtures are excluded.",
                "工作区复验只含 Python 文件和根目录测试配置，未复制数据文件。",
            )
        )
    if not cards:
        warnings.append(
            t(
                "No supported pair. Inspect the change manually.",
                "未找到支持的组合。请人工复核变更。",
            )
        )
    if a["unplanned"] or a["truncated"] or a["unreadable"]:
        warnings.append(
            t(
                "Some findings or modules are outside the plan. See the details below.",
                "部分提示或模块未纳入计划，详见下方记录。",
            )
        )
    if n := d.get("skipped_after_loss"):
        warnings.append(
            t(
                f"Skipped {n} planned faults after confirming a local loss.",
                f"确认局部损失后提前停止，未执行 {n} 个故障。",
            )
        )
    notes = "".join(f'<section class="note">{w}</section>' for w in warnings)
    trace = a.get("trace") or {}
    if trace.get("state") == "observed":
        paths = "\n".join(" → ".join(edge) for edge in trace.get("edges", []))
        label_graph = t("Recorded call graph", "实测调用图")
        suffix = (
            t(" (partial)", "（局部）")
            if (trace.get("graph_limited") or trace.get("depth_limited"))
            else ""
        )
        notes += (
            "<details><summary>"
            + label_graph
            + suffix
            + " · "
            + str(trace.get("edge_count", 0))
            + "</summary><pre>"
            + escape(paths)
            + "</pre></details>"
        )
        if trace.get("single_side") or trace.get("uncovered_lines"):
            notes += (
                "<p>"
                + t(
                    "Coverage changes suggest where to look. Only repeated paired replay can confirm loss.",
                    "覆盖差异提示复核位置。只有重复的双侧复验才能确认保护损失。",
                )
                + "</p>"
            )
    ranked = "".join(cards)
    if not plan and ranked:
        ranked = (
            "<details><summary>"
            + t("Planned faults and reasons", "原始计划与选择依据")
            + "</summary>"
            + ranked
            + "</details>"
        )
    log = escape("\n".join(content[1:]))
    return f"""<!doctype html><html lang="{t("en", "zh-CN")}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none';form-action 'none'">
<title>{title}</title><style>{STYLE}</style></head><body><header><div class="bar"><b>ScopeAudit</b><span>{t("Experimental automatic verification", "自动化动态验证（实验性功能）")} · {escape(d["plugin_version"])}</span></div></header>
<main><div class="title"><h1>{heading}</h1><b class="badge {tone}">{escape(state)}</b></div>
<code>{title}</code><p class="meta">{subtitle}</p><section class="metrics">{boxes}</section>{notes}
<h2>{t("Planned faults", "候选故障") if plan else t("Paired evidence", "成对复验证据")}</h2>{"".join(pieces)}{ranked}
<details><summary>{t("Run details", "复验详情")}</summary><pre>{log}</pre></details>
<details><summary>{t("Full JSON", "完整 JSON")}</summary><pre>{escape(json.dumps(d, indent=2, ensure_ascii=False))}</pre></details>
<footer>{escape(content[-1])}</footer></main></body></html>"""
