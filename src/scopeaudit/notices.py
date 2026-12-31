"""Present a single queue for diffs, CI and the editor. Do not localize IDs."""

from __future__ import annotations

import unicodedata

from .catalog import family
from .facts import Fact
from .static import rule_text
from .targeted import values as integer_values


def clean(value: str, limit: int = 400) -> str:
    return "".join(
        ch if ch.isprintable() and unicodedata.category(ch) != "Cf" else " " for ch in value
    )[:limit]


def trace(row: Fact | None) -> Fact:
    if not row:
        return {}
    return {
        key: row[key]
        for key in (
            "helper",
            "caller",
            "call_path",
            "call_line",
            "previous_call_line",
            "definition_changed",
            "origin",
            "evidence",
            "hops",
            "assumption",
            "example",
            "bounds",
        )
        if key in row
    }


def describe(row: Fact, lang: str) -> str:
    zh = lang == "zh"
    if row.get("helper"):
        name = clean(row["helper"], 70)
        line = row["call_line"]
        if row.get("call_path"):
            site = clean(row["call_path"], 110) + ":" + str(line)
            return (
                f"辅助函数 {name}（调用于 {site}）"
                if zh
                else f"Helper {name} (called from {site})"
            )
        return (
            f"辅助函数 {name}（测试调用行 {line}）"
            if zh
            else f"Helper {name} (called on line {line})"
        )
    if row.get("origin") == "local_assignment":
        return "追踪局部赋值" if zh else "After tracing local assignments"
    return ""


def example(row: Fact, lang: str) -> str:
    sample = row.get("example")
    if (
        row["family"] != "scalar"
        or not isinstance(sample, dict)
        or "value" not in sample
        or len(str(sample["value"])) >= 36
    ):
        return ""
    v = sample["value"]
    if lang == "zh":
        return f" 假设取值为 {v}，旧检查拒绝，新检查接受。该值未验证可达。"
    return (
        f" Example: {v} fails the old check but passes the new one. Reachability is unverified."
    )


def message(rule: str, row: Fact | None, lang: str) -> str:
    _, title, advice = rule_text(rule, lang)
    zh = lang == "zh"
    stop = "。" if zh else ". "
    if not row:
        return clean(title + stop + advice)
    if row["family"] == "linear":
        samples = row["example"]
        parts = [
            describe(row, lang),
            "假设两个整数独立取值" if zh else "Assuming independent integers",
        ]
        for k, en, cn in (
            ("new_only", "only new accepts", "仅新条件接受"),
            ("old_only", "only old accepts", "仅旧条件接受"),
        ):
            if k in samples:
                point = ", ".join(f"{name}={v}" for name, v in samples[k].items())
                parts.append(f"{cn if zh else en} ({point})")
        parts.append("未验证可达性" if zh else "Reachability unverified")
        return clean(" · ".join(filter(None, parts)))
    part = describe(row, lang)
    kind = family(row["family"], lang)
    parts = []
    if part:
        parts.append(part)
    if rule != "wider_predicate":
        parts.append(title)
    parts.append(("检查可能放宽" if zh else "May accept more values") + f" ({kind})")
    return clean(" · ".join(parts) + stop + advice + example(row, lang))


def mock_history(finding: Fact, lang: str) -> Fact:
    """An illustrative unittest.mock transcript, independent of project execution."""
    prior = finding["before"].removeprefix("mock:")
    after = finding["after"].removeprefix("mock:")
    events = ["match"]
    if "_once" in prior and "_once" not in after:
        events.append("match")
    elif prior.endswith("_with") and after.startswith("any_"):
        events.append("different")
    else:
        events = ["different"]
    verb = "await" if "await" in prior else "call"
    words = (
        {"match": "匹配", "different": "不同"}
        if lang == "zh"
        else {"match": "expected", "different": "other"}
    )
    text = " → ".join(f"{verb}({words[e]})" for e in events)
    note = (
        f"按 unittest.mock 语义，示例 {text} 会使旧检查失败、新检查通过。"
        if lang == "zh"
        else f"Under unittest.mock, {text} fails the old check but passes the new one."
    )
    return {
        "mock_history": {
            "before": "assert_" + prior,
            "after": "assert_" + after,
            "events": events,
            "operation": verb,
        },
        "message": message(finding["rule"], None, lang) + " " + note,
    }


def signals(d: Fact) -> list[Fact]:
    lang = d.get("lang", "en")
    notes = []
    deleted = {x["path"] for x in d["files"] if x["change"] == "deleted"}
    wider: dict[tuple[str, str, int], list[Fact]] = {}
    linear = {}
    for x in d.get("predicate_changes", []):
        if x["family"] == "linear" and x["relation"] != "wider":
            linear[x["path"], x["test"], x["line"], x["previous_line"]] = x
        if x["relation"] == "wider":
            if x.get("bounds") and (contrast := integer_values(x["bounds"])):
                x = {**x, "example": {"type": "int", "value": contrast[1]}}
            wider.setdefault((x["path"], x["test"], x["line"]), []).append(x)
    for f in d["findings"]:
        key = f["path"], f["test"], f.get("line")
        pool = wider.get(key, [])
        matched = next((r for r in pool if r["previous_line"] == f.get("previous_line")), None)
        if matched:
            pool.remove(matched)
        detail = matched or linear.get((*key, f.get("previous_line")))
        notes.append(
            {
                "path": f["path"],
                "line": f.get("line"),
                "old_line": f.get("previous_line"),
                "test": f["test"],
                "rule": f["rule"],
                "severity": f["severity"],
                "priority": bool(matched or f["severity"] in {"unknown", "high"}),
                "direction": matched["family"] if matched else None,
                "message": message(f["rule"], detail, lang),
                "deleted": f["path"] in deleted,
                **trace(detail),
                **(mock_history(f, lang) if f["rule"] == "mock_contract_relaxed" else {}),
            }
        )
        if "co_deleted" in f:
            target = f["co_deleted"]
            notes[-1].update(co_deleted=target, message=f["advice"], evidence=[target])
    for row in (x for group in wider.values() for x in group):
        notes.append(
            {
                "path": row["path"],
                "test": row["test"],
                "line": row["line"],
                "old_line": row["previous_line"],
                "severity": "review",
                "rule": "wider_predicate",
                "priority": True,
                "direction": row["family"],
                **trace(row),
                "message": message("wider_predicate", row, lang),
                "deleted": False,
            }
        )
    return sorted(
        notes,
        key=lambda x: (
            ["unknown", "high", "review", "info"].index(x["severity"]),
            not x.get("priority"),
            x["path"],
            x.get("line") or 0,
        ),
    )
