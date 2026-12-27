"""Offline, script-free review page. Repository-controlled text is always literal."""

from __future__ import annotations

import json
from html import escape

from . import triage
from .facts import Fact

GRADE = {"high": "高优先级", "unknown": "未完成检查", "review": "待复核", "info": "信息"}
TITLES = {
    "REVIEW": "请复核测试改动",
    "PARTIAL": "部分文件未完成检查",
    "NO_SIGNAL": "未发现新增风险",
    "NO_CHANGES": "没有相关文件变化",
}
ACTION = {
    "sequence_order": "交换两项的位置，返回顺序有要求时，测试应当失败。",
    "sequence_member": "加入一个额外元素，确认结果数量和其余元素是否仍有约束。",
    "multiplicity": "重复返回某个元素，确认测试能否发现重复数据。",
    "message": "用错误消息的短版本复验，核对哪些信息必须保留。",
    "text": "只保留能命中短片段的文本，核对它是否仍应通过。",
    "scalar": "尝试一个位于新旧边界之间的取值。",
    "tolerance": "核对容差依据，并尝试一个刚好超过原容差的取值。",
}


def e(value: object) -> str:
    return escape(str(value))


def links(d: Fact, s: Fact) -> str:
    zh = d.get("lang") == "zh"
    items = []
    remote = d.get("repository", "")
    for key, ref, caption in (
        ("old_line", "base", "旧" if zh else "Before"),
        ("line", "head", "新" if zh else "After"),
        ("call_line", "head", "调用点" if zh else "Caller"),
    ):
        line = s.get(key)
        if not line or ref == "head" and s["deleted"]:
            continue
        item = caption + " L" + str(int(line))
        path = s.get("call_path", s["path"]) if key == "call_line" else s["path"]
        if url := triage.location(remote, d.get(ref, ""), str(path), line):
            item = f'<a href="{e(url)}" target="_blank" rel="noopener noreferrer">{item}</a>'
        items.append(item)
    return " → ".join(items)


STYLE = """
:root{color-scheme:light;--ink:#152f39;--muted:#536674;--line:#d6e1e2;--green:#116851}
*{box-sizing:border-box}body{margin:0;color:var(--ink);background:#f4f7f7;font:15px/1.65 system-ui,"Microsoft YaHei",sans-serif;overflow-wrap:anywhere}
main,.bar{width:min(970px,92%);margin:auto}header{background:#123039;color:white;border-bottom:3px solid #55c5a8}
.bar,.top,.title{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.bar{padding:17px 0;font-size:14px;color:#cde5e2}.bar b{font-size:18px;color:white;letter-spacing:.1px}
.bar b:before{content:"";display:inline-block;width:11px;height:11px;box-shadow:4px 4px 0 #a3e6d3;background:#38b598;margin:0 14px 2px 0}
main{padding-bottom:50px}.title{margin:28px 0 4px}h1,h2,h3,p{margin:0}
h1{font-size:28px;letter-spacing:-.6px}h2{font-size:17px;margin:26px 0 10px}h3{font-size:17px;margin:8px 0 1px}
code,pre,.top span{font:13px/1.6 ui-monospace,Consolas,monospace}code,.meta,footer,.top span{color:var(--muted)}
.meta{font-size:14px;margin:4px 0}a{color:#05664e;text-underline-offset:3px}.metrics{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:22px 0 16px}
.metrics div,article,details{border-radius:12px;border:1px solid var(--line);background:white}
.metrics div{padding:13px 18px;color:var(--muted);font-size:14px}.metrics strong{font-size:27px;color:var(--ink);display:block;line-height:1.4}
.metrics div:first-child{background:#e0f4ed;border-color:#a5dccc}.metrics div:first-child strong{color:var(--green)}
section.note{padding:12px 16px;background:#fff3dc;border-left:4px solid #b3771a;margin:12px 0;border-radius:3px}
article{margin-bottom:12px;padding:17px 21px}article p{margin:10px 0 0}.top b,.badge{background:#e0f4ed;border-radius:6px;color:var(--green);font-size:13px;padding:3px 10px}
.review .top b,.warn{color:#774a0a;background:#fff0d3}.high .top b,.unknown .top b,.bad{color:#963725;background:#ffe8e1}
.idea{font-size:14px;border-top:1px dashed var(--line);padding-top:10px;color:var(--green)}
details{padding:14px 20px;margin:10px 0}details article{margin:12px 0 0;background:#f9fbfb}summary{cursor:pointer;font-weight:600}
details p{padding:8px 0;border-bottom:1px solid #edf2f1}pre{white-space:pre-wrap}summary:focus-visible,a:focus-visible{outline:3px solid #1d8877}
footer{font-size:13px;margin-top:20px} @media(max-width:620px){.metrics{grid-template-columns:repeat(2,1fr);gap:8px;margin-top:14px}.metrics div{padding:10px 14px}article,details{padding:14px}h1{font-size:23px}.title{margin-top:16px}h3{font-size:16px}}
@media print{header{background:white}.bar,.bar b{color:var(--ink)}article{break-inside:avoid}.raw{display:none}}
"""


EN_GRADE = {
    "unknown": "Incomplete",
    "review": "Review",
    "info": "Information",
    "high": "High priority",
}
EN_TITLE = {
    "REVIEW": "Review the test changes",
    "PARTIAL": "Some files could not be checked",
    "NO_SIGNAL": "No new review items",
    "NO_CHANGES": "No relevant files changed",
}
EN_ACTION = {
    "sequence_order": "Swap two elements. If order matters, the test should fail.",
    "sequence_member": "Insert an extra element and check whether the length and remaining items are still constrained.",
    "multiplicity": "Return an element twice and check whether the test catches the duplicate.",
    "message": "Try a shorter error message. Which details must still match?",
    "text": "Try text that only contains the shorter fragment.",
    "scalar": "Try a value between the two bounds.",
    "tolerance": "Try a value just outside the old tolerance.",
}


def card(d: Fact, s: Fact) -> str:
    zh = d.get("lang") == "zh"
    level = s["severity"]
    label = (GRADE if zh else EN_GRADE)[level]
    advice = (ACTION if zh else EN_ACTION).get(s.get("direction", ""), "")
    if s.get("bounds") and s.get("example", {}).get("type") == "int":
        v = s["example"]["value"]
        advice = (
            f"检查实现是否可能返回 {v}，以及业务约定是否允许这个值。"
            if zh
            else f"Could the implementation return {v}? Check whether the contract allows it."
        )
    if s["rule"] == "unused_comparison":
        advice = (
            "先确认预期值本身正确。运行修复后的测试，再用故意错误的返回值检查它能否失败。"
            if zh
            else "Verify the expectation before adding assert. Run the test on clean data and then on an intentionally wrong result."
        )
    hint = f'<p class="idea">{e(advice)}</p>' if advice else ""
    if diff := triage.contrast(s, d.get("lang", "en")):
        hint = '<p class="idea"><strong>' + e(diff) + "</strong></p>" + hint
    if accepted := s.get("acceptance"):
        note = "已接受，有效期至 " if zh else "Accepted through "
        hint += (
            "<p class='idea'>"
            + note
            + e(accepted["expires"])
            + " · "
            + e(accepted["reason"])
            + "</p>"
        )
    if s.get("expired_acceptance"):
        hint += "<p>" + ("例外已过期" if zh else "Acceptance expired") + "</p>"
    if s.get("id"):
        hint += (
            "<details><summary>"
            + ("问题指纹" if zh else "Finding ID")
            + "</summary><code>"
            + e(s["id"])
            + "</code></details>"
        )
    if s.get("blocks") and level != "unknown":
        label += " · 触发门禁" if zh else " · Blocks"
    source = (" · 快照" if zh else " · Snapshot") if s.get("origin_view") else ""
    test = s["test"] or ("文件级检查" if zh else "File-level change")
    return (
        f'<article class="{level}"><div class="top"><b>{label}</b><span>{e(s["rule"])}{source}</span></div>'
        f"<h3>{e(test)}</h3><code>{e(s['path'])}　{links(d, s)}</code><p>{e(s['message'])}</p>{hint}</article>"
    )


def render(d: Fact, notes: list[str]) -> str:
    zh = d.get("lang") == "zh"

    def t(en: str, cn: str) -> str:
        return cn if zh else en

    b = d["baseline"]
    policy = d.get("gate", {}).get("policy", d.get("policy", {}).get("fail_on", "never"))
    code = d.get("gate", {}).get("code")
    tone = ""
    if d["status"] == "PARTIAL":
        tag = t("Incomplete", "未完成检查")
        tone = "bad"
    elif code == 1:
        tag = t("Review required", "需要复核")
        tone = "warn"
    else:
        tag = (
            t("Advisory", "仅提示")
            if policy == "never"
            else t("Policy passed", "通过当前策略")
            if code == 0
            else t("Local review", "本地审查")
        )
    name = t("Snapshot", "提交快照") if d.get("snapshot") else t("Test changes", "测试差异")
    start = d["base"] if d.get("guard") else d["base"][:12]
    title = (TITLES if zh else EN_TITLE)[d["status"]]
    plan = triage.guide(d, policy)
    action = [s for s in triage.queue(d, policy) if s["severity"] != "info"]
    if d.get("guard"):
        name = t("Workspace guard", "工作区保护")
        if d["status"] == "NO_CHANGES":
            title = t("No test changes", "测试未变更")
    metrics = [
        (t("New", "新增待审"), b["new"]),
        (t("Known", "已知问题"), b["known"]),
        (t("Ignored", "按策略忽略"), b["ignored"]),
        (
            t("Files scanned", "快照文件")
            if d.get("snapshot")
            else t("Changed files", "变动文件"),
            len(d["files"]),
        ),
    ]
    boxes = "".join(f"<div>{k}<strong>{int(v)}</strong></div>" for k, v in metrics)
    warnings = []
    if g := d.get("guard"):
        n, m = g["protected_files"], len(g["changed_products"])
        warnings.append(
            t(
                f"Guard {g['name']} · {n} protected files · {m} changed product files",
                f"任务 {g['name']} · 保护文件 {n} 个 · 产品改动 {m} 个文件",
            )
        )
    if files := d.get("guard", {}).get("changed_fixtures"):
        warnings.append(
            t(
                f"Selected fixture data changed in {len(files)} files.",
                f"选中的测试数据有 {len(files)} 个文件发生变化。",
            )
        )
    if d.get("policy_files_changed"):
        warnings.append(
            t(
                "Policy files changed. Using settings saved at guard start.",
                "策略文件已变化。本次使用启动保护时的设置。",
            )
            if d.get("guard")
            else t(
                "Policy files changed in this PR. This review uses the target branch settings.",
                "本次变更涉及配置或基线。当前审查继续使用目标分支的设置。",
            )
        )
    if b["state"] == "different_mode":
        warnings.append(
            t(
                "Baseline mode differs. No known issues were suppressed.",
                "基线属于另一种扫描模式。本轮没有抵扣任何问题。",
            )
        )
    if d.get("inventory"):
        n = int(d["inventory"]["files"])
        warnings.append(
            t(
                f"Also checked {n} files against the snapshot baseline. Known issues never waive new diff findings.",
                f"额外检查了 {n} 个快照文件。已知问题不会抵扣新差异。",
            )
        )
    if b.get("unmatched"):
        n = int(b["unmatched"])
        warnings.append(
            t(
                f"Unmatched baseline entries: {n}. Confirm the scope before pruning.",
                f"还有 {n} 条基线记录未匹配。确认范围一致后再清理。",
            )
        )
    alerts = "".join('<section class="note">' + e(x) + "</section>" for x in warnings)
    items = (
        "".join(card(d, x) for x in action)
        or "<article>"
        + t("Nothing requires review in this scope.", "当前审查范围内没有待复核项。")
        + "</article>"
    )
    archive = ""
    if command := plan["plan"]:
        archive = (
            "<details><summary>"
            + t("Plan a local check without running tests", "查看本地复验命令，默认不执行测试")
            + "</summary><p>"
            + t(
                "Fetch both revisions, then use ScopeAudit 1.1 or later.",
                "在本地获取两个提交后，使用 ScopeAudit 1.1 或更新版本。",
            )
            + "</p><pre>"
            + e(command)
            + "</pre></details>"
        )
    if action and plan["blocking"]:
        count = plan["blocking"]
        items = (
            "<p>"
            + t(
                f"Start with the first {count} blocking items.",
                f"建议先查看前 {count} 条触发门禁的提示。",
            )
            + "</p>"
            + items
        )
    for label, group in (
        (t("Known issues", "已知问题"), d["known"]),
        (t("Ignored by policy", "按策略忽略"), d["ignored"]),
        (t("Information", "其他信息"), [x for x in d["signals"] if x["severity"] == "info"]),
    ):
        if group:
            archive += (
                f"<details><summary>{label} · {len(group)}</summary>"
                + "".join(card(d, x) for x in group)
                + "</details>"
            )
    why = "".join("<p>" + e(line) + "</p>" for line in notes)
    subtitle = t(
        "Static review only. No project tests were run. Confirm the intended behavior before acting.",
        "静态审查未运行项目中的测试。请结合业务约定判断这次改动是否合理。",
    )
    return f"""<!doctype html><html lang="{t("en", "zh-CN")}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none';form-action 'none'">
<meta name="referrer" content="no-referrer"><title>ScopeAudit · {e(d["status"])}</title><style>{STYLE}</style></head>
<body><header><div class="bar"><b>ScopeAudit</b><span>{name}　 /　v{e(d["plugin_version"])}</span></div></header>
<main><div class="title"><h1>{title}</h1><b class="badge {tone}">{tag} · {e(policy)}</b></div>
<code>{e(start)} → {e(d["head"][:12])}　·　{e(d["status"])}</code>
<p class="meta">{subtitle}</p>
<section class="metrics">{boxes}</section>{alerts}<h2>{t("What to review", "本次需要关注的内容")}</h2>{items}
<h2>{t("Evidence and history", "依据与归档")}</h2>{archive}<details><summary>{t("Reasoning and scope", "判断依据与适用范围")}</summary>{why}</details>
<details class="raw"><summary>{t("Full JSON record", "查看完整 JSON 记录")}</summary><pre>{e(json.dumps(d, indent=2, ensure_ascii=False))}</pre></details>
<footer>ScopeAudit　·　{e(d["created_at"])}　·　{t("A static signal does not establish a loss of fault detection.", "静态分析结果不代表已证实的保护损失。")}</footer></main></body></html>"""
