"""Translate static findings and predicate changes to one location-aware queue."""

from __future__ import annotations

import unicodedata

from .facts import Fact


def clean(value: str, limit: int = 400) -> str:
    return "".join(
        ch if ch.isprintable() and unicodedata.category(ch) != "Cf" else " " for ch in value
    )[:limit]


def explain(row: Fact) -> str:
    names = {
        "offset": "动态数值边界",
        "duration": "时长上限或下限",
        "sequence_order": "序列顺序",
        "sequence_member": "完整序列改为仅查成员",
        "multiplicity": "重复元素的个数",
        "whitespace": "空白归一化",
        "text_affix": "固定文本片段",
        "exception": "异常类型",
        "message": "异常消息",
        "identity": "对象身份",
        "text": "文本约束",
        "scalar": "标量约束",
        "order": "大小关系",
        "membership": "成员范围",
        "tolerance": "误差范围",
    }
    return "（" + names.get(str(row["family"]), str(row["family"])) + "）"


def trace(row: Fact | None) -> Fact:
    if not row:
        return {}
    return {
        k: row[k]
        for k in (
            "helper",
            "call_line",
            "previous_call_line",
            "definition_changed",
            "origin",
            "evidence",
            "hops",
            "assumption",
        )
        if k in row
    }


def describe(row: Fact) -> str:
    if row.get("helper"):
        return (
            "经辅助函数 "
            + clean(row["helper"], 70)
            + "（测试调用行 "
            + str(row["call_line"])
            + "）"
        )
    if row.get("origin") == "local_assignment":
        return "跟踪局部赋值后"
    return ""


def example(row: Fact | None) -> str:
    if not row or row["family"] != "scalar":
        return ""
    sample = row.get("example")
    if isinstance(sample, dict) and "value" in sample and len(str(sample["value"])) < 36:
        return (
            " 例如，假设取值为 "
            + str(sample["value"])
            + "，旧检查拒绝，新检查接受。该值未验证可达。"
        )
    return ""


def signals(d: Fact) -> list[Fact]:
    notes = []
    deleted = {x["path"] for x in d["files"] if x["change"] == "deleted"}
    wider: dict[tuple[str, str, int], list[Fact]] = {}
    for x in d.get("predicate_changes", []):
        if x["relation"] == "wider":
            wider.setdefault((x["path"], x["test"], x["line"]), []).append(x)
    for f in d["findings"]:
        key = f["path"], f["test"], f.get("line")
        pool = wider.get(key, [])
        matched = next((r for r in pool if r["previous_line"] == f.get("previous_line")), None)
        if matched:
            pool.remove(matched)
        suffix = (" · " + describe(matched) + "可能放宽" + explain(matched)) if matched else ""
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
                "message": clean(f["title"] + suffix + "。" + f["advice"] + example(matched)),
                "deleted": f["path"] in deleted,
                **trace(matched),
            }
        )
    for row in (x for group in wider.values() for x in group):
        file, name, line = row["path"], row["test"], row["line"]
        notes.append(
            {
                "path": file,
                "test": name,
                "line": line,
                "old_line": row["previous_line"],
                "severity": "review",
                "rule": "wider_predicate",
                "priority": True,
                "direction": row["family"],
                **trace(row),
                "message": describe(row)
                + "局部断言可能接受更多取值"
                + explain(row)
                + "，请确认是否符合预期。"
                + example(row),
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
