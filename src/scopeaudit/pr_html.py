"""Offline, script-free review page. Repository-controlled text is always literal."""

from __future__ import annotations

import json
import re
from html import escape
from urllib.parse import quote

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
    items = []
    remote = d.get("repository", "")
    for key, ref, caption in (("old_line", "base", "旧"), ("line", "head", "新")):
        line = s.get(key)
        if not line or ref == "head" and s["deleted"]:
            continue
        item = caption + " L" + str(int(line))
        commit = d.get(ref, "")
        if re.fullmatch(
            r"https://[A-Za-z0-9.-]+(?::[0-9]+)?/[\w.-]+/[\w.-]+", remote
        ) and re.fullmatch("[0-9a-f]{40,64}", commit):
            url = (
                remote
                + "/blob/"
                + commit
                + "/"
                + quote(s["path"], safe="/")
                + "#L"
                + str(int(line))
            )
            item = f'<a href="{e(url)}" target="_blank" rel="noopener noreferrer">{item}</a>'
        items.append(item)
    return " → ".join(items)


def card(d: Fact, s: Fact) -> str:
    level = s["severity"]
    advice = ACTION.get(s.get("direction", ""), "")
    hint = f'<p class="idea">复核建议　{e(advice)}</p>' if advice else ""
    source = " · 快照" if s.get("origin_view") else ""
    return (
        f'<article class="{level}"><div class="top"><b>{GRADE[level]}</b>'
        f"<span>{e(s['rule'])}{source}</span></div>"
        f"<h3>{e(s['test'] or '文件级检查')}</h3><code>{e(s['path'])}　{links(d, s)}</code>"
        f"<p>{e(s['message'])}</p>{hint}</article>"
    )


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


def render(d: Fact, notes: list[str]) -> str:
    b = d["baseline"]
    policy = d.get("gate", {}).get("policy", d.get("policy", {}).get("fail_on", "never"))
    code = d.get("gate", {}).get("code")
    if d["status"] == "PARTIAL":
        tag = "未完成检查"
        tone = "bad"
    elif code == 1:
        tag = "需要复核"
        tone = "warn"
    else:
        tag = "仅提示" if policy == "never" else "通过当前策略" if code == 0 else "本地审查"
        tone = ""
    name = "提交快照" if d.get("snapshot") else "测试差异"
    action = [r for r in d["signals"] if r["severity"] != "info"]
    metrics = [
        ("新增待审", b["new"]),
        ("已知问题", b["known"]),
        ("按策略忽略", b["ignored"]),
        ("快照文件" if d.get("snapshot") else "变动文件", len(d["files"])),
    ]
    boxes = "".join(f"<div>{k}<strong>{int(v)}</strong></div>" for k, v in metrics)
    warnings = []
    if d.get("policy_files_changed"):
        warnings.append("本次变更涉及配置或基线。当前审查继续使用目标分支的设置。")
    if b["state"] == "different_mode":
        warnings.append("基线属于另一种扫描模式。本轮没有抵扣任何问题。")
    if d.get("inventory"):
        warnings.append(
            f"额外检查了 {int(d['inventory']['files'])} 个快照文件。已知问题不会抵扣新差异。"
        )
    if b.get("unmatched"):
        warnings.append(
            f"还有 {int(b['unmatched'])} 条基线记录未匹配。请在完整、同范围扫描后核对是否可以移除。"
        )
    alerts = "".join('<section class="note">' + e(x) + "</section>" for x in warnings)
    items = (
        "".join(card(d, x) for x in action) or "<article>当前审查范围内没有待复核项。</article>"
    )
    archive = ""
    for label, group in (
        ("已知问题", d["known"]),
        ("按策略忽略", d["ignored"]),
        ("其他信息", [x for x in d["signals"] if x["severity"] == "info"]),
    ):
        if group:
            archive += (
                f"<details><summary>{label} · {len(group)}</summary>"
                + "".join(card(d, x) for x in group)
                + "</details>"
            )
    why = "".join("<p>" + e(line) + "</p>" for line in notes)
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none';form-action 'none'">
<meta name="referrer" content="no-referrer"><title>ScopeAudit · {e(d["status"])}</title><style>{STYLE}</style></head>
<body><header><div class="bar"><b>ScopeAudit</b><span>{name}　 /　v{e(d["plugin_version"])}</span></div></header>
<main><div class="title"><h1>{TITLES[d["status"]]}</h1><b class="badge {tone}">{tag} · {e(policy)}</b></div>
<code>{e(d["base"][:12])} → {e(d["head"][:12])}　·　{e(d["status"])}</code>
<p class="meta">静态审查未运行项目中的测试。请结合业务约定判断这次改动是否合理。</p>
<section class="metrics">{boxes}</section>{alerts}<h2>本次需要关注的内容</h2>{items}
<h2>依据与归档</h2>{archive}<details><summary>判断依据与适用范围</summary>{why}</details>
<details class="raw"><summary>查看完整 JSON 记录</summary><pre>{e(json.dumps(d, indent=2, ensure_ascii=False))}</pre></details>
<footer>ScopeAudit　·　{e(d["created_at"])}　·　静态分析结果不代表已证实的保护损失</footer></main></body></html>"""
