"""Small, evidence-first terminal summary. Stable codes are also in the JSON."""

from __future__ import annotations

import json
from importlib.resources import files
from typing import Any

REASONS = {
    "baseline_saved": "已保存用户指定的测试清单",
    "baseline_missing": "未找到基线。请核对项目根目录与名称，或先按常规入口保存基线",
    "baseline_exists": "同名基线已存在，原文件未覆盖。请使用新名称",
    "baseline_invalid": "基线损坏或版本不兼容。请从可信的完整运行另建基线",
    "unsafe_storage": "结果目录含链接或异常文件，已停止读写。请检查 .scopeaudit",
    "storage_error": "本地存储不可用。请检查 .scopeaudit 的权限与剩余空间",
    "context_mismatch": "环境或收集配置变化，无法可靠核对。请恢复原配置或另建基线",
    "filtered_save": "检测到临时筛选或单项选择，拒绝保存。请使用常规入口",
    "unsuccessful_run": "运行未成功，不能保存基线",
    "no_passes": "没有普通通过项，不能保存基线",
    "collection_error": "收集报错。请先修复导入或配置错误，不推断测试缺失",
    "collection_only": "仅收集，未执行。移除 --collect-only 再验证",
    "collection_skipped": "部分模块在收集阶段被跳过。请检查依赖与模块级跳过条件",
    "interrupted": "运行中断。请在环境恢复后重新执行",
    "runner_error": "pytest 未正常完成。请先检查原始错误",
    "unfinished_collection": "未收到收集结束事件，无法核对",
    "unsupported": "本次运行含不支持的模式或事件。请改用常规单进程、无重试的运行",
    "no_tests": "没有执行测试。请检查入口与筛选条件",
    "incomplete_phases": "测试阶段记录不完整，不能确认结果",
    "stopped_early": "运行提前结束，请先检查前面的失败",
    "test_failure": "存在失败或错误。请先处理 pytest 报错",
    "focus": "按计划局部运行，不作为整组验证结论",
    "scope_gap": "部分必查项未正常通过，需要复核",
    "verified": "本次基线必查项均正常通过",
}
LABELS = {
    "subtest_skipped": "含未正常通过的子测试",
    "deselected": "已过滤",
    "target_subset": "入口受限",
    "not_observed": "未观察到",
    "identity_changed": "同文件有新标识",
    "setup_skipped": "准备阶段跳过",
    "call_skipped": "调用中跳过",
    "teardown_skipped": "清理时跳过",
    "expected_failure": "预期失败",
    "unexpected_pass": "意外通过",
    "strict_xpass": "严格模式意外通过",
    "stopped_early": "早停未运行",
    "not_started": "未开始",
    "incomplete_phases": "阶段不完整",
    "setup_error": "准备异常",
    "failed": "断言或调用失败",
    "teardown_error": "清理异常",
}
ACTIONS = {
    "rerun_baseline_scope": "按基线入口移除临时筛选后补跑",
    "check_collection": "用 --collect-only 检查命名、路径或参数变化，不能断定已删除",
    "review_id_changes": "对照新旧标识，核对是否改名或参数变化",
    "review_xfail": "复核 xfail 标记和预期行为",
    "resolve_first_failure": "解决前一个失败后再运行整组",
    "check_interruption": "检查运行是否被中断",
    "check_fixture_setup": "检查准备阶段的 fixture 与依赖",
    "check_fixture_teardown": "检查清理阶段资源释放",
    "inspect_failure": "查看失败回溯与原始断言",
    "inspect_skip": "检查跳过条件与运行环境",
}


STATIC = {
    "NOT_COMPARED": "本次没有可比较的基线或缺少可靠的运行记录",
    "REFERENCE": "已保存测试结构，后续可核对断言变化",
    "LEGACY": "旧基线没有 AST 记录，仅核对范围。用新名称保存一次完整基线即可启用",
    "PARTIAL": "只核对了部分可解析的文件，请检查入口、收集与文件状态",
    "REVIEW": "发现值得复核的变化，尚未证明实际影响",
    "NO_SIGNAL": "可比较的测试中未命中弱化规则",
    "NO_CHANGES": "没有相关文件变动",
}


def summary(report: dict[str, Any], path: str | None) -> list[str]:
    result = report["assessment"]
    run = report["run"]
    ctx = run["context"]
    mode = {"save": "基线保存", "focus": "局部调试", "check": "交付核对"}[report["intent"]]
    lines = [
        f"ScopeAudit  {result['verdict']}  |  {mode}  {report['baseline_id']}  |  pytest exit {run['exit_code']}",
        REASONS[result["reason"]],
    ]
    observed = report["observed"]
    lines.append(
        f"本次选中 {observed['selected']}  |  进入调用 {observed['called']}  |  "
        f"正常通过 {observed['passed']}  |  失败或错误 {observed['errors']}  |  过滤 {observed['deselected']}"
    )
    if result["differences"]:
        lines.append("差异项  " + ", ".join(result["differences"]))
    if run["unsupported"]:
        lines.append("限制  " + ", ".join(run["unsupported"]))
    if ctx["selectors"]:
        lines.append("当前选择条件  " + ", ".join(ctx["selectors"]))
    if result["verdict"] == "SAVED":
        n = result["required_total"]
        lines.append(
            f"必查 {n}  |  背景项 {observed['selected'] - n}  |  入口 "
            + ", ".join(ctx["targets"])[:160]
        )
    elif result["required_total"] is not None:
        lines.append(
            f"基线必查项正常通过 {result['counts'].get('passed', 0)} / {result['required_total']}  |  新选中 {len(result['new'])}"
        )
    for finding in result["findings"][:5]:
        lines.append(f"  [{LABELS[finding['category']]}] {finding['nodeid']}")
        lines.append(
            "    " + ", ".join(finding["evidence"]) + "  →  " + ACTIONS[finding["next_action"]]
        )
    if len(result["findings"]) > 5:
        lines.append(f"另有 {len(result['findings']) - 5} 项，详见 JSON")
    if result["new"]:
        lines.append("新增标识示例  " + result["new"][0])
    if result["rerun"]:
        lines.append("从项目根目录复查  " + result["rerun"])
    review = report["static"]
    lines.append(f"AST  {review['status']}  |  " + STATIC[review["status"]])
    for item in review["findings"][:5]:
        location = item["line"] or item["previous_line"] or "-"
        lines.append(
            f"  [{item['severity']}] {item['title']} · {item['path']}:{location} {item['test']}"
        )
    if len(review["findings"]) > 5:
        lines.append(f"另有 {len(review['findings']) - 5} 条静态记录，详见 JSON")
    if path:
        lines.append("本次记录  " + path)
    else:
        lines.append("未写出本次 JSON，请检查存储。不要使用旧报告代替本次结果")
    lines.append("VERIFIED 只指用例范围。静态检查无法证明业务正确性。")
    return lines


def make_html(report: dict[str, Any]) -> str:
    """Embed data as non-executable JSON. No nodeid is interpreted as markup."""
    data = {
        "report": report,
        "reasons": REASONS,
        "actions": ACTIONS,
        "labels": LABELS,
        "staticLabels": STATIC,
    }
    blob = json.dumps(data, separators=(",", ":")).replace("<", r"\u003c")
    template = files("scopeaudit").joinpath("report.html").read_text(encoding="utf-8")
    return template.replace("__SCOPE_DATA__", blob, 1)
