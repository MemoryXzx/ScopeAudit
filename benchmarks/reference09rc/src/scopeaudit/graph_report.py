"""Bounded, script-free views of the pre-execution closure."""

from __future__ import annotations

from html import escape

from .facts import Fact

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


def graph_summary(side: str, graph: Fact) -> str:
    return f"{side} · {len(graph['nodes'])} 个用例 · {len(graph['edges'])} 条可能依赖 · {len(graph['uncertain'])} 个用例存在未知访问"


def render(graphs: Fact) -> str:
    parts = [
        "<article><b>测试依赖图</b><p>箭头由可能改变状态的前置测试指向后续测试。按原顺序执行，编号从 1 开始。此处显示计划，实际执行可能命中历史或回退。</p>"
    ]
    for k, label in (("old", "旧测试"), ("new", "新测试")):
        graph = graphs[k]
        parts.append("<h3>" + graph_summary(label, graph) + "</h3>")
        if "scheduler" in graph:
            costs = graph["scheduler"]
            if costs.get("model") == "measured_loop":
                parts.append(
                    f"<p>实测每次固定开销估计 {costs['startup_s']:.3f} 秒，测试阶段 {costs['phase_s']:.3f} 秒，测试循环内其余开销 {costs['scalable_gap_s']:.3f} 秒。选测按入选条数分摊循环内开销。</p>"
                )
            elif costs.get("model") == "legacy_bound":
                parts.append("<p>计时样本不足或不一致，采用保守的固定开销估计。</p>")
        index = graph["nodes"]
        for line, plan in graph["plans"].items():
            seeds = set(plan["seeds"])
            visible = set(plan["closure"][:32])
            reason = plan["reason"]
            why = REASONS.get(reason, reason)
            note = why if reason == "closure" else "完整范围 · " + why
            parts.append(
                f"<details><summary>L{escape(line)}　直接覆盖 {len(seeds)}　补入 {len(plan['added'])}　最远 {plan['max_depth']} 步　·　{escape(note)}　{plan['scheduled']}/{len(index)}</summary>"
            )
            if plan.get("unknown"):
                parts.append("<p>" + escape(", ".join(plan["unknown"])) + "</p>")
            if "group" in plan:
                lines = ", ".join(str(v) for v in plan["batch_lines"])
                parts.append(
                    f"<p>第 {plan['group']} 组 · 目标行 {escape(lines)} · 合并增加 {len(plan.get('batch_added', []))} 条 · 计入共享正常对照和回退余量</p>"
                )
                for j in plan.get("batch_added", [])[:20]:
                    parts.append(f"<code>同组补入 #{j + 1}　{escape(index[j])}</code>")
            if "estimate_s" in plan:
                parts.append(
                    f"<p>候选开销估算 {plan['estimate_s']:.3f} s　完整范围估算 {plan['full_s']:.3f} s</p>"
                )
            for i in sorted(visible):
                role = (
                    '<small class="info">直接覆盖</small>'
                    if i in seeds
                    else '<small class="review">前置</small>'
                )
                parts.append(f"<p>{role} #{i + 1}　{escape(index[i])}</p>")
            edges = [e for e in graph["edges"] if e["from"] in visible and e["to"] in visible]
            for edge in edges[:60]:
                via = escape(", ".join(edge["via"]))
                parts.append(f"<code>#{edge['from'] + 1} → #{edge['to'] + 1}　{via}</code>")
            if len(plan["closure"]) > 32 or len(edges) > 60:
                parts.append("<p>预览已截断。完整节点和边见 DOT 或 JSON 文件。</p>")
            parts.append("</details>")
    return "".join(parts) + "</article>"
