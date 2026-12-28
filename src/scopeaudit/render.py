"""Small, evidence-first terminal summary. Stable codes are also in the JSON."""

from __future__ import annotations

import json
from importlib.resources import files
from typing import Any

from .locale_text import translator

REASONS = {
    "input_drift": "执行期间输入文件变化，不能确认最终版本。请复跑。",
    "input_incomplete": "未能完整观察测试输入。",
    "dynamic_scope": "本次启用了增量选测，请查看独立审计。",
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


REASONS_EN = {
    "input_drift": "Inputs changed during execution. Rerun on the final sources.",
    "input_incomplete": "Test inputs could not be fully observed.",
    "dynamic_scope": "Incremental selection detected. Inspect selection evidence.",
    "baseline_saved": "Saved the requested test inventory.",
    "baseline_missing": "Baseline not found. Verify the name and repository root, or save a full run first.",
    "baseline_exists": "That baseline already exists. Use a new name.",
    "baseline_invalid": "Invalid or incompatible baseline. Save a new one from a trusted full run.",
    "unsafe_storage": "The results directory contains links or unexpected entries. Check .scopeaudit.",
    "storage_error": "Local storage unavailable. Check disk space and permissions.",
    "context_mismatch": "The environment or collection changed. Restore the previous setup or save a new baseline.",
    "filtered_save": "Save from an unfiltered run using your normal test entry point.",
    "unsuccessful_run": "The run was unsuccessful. No baseline was saved.",
    "no_passes": "No ordinary passing tests to record.",
    "collection_error": "Collection failed. Check imports and configuration before assuming tests disappeared.",
    "collection_only": "No tests ran. Remove --collect-only to verify the inventory.",
    "collection_skipped": "Some modules were skipped during collection. Check dependencies and module-level skips.",
    "interrupted": "Test run interrupted. Retry once the environment is ready.",
    "runner_error": "pytest did not finish normally. Inspect the original error.",
    "unfinished_collection": "No end-of-collection event. The inventory cannot be verified.",
    "unsupported": "Unsupported execution mode or events. Use a single process without retries.",
    "no_tests": "No tests executed. Check filters and test paths.",
    "incomplete_phases": "Test phases were incomplete.",
    "stopped_early": "The run stopped early. Check earlier failures.",
    "test_failure": "Fix pytest failures or errors first.",
    "focus": "Partial run requested. This does not verify the entire inventory.",
    "scope_gap": "Some required tests did not pass normally.",
    "verified": "All required tests passed normally.",
}
LABELS_EN = {
    "subtest_skipped": "Some subtests did not pass",
    "deselected": "Deselected",
    "target_subset": "Limited entry point",
    "not_observed": "Not observed",
    "identity_changed": "New identifier in the same file",
    "setup_skipped": "Skipped during setup",
    "call_skipped": "Skipped during the call",
    "teardown_skipped": "Skipped during teardown",
    "expected_failure": "Expected failure",
    "unexpected_pass": "Unexpected pass",
    "strict_xpass": "Strict unexpected pass",
    "stopped_early": "Stopped early",
    "not_started": "Not started",
    "incomplete_phases": "Incomplete phases",
    "setup_error": "Setup error",
    "failed": "Call failed",
    "teardown_error": "Teardown error",
}
ACTIONS_EN = {
    "rerun_baseline_scope": "Remove temporary filters and rerun the baseline scope.",
    "check_collection": "Use --collect-only to check for renamed tests, paths or parameters.",
    "review_id_changes": "Compare the old and new test identifiers.",
    "review_xfail": "Review xfail and expected behavior.",
    "resolve_first_failure": "Fix the first failure and rerun the suite.",
    "check_interruption": "Check for interruptions.",
    "check_fixture_setup": "Check fixtures and setup dependencies.",
    "check_fixture_teardown": "Check resource cleanup.",
    "inspect_failure": "Inspect the original assertion and traceback.",
    "inspect_skip": "Review skip conditions and the runtime environment.",
}


STATIC_EN = {
    "NOT_COMPARED": "No comparable baseline or reliable run record.",
    "REFERENCE": "Test structure recorded for the next comparison.",
    "LEGACY": "Older baseline without AST data. Save a full run under a new name to enable static comparison.",
    "PARTIAL": "Partial comparison. Check the entry points, collection and file state.",
    "REVIEW": "Test changes require review. Their runtime impact has not been verified.",
    "NO_SIGNAL": "No weakening signals in the comparable tests.",
    "NO_CHANGES": "No relevant file changes.",
}


def messages(
    report: dict[str, Any],
) -> tuple[dict[str, str], dict[str, str], dict[str, str], dict[str, str]]:
    if report.get("lang") == "zh":
        return REASONS, ACTIONS, LABELS, STATIC
    return REASONS_EN, ACTIONS_EN, LABELS_EN, STATIC_EN


def summary(report: dict[str, Any], path: str | None) -> list[str]:
    t = translator(report.get("lang", "en"))
    reasons, actions, labels, static = messages(report)
    result = report["assessment"]
    run = report["run"]
    ctx = run["context"]
    mode = {
        "save": t("Save baseline", "基线保存"),
        "focus": t("Focused run", "局部调试"),
        "check": t("Check inventory", "交付核对"),
    }[report["intent"]]
    lines = [
        f"ScopeAudit  {result['verdict']}  |  {mode}  {report['baseline_id']}  |  pytest exit {run['exit_code']}",
        reasons[result["reason"]],
    ]
    observed = report["observed"]
    lines.append(
        t(
            f"Selected {observed['selected']}  |  Called {observed['called']}  |  "
            f"Passed {observed['passed']}  |  Failed or errors {observed['errors']}  |  Deselected {observed['deselected']}",
            f"本次选中 {observed['selected']}  |  进入调用 {observed['called']}  |  "
            f"正常通过 {observed['passed']}  |  失败或错误 {observed['errors']}  |  过滤 {observed['deselected']}",
        )
    )
    if "evidence" in report:
        e, sel = report["evidence"], report["selection"]
        lines.append(
            t("Input evidence  ", "执行证据  ")
            + e["status"]
            + "  |  "
            + t("Missing  ", "未执行  ")
            + str(len(sel["missing"]))
            + "  |  "
            + t("Rerun candidates  ", "建议复跑  ")
            + str(len(sel["candidates"]))
        )
        lines.extend("  " + p for p in e["changed"][:5])
        if sel["candidates"] or e["changed"]:
            lines.append(
                "scopeaudit selection explain --baseline "
                + report["baseline_id"]
                + " --run-id "
                + report["run_id"]
            )
    if result["differences"]:
        lines.append(t("Differences  ", "差异项  ") + ", ".join(result["differences"]))
    if run["unsupported"]:
        lines.append(t("Limits  ", "限制  ") + ", ".join(run["unsupported"]))
    if ctx["selectors"]:
        lines.append(t("Selectors  ", "当前选择条件  ") + ", ".join(ctx["selectors"]))
    if result["verdict"] == "SAVED":
        n = result["required_total"]
        lines.append(
            t(
                f"Required {n}  |  Other {observed['selected'] - n}  |  Entry points ",
                f"必查 {n}  |  背景项 {observed['selected'] - n}  |  入口 ",
            )
            + ", ".join(ctx["targets"])[:160]
        )
    elif result["required_total"] is not None:
        lines.append(
            t(
                f"Required tests passed {result['counts'].get('passed', 0)} / {result['required_total']}  |  Newly selected {len(result['new'])}",
                f"基线必查项正常通过 {result['counts'].get('passed', 0)} / {result['required_total']}  |  新选中 {len(result['new'])}",
            )
        )
    for finding in result["findings"][:5]:
        lines.append(f"  [{labels[finding['category']]}] {finding['nodeid']}")
        lines.append(
            "    " + ", ".join(finding["evidence"]) + "  →  " + actions[finding["next_action"]]
        )
    if len(result["findings"]) > 5:
        lines.append(
            t(
                f"See JSON for {len(result['findings']) - 5} more findings.",
                f"另有 {len(result['findings']) - 5} 项，详见 JSON",
            )
        )
    if result["new"]:
        lines.append(t("Example new ID  ", "新增标识示例  ") + result["new"][0])
    if result["rerun"]:
        lines.append(
            t("Rerun from the repository root  ", "从项目根目录复查  ") + result["rerun"]
        )
    review = report["static"]
    lines.append(f"AST  {review['status']}  |  " + static[review["status"]])
    for item in review["findings"][:5]:
        location = item["line"] or item["previous_line"] or "-"
        lines.append(
            f"  [{item['severity']}] {item['title']} · {item['path']}:{location} {item['test']}"
        )
    if len(review["findings"]) > 5:
        lines.append(
            t(
                f"See JSON for {len(review['findings']) - 5} additional static records.",
                f"另有 {len(review['findings']) - 5} 条静态记录，详见 JSON",
            )
        )
    if path:
        lines.append(t("Report  ", "本次记录  ") + path)
    else:
        lines.append(
            t(
                "Could not save JSON. Check storage and avoid reusing older reports.",
                "未写出本次 JSON，请检查存储。不要使用旧报告代替本次结果",
            )
        )
    lines.append(
        t(
            "VERIFIED covers the test inventory only. Static review does not establish correctness.",
            "VERIFIED 只指用例范围。静态检查无法证明业务正确性。",
        )
    )
    return lines


def make_html(report: dict[str, Any]) -> str:
    """Embed data as non-executable JSON. No nodeid is interpreted as markup."""
    reasons, actions, labels, static = messages(report)
    data = {
        "report": report,
        "reasons": reasons,
        "actions": actions,
        "labels": labels,
        "staticLabels": static,
    }
    blob = json.dumps(data, separators=(",", ":")).replace("<", r"\u003c")
    template = files("scopeaudit").joinpath("report.html").read_text(encoding="utf-8")
    from .inventory_labels import template_locale

    return template_locale(template, report.get("lang", "en")).replace(
        "__SCOPE_DATA__", blob, 1
    )
