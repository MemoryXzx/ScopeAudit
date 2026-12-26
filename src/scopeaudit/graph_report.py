"""Bounded, script-free views of the pre-execution closure."""

from __future__ import annotations

from html import escape

from .facts import Fact
from .locale_text import translator

REASONS = {
    "closure": "计划选测",
    "no_observed_seed": "未观测到覆盖用例",
    "shared_line": "用例外也执行了目标行",
    "uncertain_dependency": "存在无法判断的依赖",
    "dense_closure": "候选已达半数",
    "cost_guard": "预估启动和对照开销过高",
    "nonpassing_required": "含未通过的前置用例",
    "ambiguous_ids": "用例标识不唯一",
    "empty_selection": "候选为空",
}
SOURCES = {
    "history": "全量历史",
    "full": "完整范围",
    "impact": "选测",
    "graph_history": "图选测历史",
}


def graph_summary(side: str, graph: Fact, lang: str = "en") -> str:
    t = translator(lang)
    return t(
        f"{side} · {len(graph['nodes'])} tests · {len(graph['edges'])} possible dependencies · {len(graph['uncertain'])} tests with unknown access",
        f"{side} · {len(graph['nodes'])} 个用例 · {len(graph['edges'])} 条可能依赖 · {len(graph['uncertain'])} 个用例存在未知访问",
    )


def render(graphs: Fact, lang: str = "en") -> str:
    t = translator(lang)
    parts = [
        t(
            "<article><b>Test dependency graph</b><p>Arrows point from a possible prerequisite to a later test. Numbers start at 1. This plan precedes any cache reuse and fallback.</p>",
            "<article><b>测试依赖图</b><p>箭头由可能改变状态的前置测试指向后续测试。按原顺序执行，编号从 1 开始。此处显示计划，实际执行可能命中历史或回退。</p>",
        )
    ]
    for k, label in (("old", t("Old tests", "旧测试")), ("new", t("New tests", "新测试"))):
        graph = graphs[k]
        parts.append("<h3>" + graph_summary(label, graph, lang) + "</h3>")
        if "scheduler" in graph:
            costs = graph["scheduler"]
            if costs.get("model") == "measured_loop":
                parts.append(
                    t(
                        f"<p>Estimated fixed cost {costs['startup_s']:.3f} s, test phases {costs['phase_s']:.3f} s, other loop costs {costs['scalable_gap_s']:.3f} s. Loop costs are apportioned by selected test count.</p>",
                        f"<p>实测每次固定开销估计 {costs['startup_s']:.3f} 秒，测试阶段 {costs['phase_s']:.3f} 秒，测试循环内其余开销 {costs['scalable_gap_s']:.3f} 秒。选测按入选条数分摊循环内开销。</p>",
                    )
                )
            elif costs.get("model") == "legacy_bound":
                parts.append(
                    t(
                        "<p>Limited or inconsistent timings. Using a conservative overhead estimate.</p>",
                        "<p>计时样本不足或不一致，采用保守的固定开销估计。</p>",
                    )
                )
        index = graph["nodes"]
        for line, plan in graph["plans"].items():
            seeds = set(plan["seeds"])
            visible = set(plan["closure"][:32])
            reason = plan["reason"]
            why = REASONS.get(reason, reason) if lang == "zh" else reason.replace("_", " ")
            note = why if reason == "closure" else t("Full scope · ", "完整范围 · ") + why
            parts.append(
                t(
                    f"<details><summary>L{escape(line)} · Direct {len(seeds)} · Added {len(plan['added'])} · Depth {plan['max_depth']} · {escape(note)}　{plan['scheduled']}/{len(index)}</summary>",
                    f"<details><summary>L{escape(line)}　直接覆盖 {len(seeds)}　补入 {len(plan['added'])}　最远 {plan['max_depth']} 步　·　{escape(note)}　{plan['scheduled']}/{len(index)}</summary>",
                )
            )
            if plan.get("unknown"):
                parts.append("<p>" + escape(", ".join(plan["unknown"])) + "</p>")
            if "group" in plan:
                lines = ", ".join(str(v) for v in plan["batch_lines"])
                parts.append(
                    t(
                        f"<p>Batch {plan['group']} · Target lines {escape(lines)} · Additional tests {len(plan.get('batch_added', []))} · Includes shared controls and a fallback allowance.</p>",
                        f"<p>第 {plan['group']} 组 · 目标行 {escape(lines)} · 合并增加 {len(plan.get('batch_added', []))} 条 · 计入共享正常对照和回退余量</p>",
                    )
                )
                for j in plan.get("batch_added", [])[:20]:
                    parts.append(
                        t(
                            f"<code>Added to batch #{j + 1}　{escape(index[j])}</code>",
                            f"<code>同组补入 #{j + 1}　{escape(index[j])}</code>",
                        )
                    )
            if "estimate_s" in plan:
                parts.append(
                    t(
                        f"<p>Estimated subset cost {plan['estimate_s']:.3f} s · Full scope {plan['full_s']:.3f} s</p>",
                        f"<p>候选开销估算 {plan['estimate_s']:.3f} s　完整范围估算 {plan['full_s']:.3f} s</p>",
                    )
                )
            for i in sorted(visible):
                role = (
                    t(
                        '<small class="info">Direct</small>',
                        '<small class="info">直接覆盖</small>',
                    )
                    if i in seeds
                    else t(
                        '<small class="review">Prerequisite</small>',
                        '<small class="review">前置</small>',
                    )
                )
                parts.append(f"<p>{role} #{i + 1}　{escape(index[i])}</p>")
            edges = [e for e in graph["edges"] if e["from"] in visible and e["to"] in visible]
            for edge in edges[:60]:
                via = escape(", ".join(edge["via"]))
                parts.append(f"<code>#{edge['from'] + 1} → #{edge['to'] + 1}　{via}</code>")
            if len(plan["closure"]) > 32 or len(edges) > 60:
                parts.append(
                    t(
                        "<p>Preview truncated. See the DOT or JSON file for all nodes and edges.</p>",
                        "<p>预览已截断。完整节点和边见 DOT 或 JSON 文件。</p>",
                    )
                )
            parts.append("</details>")
    return "".join(parts) + "</article>"
