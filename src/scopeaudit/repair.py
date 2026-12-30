"""Local, read-only review suggestions. Never copy repository text into a patch."""

from __future__ import annotations

import ast
import hashlib
import warnings

from .facts import Fact

_CHECKS = {
    "multiplicity": (
        "If duplicates matter, compare counts with Counter or restore sequence equality.",
        "若重复次数有意义，用 Counter 比较计数或恢复序列相等检查。",
    ),
    "sequence_order": (
        "If order is contractual, compare the original sequences before sorting.",
        "若顺序属于约定，先比较未经排序的原序列。",
    ),
    "mapping_subset": (
        "If all fields matter, check the expected keys and their values together.",
        "若所有字段都重要，同时核对完整键集合与对应值。",
    ),
    "scalar": (
        "Keep an explicit boundary case for a newly accepted value.",
        "为新放行的值保留一个明确的边界用例。",
    ),
    "tolerance": (
        "Confirm the error budget and test immediately outside the old tolerance.",
        "核对误差预算，补一个刚超过原容差的用例。",
    ),
    "exception": (
        "Check the specific exception type and the relevant message.",
        "核对具体异常类型和关键错误信息。",
    ),
    "whitespace": (
        "Check the unnormalized text if whitespace is significant.",
        "若空白字符有意义，直接检查归一化前的文本。",
    ),
    "assertion_removed": (
        "Find the replacement check or restore the previous assertion in its original scope.",
        "定位替代检查，或在原作用域恢复这条断言。",
    ),
    "test_removed": (
        "Locate an equivalent regression test or restore the removed case.",
        "找到等价的回归测试，或恢复被删用例。",
    ),
}


def _single(blob: bytes, line: int) -> ast.Assert | None:
    if len(blob) > 1 << 20:
        return None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            module = ast.parse(blob)
        items = [n for n in ast.walk(module) if isinstance(n, ast.stmt) and n.lineno == line]
        if len(items) == 1 and isinstance(items[0], ast.Assert) and items[0].end_lineno == line:
            return items[0]
    except (SyntaxError, ValueError, RecursionError, OverflowError, UnicodeError):
        pass
    return None


def advice(
    signals: list[Fact], before: dict[str, bytes], after: dict[str, bytes], lang: str
) -> None:
    """Emit a line-pinned restore recipe only for a shared, unchanged comparison subject."""
    allowance = 4 << 20
    for s in signals[:100]:
        if s.get("origin_view") or s.get("category") == "integrity" or not s.get("priority"):
            continue
        key = s.get("direction") or s["rule"]
        if key not in _CHECKS:
            continue
        note: Fact = {
            "kind": "review",
            "advice": _CHECKS[key][int(lang == "zh")],
            "automatic": False,
        }
        s["repair"] = note
        path = s["path"]
        if (
            not s.get("old_line")
            or not s.get("line")
            or s.get("helper")
            or path not in before
            or path not in after
        ):
            continue
        a, b = before[path], after[path]
        allowance -= len(a) + len(b)
        if allowance < 0:
            continue
        old, new = _single(a, s["old_line"]), _single(b, s["line"])
        if not old or not new or old.msg or new.msg:
            continue
        if not isinstance(old.test, ast.Compare) or not isinstance(new.test, ast.Compare):
            continue
        if (
            not isinstance(old.test.left, ast.Name)
            or not isinstance(new.test.left, ast.Name)
            or old.test.left.id != new.test.left.id
        ):
            continue
        if not (
            len(old.test.ops) == len(new.test.ops) == 1
            and isinstance(old.test.comparators[0], ast.Constant)
            and isinstance(new.test.comparators[0], ast.Constant)
        ):
            continue
        note.update(
            kind="review_previous_assertion",
            old_line=old.lineno,
            line=new.lineno,
            previous_sha256=hashlib.sha256(a).hexdigest(),
            current_sha256=hashlib.sha256(b).hexdigest(),
        )
